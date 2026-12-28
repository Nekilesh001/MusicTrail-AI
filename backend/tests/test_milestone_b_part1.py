"""Milestone B Part 1 tests: multi-step execution, physical folder agent playlists, expiry, and replay guards."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app.agent_runner import resume_agent_run, run_agent_command
from app.database import get_connection, set_human_track_moods
from tests.test_milestone_a import ScriptedProvider, _setup_library


def test_multistep_mood_search_then_physical_playlist_approval(tmp_path: Path) -> None:
    db_path, lib_root, _ = _setup_library(tmp_path, count=3)
    with get_connection(db_path) as conn:
        for row in conn.execute("SELECT track_id FROM tracks").fetchall():
            set_human_track_moods(conn, str(row["track_id"]), ["Relaxing"])

    provider = ScriptedProvider(
        [
            {
                "user_intent": "Find 3 relaxing songs",
                "selected_action": "search_by_mood",
                "parameters": {"mood": "Relaxing", "limit": 3},
                "goal_description": "Find 3 relaxing songs and create physical playlist folder",
                "target_count": 3,
                "explanation": "Searching relaxing tracks.",
            },
            {
                "user_intent": "Create physical playlist folder Chill Box",
                "selected_action": "create_playlist",
                "parameters": {"playlist_name": "Chill Box", "storage_mode": "physical_folder"},
                "goal_description": "Create physical playlist folder Chill Box",
                "target_count": 3,
                "explanation": "Preparing physical playlist folder proposal.",
            },
        ]
    )

    res = run_agent_command(
        db_path=db_path,
        provider=provider,
        command="Find 3 relaxing songs and create a physical playlist folder called Chill Box",
        thread_id="multistep-1",
        root_path=str(lib_root),
    )
    assert res["activity"]["iterations"] == 2
    assert res["activity"]["execution_status"] == "awaiting_human_approval"
    assert res["pending_approval"]["storage_mode"] == "physical_folder"

    resumed = resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id="multistep-1",
        run_id=res["run_id"],
        decision="approve",
    )
    assert resumed["execution_status"] == "completed"
    folder = lib_root / "Playlists" / "Chill Box"
    assert folder.is_dir()
    assert (folder / "Chill Box.m3u8").is_file()

    # Duplicate resume must be blocked
    with pytest.raises(ValueError, match="not awaiting approval|already been executed"):
        resume_agent_run(
            db_path=db_path,
            provider=None,
            thread_id="multistep-1",
            run_id=res["run_id"],
            decision="approve",
        )


def test_thread_mismatch_and_expired_proposal_rejected(tmp_path: Path) -> None:
    db_path, lib_root, _ = _setup_library(tmp_path, count=2)
    with get_connection(db_path) as conn:
        for row in conn.execute("SELECT track_id FROM tracks").fetchall():
            set_human_track_moods(conn, str(row["track_id"]), ["Emotional"])

    provider = ScriptedProvider(
        [
            {
                "user_intent": "Create playlist Expire Test",
                "selected_action": "create_playlist",
                "parameters": {"playlist_name": "Expire Test", "mood": "Emotional"},
                "goal_description": "Create playlist Expire Test",
                "target_count": 2,
                "explanation": "Preparing proposal.",
            }
        ]
    )
    res = run_agent_command(
        db_path=db_path,
        provider=provider,
        command="Create playlist Expire Test",
        thread_id="thread-a",
        root_path=str(lib_root),
    )

    with pytest.raises(ValueError, match="Thread ID does not match"):
        resume_agent_run(
            db_path=db_path,
            provider=None,
            thread_id="wrong-thread",
            run_id=res["run_id"],
            decision="approve",
        )

    # Expire the proposal in SQLite
    past = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()
    with get_connection(db_path) as conn:
        conn.execute(
            "UPDATE playlist_proposals SET expires_at = ? WHERE proposal_id = ?",
            (past, res["pending_approval"]["proposal_id"]),
        )
        conn.commit()

    resumed = resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id="thread-a",
        run_id=res["run_id"],
        decision="approve",
    )
    assert resumed["execution_status"] == "failed"
    assert "expired" in resumed["assistant_message"].lower()
    assert not (lib_root / "Playlists" / "Expire Test.m3u8").exists()
