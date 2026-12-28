"""Part 6 Real Integration Tests for Final Release Corrections."""

from __future__ import annotations

import math
import struct
import wave
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.agent_runner import resume_agent_run, run_agent_command
from app.config import Settings
from app.database import (
    get_connection,
    init_db,
    list_inbox_items,
    list_pending_approval_runs,
    query_tracks,
    replace_library_tracks,
    set_human_track_moods,
    upsert_library,
)
from app.llm.base import LLMProvider
from app.llm.schemas import StructuredDecision
from app.main import create_app
from app.playlists import read_m3u8_playlist, write_m3u8_playlist
from app.scanner import scan_directory


def _write_wav(path: Path, freq_hz: float = 220.0, duration_sec: float = 0.6) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    sr = 16000
    n = int(sr * duration_sec)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        frames = bytearray()
        for i in range(n):
            val = int(0.25 * 32767.0 * math.sin(2.0 * math.pi * freq_hz * i / sr))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))


class _ScriptedLLMProvider(LLMProvider):
    provider_name = "groq"
    base_url = "https://mock.local"

    def __init__(self, decisions: list[StructuredDecision]) -> None:
        super().__init__(api_key="test-key", model="test-model")
        self._decisions = list(decisions)
        self._idx = 0

    def _build_request_body(self, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return {}

    def test_connection(self) -> dict[str, Any]:
        return {"ok": True}

    def _chat_completion(self, messages: list[dict[str, str]], *, use_json_mode: bool = True) -> str:
        import json

        dec = self.decide_action("", None)
        return json.dumps(dec.model_dump())

    def decide_action(self, command: str, context: dict[str, Any] | None = None) -> StructuredDecision:
        if self._idx < len(self._decisions):
            dec = self._decisions[self._idx]
            self._idx += 1
            return dec
        return self._decisions[-1]


def _setup_lib(tmp_path: Path, count: int = 12) -> tuple[Path, Path, int]:
    db_path = tmp_path / "musictrail.db"
    init_db(db_path)
    lib_root = tmp_path / "MusicLib"
    for i in range(count):
        _write_wav(lib_root / f"Artist{i % 3}" / f"Song {i + 1:02d}.wav", freq_hz=200.0 + i * 25.0)
    report = scan_directory(lib_root)
    with get_connection(db_path) as conn:
        lib_id = upsert_library(conn, report.root_path)
        replace_library_tracks(conn, lib_id, report.tracks)
        return db_path, lib_root, int(lib_id)


def test_online_search_candidates_and_empty_top_tracks_incomplete(tmp_path: Path, monkeypatch: Any) -> None:
    db_path, lib_root, _ = _setup_lib(tmp_path, count=2)

    from app import discovery_service

    def fake_mb_get(self: Any, path: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        if path == "/recording":
            return {
                "recordings": [
                    {
                        "id": "mbid-111",
                        "title": "Song 01",
                        "length": 180000,
                        "artist-credit": [{"name": "Artist0", "artist": {"id": "art-0", "name": "Artist0"}}],
                        "releases": [{"id": "rel-0", "title": "Single"}],
                        "tags": [{"name": "indie"}],
                    }
                ]
            }
        if path.startswith("/artist/"):
            return {"id": "art-99", "name": "Obscure Artist", "genres": [{"name": "ambient"}], "tags": [], "relations": []}
        return {"artists": [{"id": "art-99", "name": "Obscure Artist"}]}

    def fake_lb_get(self: Any, path: str) -> Any:
        return []

    monkeypatch.setattr(discovery_service.MusicDiscoveryService, "_mb_get", fake_mb_get)
    monkeypatch.setattr(discovery_service.MusicDiscoveryService, "_lb_get", fake_lb_get)

    prov_online = _ScriptedLLMProvider(
        [
            StructuredDecision(
                user_intent="Search online for Song 01",
                selected_action="search_online_music",
                parameters={"query": "Song 01"},
                goal_description="Search online for Song 01",
                target_count=1,
                explanation="Searching MusicBrainz.",
            )
        ]
    )
    res1 = run_agent_command(
        db_path=db_path,
        provider=prov_online,
        command="Search online for Song 01",
        root_path=str(lib_root),
    )
    assert res1["tracks"] == []
    assert len(res1["online_candidates"]) == 1
    assert res1["online_candidates"][0]["mbid"] == "mbid-111"
    assert res1["online_candidates"][0]["source"] == "MusicBrainz"
    assert res1["activity"]["goal_satisfied"] is True

    prov_top = _ScriptedLLMProvider(
        [
            StructuredDecision(
                user_intent="Top 5 songs by Obscure Artist",
                selected_action="get_artist_top_tracks",
                parameters={"artist": "Obscure Artist"},
                goal_description="Top 5 songs by Obscure Artist",
                target_count=5,
                explanation="Fetching ListenBrainz top tracks.",
            )
        ]
    )
    res2 = run_agent_command(
        db_path=db_path,
        provider=prov_top,
        command="Top 5 songs by Obscure Artist",
        root_path=str(lib_root),
    )
    assert res2["activity"]["goal_satisfied"] is False
    assert res2["activity"]["execution_status"] == "insufficient_results"
    assert res2["activity"]["matched_count"] == 0
    assert res2["activity"]["remaining_count"] == 5


def test_true_playlist_append_duplicates_and_rejection_preservation(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_lib(tmp_path, count=12)
    with get_connection(db_path) as conn:
        all_tracks = query_tracks(conn, library_id=lib_id)
        by_rel = {t["rel_path"]: t for t in all_tracks}
        first_ten = all_tracks[:10]
        extra_two = all_tracks[10:12]
        write_m3u8_playlist(lib_root, "RoadTrip", first_ten, allow_replace=True)

    from app.agent_runner import _save_thread_memory
    from app.input_contracts import AgentConversationState

    tid = "thread-append-test"
    _save_thread_memory(
        db_path,
        AgentConversationState(
            conversation_id=tid,
            thread_id=tid,
            run_id="run-init",
            selected_tracks=[extra_two[0]["track_id"], extra_two[1]["track_id"]],
        ),
        last_results=extra_two,
        search_history=[],
        recently_played=[],
        current_playback={},
        pending_goal=None,
    )

    # 1. Rejection preserves original 10-song playlist
    prov_rej = _ScriptedLLMProvider(
        [
            StructuredDecision(
                user_intent="Add two songs to RoadTrip",
                selected_action="add_to_playlist",
                parameters={"playlist_name": "RoadTrip"},
                goal_description="Add songs to RoadTrip",
                target_count=2,
                explanation="Appending to RoadTrip.",
            )
        ]
    )
    run_rej = run_agent_command(
        db_path=db_path,
        provider=prov_rej,
        command="Add two songs to RoadTrip",
        root_path=str(lib_root),
        thread_id=tid,
    )
    pa = run_rej["pending_approval"]
    assert pa is not None
    assert pa["existing_count"] == 10
    assert pa["newly_added_count"] == 2
    assert pa["final_count"] == 12

    resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id=run_rej["thread_id"],
        run_id=run_rej["run_id"],
        decision="reject",
    )
    after_reject = read_m3u8_playlist(lib_root, "RoadTrip", by_rel)
    assert after_reject["valid_entries"] == 10

    # 2. Approval appends 2 songs -> 12 songs total in order
    prov_app = _ScriptedLLMProvider(
        [
            StructuredDecision(
                user_intent="Add two songs to RoadTrip",
                selected_action="add_to_playlist",
                parameters={"playlist_name": "RoadTrip"},
                goal_description="Add songs to RoadTrip",
                target_count=2,
                explanation="Appending to RoadTrip.",
            )
        ]
    )
    run_app = run_agent_command(
        db_path=db_path,
        provider=prov_app,
        command="Add two songs to RoadTrip",
        root_path=str(lib_root),
        thread_id=tid,
    )
    resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id=run_app["thread_id"],
        run_id=run_app["run_id"],
        decision="approve",
        allow_replace=True,
    )
    after_approve = read_m3u8_playlist(lib_root, "RoadTrip", by_rel)
    assert after_approve["valid_entries"] == 12
    assert [e["track_id"] for e in after_approve["entries"]] == [t["track_id"] for t in first_ten + extra_two]

    # 3. Duplicate addition skips duplicates cleanly
    prov_dup = _ScriptedLLMProvider(
        [
            StructuredDecision(
                user_intent="Add same songs to RoadTrip",
                selected_action="add_to_playlist",
                parameters={"playlist_name": "RoadTrip"},
                goal_description="Add songs to RoadTrip",
                target_count=2,
                explanation="Checking duplicates.",
            )
        ]
    )
    run_dup = run_agent_command(
        db_path=db_path,
        provider=prov_dup,
        command="Add same songs to RoadTrip",
        root_path=str(lib_root),
        thread_id=tid,
    )
    assert run_dup["activity"]["execution_status"] == "completed"
    assert "already in 'RoadTrip'" in run_dup["assistant_message"]


def test_authorized_download_recently_added_and_bulk_partial_failure(tmp_path: Path, monkeypatch: Any) -> None:
    db_path, lib_root, lib_id = _setup_lib(tmp_path, count=1)
    src_wav = tmp_path / "remote_sample.wav"
    _write_wav(src_wav, freq_hz=440.0)
    wav_bytes = src_wav.read_bytes()

    import httpx

    class _MockResp:
        headers = {"content-type": "audio/wav", "content-length": str(len(wav_bytes))}

        def __enter__(self) -> _MockResp:
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def raise_for_status(self) -> None:
            return None

        def iter_bytes(self, chunk_size: int = 65536) -> Any:
            yield wav_bytes

    monkeypatch.setattr(httpx.Client, "stream", lambda self, method, url: _MockResp())

    cfg = Settings(host="127.0.0.1", port=0, auth_token="tok", db_path=db_path)
    app = create_app(cfg)
    client = TestClient(app)
    hdrs = {"X-Auth-Token": "tok"}

    # Blocked streaming domain rejected
    bad = client.post(
        "/api/inbox/download",
        headers=hdrs,
        json={"url": "https://www.youtube.com/watch?v=123", "filename": "x.wav", "root_path": str(lib_root)},
    )
    assert bad.status_code == 400

    # Authorized download succeeds & appears in Recently Added (tracks + inbox_items)
    ok = client.post(
        "/api/inbox/download",
        headers=hdrs,
        json={
            "url": "https://archive.org/download/cc0-audio/sample.wav",
            "filename": "SampleCC0.wav",
            "root_path": str(lib_root),
            "source_name": "Archive.org CC0",
        },
    )
    assert ok.status_code == 200
    with get_connection(db_path) as conn:
        inbox = list_inbox_items(conn)
        assert any(it["source_type"] == "authorized_download" for it in inbox)
        tracks = query_tracks(conn, library_id=lib_id)
        assert any("SampleCC0.wav" in t["rel_path"] for t in tracks)

    # Bulk import partial failure: 1 valid + 1 unsupported
    bad_file = tmp_path / "not_audio.txt"
    bad_file.write_text("hello", encoding="utf-8")
    good_file = tmp_path / "GoodBulk.wav"
    _write_wav(good_file, freq_hz=330.0)
    imp = client.post(
        "/api/inbox/import",
        headers=hdrs,
        json={"file_paths": [str(good_file), str(bad_file)], "root_path": str(lib_root)},
    )
    assert imp.status_code == 200
    assert len(imp.json()["imported"]) == 1


def test_mood_modify_restart_recovery_and_search_to_playlist_e2e(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_lib(tmp_path, count=3)
    with get_connection(db_path) as conn:
        tracks = query_tracks(conn, library_id=lib_id)
        set_human_track_moods(conn, tracks[0]["track_id"], ["Peaceful"])

    # 1. Persistent mood modification & restart recovery check
    prov_mood = _ScriptedLLMProvider(
        [
            StructuredDecision(
                user_intent="Mark Song 01 as Peaceful",
                selected_action="update_track_mood",
                parameters={"title": "Song 01", "moods": ["Peaceful"]},
                goal_description="Mark Song 01 as Peaceful",
                target_count=None,
                explanation="Proposing mood update.",
            )
        ]
    )
    run_mood = run_agent_command(
        db_path=db_path,
        provider=prov_mood,
        command="Mark Song 01 as Peaceful",
        root_path=str(lib_root),
    )
    assert run_mood["activity"]["execution_status"] == "awaiting_human_approval"

    # Simulate restart recovery: query pending approvals from fresh connection
    with get_connection(db_path) as conn:
        pending = list_pending_approval_runs(conn)
        assert any(p["run_id"] == run_mood["run_id"] for p in pending)

    resumed = resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id=run_mood["thread_id"],
        run_id=run_mood["run_id"],
        decision="modify",
        modified_moods=["Romantic"],
    )
    assert resumed["execution_status"] == "completed"

    # Verify Romantic search finds Song 01 immediately
    prov_search = _ScriptedLLMProvider(
        [
            StructuredDecision(
                user_intent="Find romantic songs",
                selected_action="search_by_mood",
                parameters={"mood": "Romantic", "limit": 1},
                goal_description="Find romantic songs",
                target_count=1,
                explanation="Searching Romantic tracks.",
            )
        ]
    )
    res_search = run_agent_command(
        db_path=db_path,
        provider=prov_search,
        command="Find romantic songs",
        root_path=str(lib_root),
    )
    assert res_search["activity"]["goal_satisfied"] is True
    assert len(res_search["tracks"]) >= 1

    # 2. Full search -> create_playlist -> approve -> M3U8 on disk
    prov_pl = _ScriptedLLMProvider(
        [
            StructuredDecision(
                user_intent="Create playlist RomanticMix",
                selected_action="create_playlist",
                parameters={"playlist_name": "RomanticMix"},
                goal_description="Create playlist RomanticMix",
                target_count=1,
                explanation="Creating RomanticMix.",
            )
        ]
    )
    res_pl = run_agent_command(
        db_path=db_path,
        provider=prov_pl,
        command="Create playlist RomanticMix",
        root_path=str(lib_root),
        thread_id=res_search["thread_id"],
    )
    assert res_pl["activity"]["execution_status"] == "awaiting_human_approval"
    resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id=res_pl["thread_id"],
        run_id=res_pl["run_id"],
        decision="approve",
    )
    assert (lib_root / "Playlists" / "RomanticMix.m3u8").is_file()
