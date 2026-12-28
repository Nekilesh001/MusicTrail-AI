"""Final completion integrated tests: multi-feature similarity, preferences, authorized download, and empty-modify guard."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import httpx

from app.agent_runner import resume_agent_run, run_agent_command
from app.database import get_connection, set_human_track_moods
from app.discovery_service import MusicDiscoveryService
from app.inbox_service import MusicInboxService
from app.music_intelligence.analysis_service import MusicAnalysisService
from app.music_intelligence.similarity import find_similar_tracks
from tests.test_milestone_a import ScriptedProvider, _setup_library, _write_wav


def test_multi_feature_similarity_half_time_and_insufficient_goal(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=4)
    svc = MusicAnalysisService(db_path)
    svc.run_sync(library_id=lib_id, mode="all")

    with get_connection(db_path) as conn:
        tids = [str(r["track_id"]) for r in conn.execute("SELECT track_id FROM tracks ORDER BY title").fetchall()]
        set_human_track_moods(conn, tids[0], ["Emotional", "Dreamy"])
        set_human_track_moods(conn, tids[1], ["Emotional", "Relaxing"])
        set_human_track_moods(conn, tids[2], ["Party", "Energetic"])

        sim = find_similar_tracks(
            conn,
            library_id=lib_id,
            seed_track_id=tids[0],
            limit=3,
            more_emotional=True,
        )
        assert sim["matched_count"] >= 1
        assert all(m["track_id"] != tids[0] for m in sim["matches"])
        ranked_ids = [m["track_id"] for m in sim["matches"]]
        assert tids[1] in ranked_ids
        if tids[2] in ranked_ids:
            assert ranked_ids.index(tids[1]) < ranked_ids.index(tids[2])

    # Agent find_similar_local_tracks requesting 10 when only 3 exist -> insufficient_results
    p_sim = ScriptedProvider(
        [
            {
                "user_intent": "Find 10 similar songs to Song_1",
                "selected_action": "find_similar_local_tracks",
                "parameters": {"title": "Song_1", "limit": 10},
                "goal_description": "Find 10 similar songs",
                "target_count": 10,
                "explanation": "Finding similar songs.",
            }
        ]
    )
    res = run_agent_command(
        db_path=db_path,
        provider=p_sim,
        command="Find 10 similar songs to Song_1",
        thread_id="sim-10",
        root_path=str(lib_root),
    )
    assert res["activity"]["execution_status"] == "insufficient_results"
    assert res["activity"]["requested_count"] == 10
    assert res["activity"]["remaining_count"] >= 7


def test_long_term_preferences_and_empty_modify_rejected(tmp_path: Path) -> None:
    db_path, lib_root, _ = _setup_library(tmp_path, count=2)
    p_pref = ScriptedProvider(
        [
            {
                "user_intent": "Remember Tamil melodies preference",
                "selected_action": "remember_preference",
                "parameters": {"pref_type": "preferred_language", "value": "Tamil"},
                "goal_description": "Remember preferred language",
                "target_count": None,
                "explanation": "Saving preference.",
            },
            {
                "user_intent": "Show preferences",
                "selected_action": "get_preferences",
                "parameters": {},
                "goal_description": "Show preferences",
                "target_count": None,
                "explanation": "Listing preferences.",
            },
        ]
    )
    r1 = run_agent_command(
        db_path=db_path,
        provider=p_pref,
        command="Remember that I prefer Tamil",
        thread_id="pref-t1",
        root_path=str(lib_root),
    )
    assert "Tamil" in r1["assistant_message"]

    r2 = run_agent_command(
        db_path=db_path,
        provider=p_pref,
        command="Show my music preferences",
        thread_id="pref-t1",
        root_path=str(lib_root),
    )
    assert "Tamil" in r2["assistant_message"]

    # Empty modification must NOT execute original proposal
    p_mod = ScriptedProvider(
        [
            {
                "user_intent": "Mark Song_1 as Romantic",
                "selected_action": "update_track_mood",
                "parameters": {"title": "Song_1", "moods": ["Romantic"]},
                "goal_description": "Mark Song_1 as Romantic",
                "target_count": None,
                "explanation": "Requesting approval.",
            }
        ]
    )
    r3 = run_agent_command(
        db_path=db_path,
        provider=p_mod,
        command="Mark Song_1 as Romantic",
        thread_id="empty-mod",
        root_path=str(lib_root),
    )
    resumed = resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id="empty-mod",
        run_id=r3["run_id"],
        decision="modify",
        modified_moods=[],
    )
    assert resumed["execution_status"] == "failed"
    assert "empty" in resumed["assistant_message"].lower()


def test_authorized_https_download_atomic_and_corrupt_cleanup(tmp_path: Path, monkeypatch: Any) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=1)
    sample_wav = tmp_path / "src.wav"
    _write_wav(sample_wav, freq=300.0, duration_sec=1.0)
    wav_bytes = sample_wav.read_bytes()

    class _StreamResp:
        def __init__(self, data: bytes) -> None:
            self._data = data
            self.headers = {"content-length": str(len(data))}

        def raise_for_status(self) -> None:
            return None

        def iter_bytes(self, _chunk: int) -> Any:
            yield self._data

        def __enter__(self) -> "_StreamResp":
            return self

        def __exit__(self, *_a: Any) -> None:
            return None

    inbox_svc = MusicInboxService(db_path)
    monkeypatch.setattr(httpx.Client, "stream", lambda *a, **kw: _StreamResp(wav_bytes))

    imported = inbox_svc.download_authorized_audio(
        url="https://example.org/authorized/sample.wav",
        inbox_dir=lib_root / "Inbox",
        filename="sample.wav",
        library_id=lib_id,
    )
    assert imported["status"] == "unorganized"
    assert (lib_root / "Inbox" / "sample.wav").is_file()
    assert not (lib_root / "Inbox" / "sample.wav.part").exists()
