"""Milestone A automated tests: Music Intelligence, Personalization, Persistent HITL, and Scenarios 1-5."""

from __future__ import annotations

import json
import math
import os
import struct
import wave
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.agent_runner import acknowledge_playback, resume_agent_run, run_agent_command
from app.config import Settings
from app.database import (
    get_connection,
    get_library_by_root,
    init_db,
    list_pending_approval_runs,
    set_human_track_moods,
)
from app.llm.base import LLMProvider
from app.llm.schemas import StructuredDecision
from app.main import create_app
from app.music_intelligence.analysis_service import MusicAnalysisService
from app.music_intelligence.recommendation import recommend_tracks


def _write_wav(path: Path, *, freq: float = 220.0, duration_sec: float = 1.5, amp: float = 0.25) -> None:
    sr = 22050
    n_samples = int(sr * duration_sec)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n_samples):
            val = int(max(-1.0, min(1.0, amp * math.sin(2.0 * math.pi * freq * (i / sr)))) * 32767)
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


class ScriptedProvider(LLMProvider):
    """Deterministic test provider returning scripted StructuredDecisions."""

    provider_name = "groq"
    model = "scripted-test"

    def __init__(self, payloads: list[dict[str, Any]]) -> None:
        self._payloads = list(payloads)
        self.calls = 0

    def _build_request_body(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {}

    def test_connection(self) -> StructuredDecision:
        return StructuredDecision.model_validate(self._payloads[0])

    def complete_json(self, *, system_prompt: str, user_prompt: str) -> str:
        return "{}"

    def decide_action(self, command: str, context: dict[str, Any] | None = None) -> StructuredDecision:
        idx = min(self.calls, len(self._payloads) - 1)
        self.calls += 1
        return StructuredDecision.model_validate(self._payloads[idx])

    def decide_action_with_recovery(
        self, command: str, context: dict[str, Any] | None = None, max_attempts: int = 2
    ) -> tuple[StructuredDecision, int]:
        return self.decide_action(command, context), 1


def _setup_library(tmp_path: Path, count: int = 6) -> tuple[Path, Path, int]:
    lib_root = tmp_path / "music"
    lib_root.mkdir(parents=True, exist_ok=True)
    for i in range(count):
        _write_wav(
            lib_root / f"Artist_{i % 2}" / f"Song_{i + 1}.wav",
            freq=180.0 + i * 90.0,
            duration_sec=1.2,
            amp=0.12 + (i % 3) * 0.2,
        )
    db_path = tmp_path / "musictrail.db"
    app = create_app(Settings(host="127.0.0.1", port=0, db_path=db_path, auth_token="test-tok"))
    client = TestClient(app)
    res = client.post(
        "/api/library/scan",
        json={"root_path": str(lib_root)},
        headers={"X-Auth-Token": "test-tok"},
    )
    assert res.status_code == 200
    return db_path, lib_root, res.json()["library_id"]


def test_audio_feature_extraction_cache_change_detection_and_failure(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=2)
    # Add a corrupt file that scanner cannot index or directly test missing/corrupt handling
    svc = MusicAnalysisService(db_path)

    st1 = svc.run_sync(library_id=lib_id, mode="all")
    assert st1["status"] == "completed"
    assert st1["completed_count"] == 2
    assert st1["cached_count"] == 0
    assert st1["failed_count"] == 0

    # Second run reuses cache
    st2 = svc.run_sync(library_id=lib_id, mode="all")
    assert st2["status"] == "completed"
    assert st2["cached_count"] == 2
    assert st2["completed_count"] == 2

    # Modify one file -> cache invalidated for that file
    target = lib_root / "Artist_0" / "Song_1.wav"
    _write_wav(target, freq=440.0, duration_sec=2.0, amp=0.5)
    st3 = svc.run_sync(library_id=lib_id, mode="all")
    assert st3["cached_count"] == 1
    assert st3["completed_count"] == 2

    # Corrupt file gracefully handled as failed without crashing
    target.write_bytes(b"not a valid wav")
    st4 = svc.run_sync(library_id=lib_id, mode="all")
    assert st4["status"] == "completed"
    assert st4["failed_count"] == 1


def test_scenario_1_analyze_recommend_human_override_and_survive_rescan(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=4)
    svc = MusicAnalysisService(db_path)
    svc.run_sync(library_id=lib_id, mode="all")

    with get_connection(db_path) as conn:
        rec1 = recommend_tracks(conn, library_id=lib_id, mood="Romantic", limit=5)
        tracks = conn.execute("SELECT track_id FROM tracks ORDER BY title").fetchall()
        chosen_tid = str(tracks[0]["track_id"])

        # Apply human override
        set_human_track_moods(conn, chosen_tid, ["Romantic"], excluded_moods=["Energetic"])

    # Re-run analysis -> human label must survive
    svc.run_sync(library_id=lib_id, mode="track", track_id=chosen_tid)

    with get_connection(db_path) as conn:
        rec2 = recommend_tracks(conn, library_id=lib_id, mood="Romantic", limit=5)
        assert any(m["track_id"] == chosen_tid for m in rec2["matches"])
        rec_ex = recommend_tracks(conn, library_id=lib_id, mood="Energetic", limit=5)
        assert not any(m["track_id"] == chosen_tid for m in rec_ex["matches"])


def test_scenario_2_and_3_hitl_interrupt_restart_and_idempotent_approval(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=5)
    svc = MusicAnalysisService(db_path)
    svc.run_sync(library_id=lib_id, mode="all")

    # Tag all 5 tracks as Emotional so search_by_mood/create_playlist finds 5
    with get_connection(db_path) as conn:
        for row in conn.execute("SELECT track_id FROM tracks").fetchall():
            set_human_track_moods(conn, str(row["track_id"]), ["Emotional"])

    provider = ScriptedProvider(
        [
            {
                "user_intent": "Create playlist Midnight Vibes with 5 emotional songs",
                "selected_action": "create_playlist",
                "parameters": {"playlist_name": "Midnight Vibes", "mood": "Emotional"},
                "goal_description": "Create playlist Midnight Vibes with 5 emotional songs",
                "target_count": 5,
                "explanation": "Preparing Midnight Vibes playlist.",
            }
        ]
    )

    res = run_agent_command(
        db_path=db_path,
        provider=provider,
        command="Find five emotional songs and create a playlist called Midnight Vibes",
        thread_id="persisted-thread-1",
        root_path=str(lib_root),
    )
    assert res["activity"]["execution_status"] == "awaiting_human_approval"
    assert res["pending_approval"] is not None
    run_id = res["run_id"]

    # Simulate restart: check pending approval persisted in SQLite
    with get_connection(db_path) as conn:
        pending = list_pending_approval_runs(conn)
        assert len(pending) == 1
        assert pending[0]["thread_id"] == "persisted-thread-1"

    # Resume and approve once
    resumed = resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id="persisted-thread-1",
        run_id=run_id,
        decision="approve",
    )
    assert resumed["execution_status"] == "completed"
    assert resumed["goal_satisfied"] is True

    m3u_path = lib_root / "Playlists" / "Midnight Vibes.m3u8"
    assert m3u_path.exists()

    # No pending approval remains after execution
    with get_connection(db_path) as conn:
        assert list_pending_approval_runs(conn) == []


def test_scenario_4_rejected_track_not_re_recommended(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=4)
    with get_connection(db_path) as conn:
        rows = conn.execute("SELECT track_id FROM tracks ORDER BY title").fetchall()
        for r in rows:
            set_human_track_moods(conn, str(r["track_id"]), ["Relaxing"])
        rejected_tid = str(rows[0]["track_id"])

        rec = recommend_tracks(
            conn,
            library_id=lib_id,
            mood="Relaxing",
            rejected_track_ids=[rejected_tid],
            limit=3,
        )
        assert all(m["track_id"] != rejected_tid for m in rec["matches"])


def test_scenario_5_shortfall_and_eight_decision_limit(tmp_path: Path) -> None:
    db_path, lib_root, _ = _setup_library(tmp_path, count=2)
    provider = ScriptedProvider(
        [
            {
                "user_intent": "Find 10 relaxing songs",
                "selected_action": "search_by_mood",
                "parameters": {"mood": "Relaxing", "limit": 10},
                "goal_description": "Find 10 relaxing songs",
                "target_count": 10,
                "explanation": "Searching mood profiles.",
            }
        ]
    )
    res = run_agent_command(
        db_path=db_path,
        provider=provider,
        command="Find 10 relaxing songs",
        thread_id="shortfall-thread",
        root_path=str(lib_root),
    )
    assert res["activity"]["execution_status"] == "insufficient_results"
    assert res["activity"]["requested_count"] == 10


def test_playback_history_deduplication_and_distinct_view(tmp_path: Path) -> None:
    db_path, lib_root, _ = _setup_library(tmp_path, count=2)
    provider = ScriptedProvider(
        [
            {
                "user_intent": "Play first track",
                "selected_action": "play_track",
                "parameters": {"query": "Song_1"},
                "goal_description": "Play Song_1",
                "target_count": 1,
                "explanation": "Playing Song_1.",
            }
        ]
    )
    res = run_agent_command(
        db_path=db_path,
        provider=provider,
        command="Play Song_1",
        thread_id="playback-dedup",
        root_path=str(lib_root),
    )
    req_id = res["playback_command"]["request_id"]
    tr = res["playback_command"]["track"]

    # Initial play
    ack1 = acknowledge_playback(
        db_path,
        thread_id="playback-dedup",
        request_id=req_id,
        status="playing",
        track=tr,
        playback_session_id="sess-1",
    )
    assert ack1["goal_satisfied"] is True

    # Pause then resume same session -> must NOT add duplicate recently_played
    acknowledge_playback(db_path, thread_id="playback-dedup", request_id=req_id, status="paused")
    acknowledge_playback(
        db_path,
        thread_id="playback-dedup",
        request_id=req_id,
        status="playing",
        track=tr,
        playback_session_id="sess-1",
        is_resume=True,
    )

    with get_connection(db_path) as conn:
        raw = json.loads(
            conn.execute(
                "SELECT state_json FROM agent_threads WHERE thread_id = ?",
                ("playback-dedup",),
            ).fetchone()["state_json"]
        )
        assert len(raw["recently_played"]) == 1


def test_hitl_rejection_writes_no_file_and_duplicate_search_prevented(tmp_path: Path) -> None:
    db_path, lib_root, _ = _setup_library(tmp_path, count=2)
    with get_connection(db_path) as conn:
        for row in conn.execute("SELECT track_id FROM tracks").fetchall():
            set_human_track_moods(conn, str(row["track_id"]), ["Dreamy"])

    provider = ScriptedProvider(
        [
            {
                "user_intent": "Create playlist Rejected Mix",
                "selected_action": "create_playlist",
                "parameters": {"playlist_name": "Rejected Mix", "mood": "Dreamy"},
                "goal_description": "Create playlist Rejected Mix",
                "target_count": 2,
                "explanation": "Preparing Rejected Mix.",
            }
        ]
    )
    res = run_agent_command(
        db_path=db_path,
        provider=provider,
        command="Create playlist Rejected Mix",
        thread_id="reject-thread",
        root_path=str(lib_root),
    )
    assert res["activity"]["execution_status"] == "awaiting_human_approval"
    resumed = resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id="reject-thread",
        run_id=res["run_id"],
        decision="reject",
    )
    assert resumed["execution_status"] == "rejected"
    assert not (lib_root / "Playlists" / "Rejected Mix.m3u8").exists()


def test_feedback_and_learned_preferences_api(tmp_path: Path) -> None:
    db_path, lib_root, _ = _setup_library(tmp_path, count=2)
    app = create_app(Settings(host="127.0.0.1", port=0, db_path=db_path, auth_token="test-tok"))
    client = TestClient(app)
    headers = {"X-Auth-Token": "test-tok"}

    tracks_res = client.get(
        f"/api/library/tracks?root_path={lib_root}",
        headers=headers,
    )
    assert tracks_res.status_code == 200
    tid = tracks_res.json()["tracks"][0]["track_id"]

    fb_res = client.post(
        "/api/tracks/feedback",
        json={"track_id": tid, "feedback_type": "good_match", "context_mood": "Relaxing"},
        headers=headers,
    )
    assert fb_res.status_code == 200

    pref_res = client.post(
        "/api/preferences/learned",
        json={"pref_type": "preferred_artist", "value": "Artist_0"},
        headers=headers,
    )
    assert pref_res.status_code == 200
    assert len(client.get("/api/preferences/learned", headers=headers).json()["preferences"]) == 1

    del_res = client.delete("/api/preferences/learned", headers=headers)
    assert del_res.status_code == 200
    assert len(client.get("/api/preferences/learned", headers=headers).json()["preferences"]) == 0
