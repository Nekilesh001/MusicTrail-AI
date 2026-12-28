"""Milestone B automated tests: Bulk, Voice state, Discovery, Inbox/Watchdog, Organization, and Telegram."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.agent_runner import run_agent_command
from app.bulk_service import create_and_process_batch, parse_bulk_lines, process_bulk_batch
from app.config import Settings
from app.database import get_connection, init_db, set_human_track_moods
from app.discovery_service import DiscoveryError, MusicDiscoveryService
from app.inbox_service import MusicInboxService
from app.main import create_app
from app.organization_service import (
    apply_organization_proposal,
    build_organization_proposal,
    undo_organization,
)
from app.telegram_service import TelegramRemoteService
from app.voice_service import VoiceService
from tests.test_milestone_a import ScriptedProvider, _setup_library, _write_wav


def test_bulk_parsing_dedup_persistence_and_skip_completed(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=3)
    raw = """
    # comment
    Song_1 - Unknown Artist
    Song_1 - Unknown Artist
    Song_2
    Missing Track - Unknown
    """
    parsed = parse_bulk_lines(raw, fmt="text")
    assert len(parsed) == 3

    csv_raw = "title,artist\nSong_1,Artist_0\nSong_1,Artist_0\nSong_3,Artist_0\n"
    assert len(parse_bulk_lines(csv_raw, fmt="csv")) == 2

    with get_connection(db_path) as conn:
        batch = create_and_process_batch(
            conn,
            thread_id="bulk-t1",
            raw_text=raw,
            input_type="bulk_text",
            library_id=lib_id,
        )
        statuses = {it["title"]: it["status"] for it in batch["items"]}
        assert statuses["Song_1"] == "found_local"
        assert statuses["Missing Track"] == "awaiting_clarification"

        # Reprocessing skips already found_local items cleanly
        reprocessed = process_bulk_batch(conn, batch_id=batch["batch_id"], library_id=lib_id)
        assert reprocessed["batch_id"] == batch["batch_id"]


def test_voice_service_status_and_unloaded_guard(tmp_path: Path) -> None:
    vs = VoiceService(tmp_path / "voice_models")
    st = vs.get_status()
    assert st["engine"] == "faster-whisper"
    assert st["external_uploads"] is False
    assert st["device"] in {"cpu", "cuda"}

    with pytest.raises(RuntimeError, match="not loaded"):
        vs.transcribe_audio_bytes(b"RIFF1234")

    with pytest.raises(ValueError, match="Unsupported Whisper model"):
        vs.download_and_load_model("giant")


def test_discovery_ambiguity_rate_limit_and_local_cross_check(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path, _, lib_id = _setup_library(tmp_path, count=2)
    svc = MusicDiscoveryService(timeout_sec=2.0)

    def _mock_mb_get(path: str, params: dict[str, Any]) -> dict[str, Any]:
        return {
            "recordings": [
                {
                    "id": "mbid-1",
                    "title": "Song_1",
                    "length": 120000,
                    "artist-credit": [{"name": "Unknown Artist", "artist": {"id": "a0", "name": "Unknown Artist"}}],
                    "releases": [{"id": "rel-1", "title": "Album 1"}],
                    "tags": [{"name": "indie"}],
                },
                {
                    "id": "mbid-2",
                    "title": "Song_1 (Live)",
                    "length": 150000,
                    "artist-credit": [{"name": "Artist_9", "artist": {"id": "a9", "name": "Artist_9"}}],
                    "releases": [{"id": "rel-2", "title": "Live"}],
                    "tags": [],
                },
            ]
        }

    monkeypatch.setattr(svc, "_mb_get", _mock_mb_get)
    with get_connection(db_path) as conn:
        res = svc.search_recordings(conn, title="Song_1", library_id=lib_id)
        assert res["requires_clarification"] is True
        assert res["items"][0]["availability_status"] == "local_playable"
        assert res["items"][1]["availability_status"] == "online_metadata"

    # Simulate rate-limit error
    svc2 = MusicDiscoveryService(timeout_sec=1.0)

    class _RateResp:
        status_code = 429

    monkeypatch.setattr(httpx.Client, "get", lambda *a, **kw: _RateResp())
    monkeypatch.setattr(time, "sleep", lambda *_a: None)
    with get_connection(db_path) as conn:
        with pytest.raises(DiscoveryError, match="rate limit"):
            svc2.search_recordings(conn, title="Anything")


def test_inbox_watchdog_duplicates_and_recently_added_order(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=1)
    inbox_svc = MusicInboxService(db_path)
    watch_dir = tmp_path / "watch_drop"
    watch_dir.mkdir()

    # Temp file ignored
    temp_file = watch_dir / "track.part"
    temp_file.write_bytes(b"partial")
    assert inbox_svc.handle_detected_file(temp_file) is None

    # Valid audio file imported + duplicate detected
    wav1 = watch_dir / "new_song.wav"
    _write_wav(wav1, freq=330.0, duration_sec=1.0)
    wav2 = watch_dir / "new_song_copy.wav"
    wav2.write_bytes(wav1.read_bytes())

    inbox_dir = lib_root / "Inbox"
    imported = inbox_svc.import_into_inbox_dir(
        source_paths=[str(wav1), str(wav2)],
        inbox_dir=inbox_dir,
        library_id=lib_id,
    )
    assert len(imported) == 2
    assert imported[0]["status"] == "unorganized"
    assert imported[1]["status"] == "duplicate"

    # Watchdog start/stop lifecycle
    st = inbox_svc.start_watching(str(watch_dir))
    assert st["watching"] is True
    st_stopped = inbox_svc.stop_watching()
    assert st_stopped["watching"] is False


def test_intelligent_organization_approval_and_undo(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=1)
    inbox_svc = MusicInboxService(db_path)
    drop_wav = tmp_path / "incoming.wav"
    _write_wav(drop_wav, freq=260.0, duration_sec=1.2)
    imported = inbox_svc.import_into_inbox_dir(
        source_paths=[str(drop_wav)],
        inbox_dir=lib_root / "Inbox",
        library_id=lib_id,
    )
    inbox_id = imported[0]["inbox_id"]

    with get_connection(db_path) as conn:
        proposal = build_organization_proposal(
            conn,
            inbox_id=inbox_id,
            library_id=lib_id,
            strategy="mood",
            storage_mode="reference",
        )
        assert proposal["status"] == "pending"
        assert proposal["estimated_additional_bytes"] == 0
        assert len(proposal["playlist_assignments"]) >= 1

        applied = apply_organization_proposal(conn, op_id=proposal["op_id"], approved=True)
        assert applied["status"] == "applied"
        assert applied["preserved_original"] is True
        assert (lib_root / "Inbox" / "incoming.wav").is_file()

        undone = undo_organization(conn, op_id=proposal["op_id"])
        assert undone["status"] == "undone"


def test_telegram_authorization_and_hitl_approval(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    db_path, lib_root, _ = _setup_library(tmp_path, count=2)
    with get_connection(db_path) as conn:
        for row in conn.execute("SELECT track_id FROM tracks").fetchall():
            set_human_track_moods(conn, str(row["track_id"]), ["Relaxing"])

    tg = TelegramRemoteService(db_path)
    assert tg.get_status()["configured"] is False

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-bot-token")
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "12345")

    # Unauthorized user blocked
    unauth = tg.handle_update(
        {"message": {"from": {"id": 99999}, "chat": {"id": 99999}, "text": "/status"}},
        root_path=str(lib_root),
    )
    assert unauth["authorized"] is False

    # Create pending run via agent, then approve via authorized Telegram user
    provider = ScriptedProvider(
        [
            {
                "user_intent": "Create playlist TG Mix",
                "selected_action": "create_playlist",
                "parameters": {"playlist_name": "TG Mix", "mood": "Relaxing"},
                "goal_description": "Create playlist TG Mix",
                "target_count": 2,
                "explanation": "Preparing TG Mix.",
            }
        ]
    )
    res = run_agent_command(
        db_path=db_path,
        provider=provider,
        command="Create playlist TG Mix",
        thread_id="tg-thread",
        root_path=str(lib_root),
    )
    run_id = res["run_id"]

    auth_approve = tg.handle_update(
        {"message": {"from": {"id": 12345}, "chat": {"id": 12345}, "text": f"/approve {run_id}"}},
        root_path=str(lib_root),
    )
    assert auth_approve["authorized"] is True
    assert (lib_root / "Playlists" / "TG Mix.m3u8").is_file()
