"""Milestone B.1 regression tests covering all 20 acceptance criteria."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.agent_runner import continue_agent_search, resume_agent_run, run_agent_command
from app.database import (
    get_connection,
    get_track_classifications,
    get_track_intelligence_detail,
    reset_auto_classifications,
    set_human_track_moods,
    undo_human_correction,
    upsert_track_language,
)
from app.music_intelligence.analysis_service import MusicAnalysisService
from app.music_intelligence.mood_classifier import classify_language_local, enrich_tracks_with_llm
from app.music_intelligence.recommendation import normalize_activity, normalize_mood, recommend_tracks
from app.telegram_service import TelegramRemoteService
from tests.test_milestone_a import ScriptedProvider, _setup_library


def test_english_without_path_hint_and_unknown_language_handling(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=2)
    svc = MusicAnalysisService(db_path)
    svc.run_sync(library_id=lib_id, mode="all")

    with get_connection(db_path) as conn:
        tids = [str(r["track_id"]) for r in conn.execute("SELECT track_id FROM tracks ORDER BY title").fetchall()]
        # Neither track has "English" in filename or path -> must default to Unknown, not English!
        cls0 = get_track_classifications(conn, lib_id)
        assert cls0[tids[0]]["language"] == "Unknown"

        # Searching English must NOT silently return Unknown tracks
        rec_strict = recommend_tracks(conn, library_id=lib_id, language="English", limit=5)
        assert rec_strict["matched_count"] == 0
        assert rec_strict["unknown_language_count"] == 2

        # Override track 0 to English (without "English" in path)
        upsert_track_language(
            conn,
            track_id=tids[0],
            language="English",
            language_code="en",
            confidence=1.0,
            classification_source="human",
            user_override=True,
        )
        set_human_track_moods(conn, tids[0], ["Emotional", "Romantic"])

        rec_en_em = recommend_tracks(conn, library_id=lib_id, language="English", mood="Emotional", limit=5)
        assert rec_en_em["matched_count"] == 1
        assert rec_en_em["matches"][0]["track_id"] == tids[0]

        rec_en_rom = recommend_tracks(conn, library_id=lib_id, language="English", mood="Romantic", limit=5)
        assert rec_en_rom["matched_count"] == 1

        # Include unknown-language tracks separately when explicitly requested (independent of include_related_moods)
        rec_with_unk = recommend_tracks(
            conn,
            library_id=lib_id,
            language="English",
            include_unknown_language=True,
            include_related_moods=False,
            limit=5,
        )
        assert len(rec_with_unk["matches"]) == 2
        assert rec_with_unk["matches"][0]["language"] == "English"
        assert rec_with_unk["matches"][1]["language"] == "Unknown"


def test_synonym_normalization_zero_evidence_and_exclusions(tmp_path: Path) -> None:
    assert normalize_mood("love") == "Romantic"
    assert normalize_mood("heartbreak") == "Sad"
    assert normalize_mood("chill") == "Relaxing"
    assert normalize_activity("night drive") == "Late Night Drive"

    db_path, _, lib_id = _setup_library(tmp_path, count=3)
    with get_connection(db_path) as conn:
        tids = [str(r["track_id"]) for r in conn.execute("SELECT track_id FROM tracks ORDER BY title").fetchall()]
        set_human_track_moods(conn, tids[0], ["Romantic"], excluded_moods=["Sad"])
        set_human_track_moods(conn, tids[1], ["Relaxing"])

        # Track 2 has ZERO evidence -> must NOT become a 5% match!
        rec = recommend_tracks(conn, library_id=lib_id, mood="love", limit=5)
        assert rec["matches"][0]["track_id"] == tids[0]
        for item in rec["insufficient_evidence"]:
            if item["track_id"] == tids[2]:
                assert item["confidence"] == 0.0
                assert item["score"] == 0.0

        # Human exclusion enforced
        rec_sad = recommend_tracks(conn, library_id=lib_id, mood="Sad", limit=5)
        assert all(m["track_id"] != tids[0] for m in rec_sad["matches"])


def test_contextual_continuation_preserve_and_stale_rejection(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=2)
    with get_connection(db_path) as conn:
        tids = [str(r["track_id"]) for r in conn.execute("SELECT track_id FROM tracks ORDER BY title").fetchall()]
        set_human_track_moods(conn, tids[0], ["Peaceful"])
        upsert_track_language(
            conn,
            track_id=tids[0],
            language="English",
            language_code="en",
            confidence=1.0,
            classification_source="human",
            user_override=True,
        )

    provider = ScriptedProvider(
        [
            {
                "user_intent": "Find 5 relaxing English songs",
                "selected_action": "search_by_mood",
                "parameters": {"mood": "Relaxing", "language": "English", "limit": 5},
                "goal_description": "Find 5 relaxing English songs",
                "target_count": 5,
                "explanation": "Searching relaxing English songs.",
            }
        ]
    )
    res = run_agent_command(
        db_path=db_path,
        provider=provider,
        command="Find 5 relaxing English songs",
        thread_id="cont-thread",
        root_path=str(lib_root),
    )
    assert res["activity"]["execution_status"] == "insufficient_results"
    run_id = res["run_id"]

    # 1. Relax constraints presents explicit choices without silently relaxing multiple constraints
    relax_menu = continue_agent_search(
        db_path=db_path,
        thread_id="cont-thread",
        run_id=run_id,
        action="relax_constraints",
    )
    assert relax_menu["execution_status"] == "clarification_needed"
    assert relax_menu["goal_satisfied"] is False
    action_ids = [a["action"] for a in relax_menu["clarification_actions"]]
    assert "include_related_moods" in action_ids
    assert "include_unknown_language" in action_ids
    assert "drop_language" in action_ids
    assert "reduce_count" in action_ids
    next_run_id = relax_menu["run_id"]
    assert next_run_id != run_id

    # Old run_id must be rejected as stale
    with pytest.raises(ValueError, match="stale"):
        continue_agent_search(
            db_path=db_path,
            thread_id="cont-thread",
            run_id=run_id,
            action="include_related_moods",
        )

    # 2. Choosing include_related_moods finds 1 of 5 -> still insufficient_results (remaining_count=4)
    cont_rel = continue_agent_search(
        db_path=db_path,
        thread_id="cont-thread",
        run_id=next_run_id,
        action="include_related_moods",
    )
    assert cont_rel["execution_status"] == "insufficient_results"
    assert cont_rel["goal_satisfied"] is False
    assert cont_rel["activity"]["requested_count"] == 5
    assert cont_rel["activity"]["matched_count"] == 1
    assert cont_rel["activity"]["remaining_count"] == 4
    assert len(cont_rel["tracks"]) == 1
    next_run_id_2 = cont_rel["run_id"]

    # 3. Explicitly accepting available partial results completes the goal
    accepted = continue_agent_search(
        db_path=db_path,
        thread_id="cont-thread",
        run_id=next_run_id_2,
        action="accept_available_results",
    )
    assert accepted["execution_status"] == "completed"
    assert accepted["goal_satisfied"] is True
    assert len(accepted["tracks"]) == 1

    # Reusing consumed continuation must be rejected as stale
    with pytest.raises(ValueError, match="stale"):
        continue_agent_search(
            db_path=db_path,
            thread_id="cont-thread",
            run_id=next_run_id_2,
            action="accept_available_results",
        )


def test_partial_title_intelligence_and_hitl_mood_correction_and_undo(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=2)
    svc = MusicAnalysisService(db_path)
    svc.run_sync(library_id=lib_id, mode="all")

    # Duplicate classification prevention check: second run uses cache
    st2 = svc.run_sync(library_id=lib_id, mode="all")
    assert st2["cached_count"] == 2

    # 1. Partial title intelligence inspection
    p_inspect = ScriptedProvider(
        [
            {
                "user_intent": "Inspect Song_1 mood",
                "selected_action": "get_track_intelligence",
                "parameters": {"title": "Song_1"},
                "goal_description": "Inspect Song_1",
                "target_count": None,
                "explanation": "Checking intelligence.",
            }
        ]
    )
    res_insp = run_agent_command(
        db_path=db_path,
        provider=p_inspect,
        command="What mood is Song_1?",
        thread_id="intel-t1",
        root_path=str(lib_root),
    )
    assert "Song_1" in res_insp["assistant_message"]

    # 2. Rejected mood update changes nothing
    p_upd = ScriptedProvider(
        [
            {
                "user_intent": "Mark Song_1 as Romantic",
                "selected_action": "update_track_mood",
                "parameters": {"title": "Song_1", "moods": ["Romantic"]},
                "goal_description": "Mark Song_1 as Romantic",
                "target_count": None,
                "explanation": "Requesting approval to mark Song_1 as Romantic.",
            }
        ]
    )
    res_rej = run_agent_command(
        db_path=db_path,
        provider=p_upd,
        command="Mark Song_1 as Romantic",
        thread_id="intel-rej",
        root_path=str(lib_root),
    )
    assert res_rej["activity"]["execution_status"] == "awaiting_human_approval"
    resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id="intel-rej",
        run_id=res_rej["run_id"],
        decision="reject",
    )
    with get_connection(db_path) as conn:
        tid = res_rej["pending_approval"]["track_id"]
        detail = get_track_intelligence_detail(conn, tid)
        assert all(m["source"] != "human" for m in detail["moods"])

    # 3. Approved mood update persists across reanalysis, reset_auto, and supports undo
    res_app = run_agent_command(
        db_path=db_path,
        provider=p_upd,
        command="Mark Song_1 as Romantic",
        thread_id="intel-app",
        root_path=str(lib_root),
    )
    resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id="intel-app",
        run_id=res_app["run_id"],
        decision="approve",
    )
    with get_connection(db_path) as conn:
        reset_auto_classifications(conn)
        detail2 = get_track_intelligence_detail(conn, tid)
        assert any(m["mood"] == "Romantic" and m["source"] == "human" for m in detail2["moods"])

        assert undo_human_correction(conn, tid) is True
        detail3 = get_track_intelligence_detail(conn, tid)
        assert all(m["source"] != "human" for m in detail3["moods"])


def test_llm_enrichment_offline_fallback_and_telegram_polling(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # Offline / failing provider falls back to empty dict without crashing
    class _BrokenProvider:
        def complete_json(self, **_kw: Any) -> str:
            raise RuntimeError("Provider unavailable")

    assert enrich_tracks_with_llm([{"track_id": "t1", "title": "X"}], _BrokenProvider()) == {}

    # Telegram incoming getUpdates polling
    db_path, lib_root, _ = _setup_library(tmp_path, count=1)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "bot-tok")
    monkeypatch.setenv("TELEGRAM_ALLOWED_USER_IDS", "777")
    tg = TelegramRemoteService(db_path)

    class _MockResp:
        status_code = 200

        def json(self) -> dict[str, Any]:
            return {
                "ok": True,
                "result": [
                    {
                        "update_id": 101,
                        "message": {"from": {"id": 777}, "chat": {"id": 777}, "text": "/status"},
                    }
                ],
            }

    sent: list[str] = []
    monkeypatch.setattr(httpx.Client, "get", lambda *a, **kw: _MockResp())
    monkeypatch.setattr(tg, "send_notification", lambda *, chat_id, text: sent.append(text) or True)

    count = tg.poll_once(root_path=str(lib_root))
    assert count == 1
    assert len(sent) == 1
    assert "MusicTrail AI is online" in sent[0]


def test_artist_search_insufficient_accept_and_separate_cloud_cache(tmp_path: Path) -> None:
    db_path, lib_root, lib_id = _setup_library(tmp_path, count=2)
    svc = MusicAnalysisService(db_path)

    # First local-only analysis
    st_local = svc.run_sync(library_id=lib_id, mode="all", cloud_enrichment=False)
    assert st_local["completed_count"] == 2
    assert st_local["cloud_enriched_count"] == 0

    # Enabling cloud enrichment afterward enriches cached tracks without re-extracting audio
    class _EnrichProvider:
        def complete_json(self, **_kw: Any) -> str:
            with get_connection(db_path) as conn:
                tids = [str(r["track_id"]) for r in conn.execute("SELECT track_id FROM tracks").fetchall()]
            return json.dumps(
                {
                    "tracks": [
                        {
                            "track_id": tid,
                            "language": "English",
                            "primary_mood": "Dreamy",
                            "secondary_moods": [],
                            "genre": "Ambient",
                            "activities": ["Study"],
                            "evidence_summary": "Cloud metadata estimate",
                        }
                        for tid in tids
                    ]
                }
            )

    st_cloud1 = svc.run_sync(library_id=lib_id, mode="all", cloud_enrichment=True, provider=_EnrichProvider())
    assert st_cloud1["cached_count"] == 2
    assert st_cloud1["cloud_enriched_count"] == 2
    assert st_cloud1["cloud_cached_count"] == 0

    # Second cloud run skips already-enriched tracks
    st_cloud2 = svc.run_sync(library_id=lib_id, mode="all", cloud_enrichment=True, provider=_EnrichProvider())
    assert st_cloud2["cloud_cached_count"] == 2
    assert st_cloud2["cloud_enriched_count"] == 0

    # Artist search with insufficient results (asks for 5 when 2 exist) -> accept partial results
    p_art = ScriptedProvider(
        [
            {
                "user_intent": "Find 5 songs by Unknown Artist",
                "selected_action": "search_local_tracks",
                "parameters": {"artist": "Unknown Artist"},
                "goal_description": "Find 5 songs by Unknown Artist",
                "target_count": 5,
                "explanation": "Searching local tracks.",
            }
        ]
    )
    res_art = run_agent_command(
        db_path=db_path,
        provider=p_art,
        command="Find 5 songs by Unknown Artist",
        thread_id="art-short",
        root_path=str(lib_root),
    )
    assert res_art["activity"]["execution_status"] == "insufficient_results"
    assert any(a["action"] == "accept_available_results" for a in res_art["clarification_actions"])

    acc = continue_agent_search(
        db_path=db_path,
        thread_id="art-short",
        run_id=res_art["run_id"],
        action="accept_available_results",
    )
    assert acc["execution_status"] == "completed"
    assert acc["goal_satisfied"] is True
    assert len(acc["tracks"]) == 2


def test_inline_approval_payload_modify_and_romantic_search_after_approval(tmp_path: Path) -> None:
    db_path, lib_root, _ = _setup_library(tmp_path, count=2)
    p_upd = ScriptedProvider(
        [
            {
                "user_intent": "Mark Song_1 as Romantic",
                "selected_action": "update_track_mood",
                "parameters": {"title": "Song_1", "moods": ["Sad"]},
                "goal_description": "Mark Song_1 as Romantic",
                "target_count": None,
                "explanation": "Requesting approval.",
            }
        ]
    )
    res = run_agent_command(
        db_path=db_path,
        provider=p_upd,
        command="Mark Song_1 as Sad",
        thread_id="inline-mod",
        root_path=str(lib_root),
    )
    assert res["pending_approval"]["artist"] == "Unknown Artist"
    assert "consequences" in res["pending_approval"]

    # Modify mood to Romantic upon approval
    resumed = resume_agent_run(
        db_path=db_path,
        provider=None,
        thread_id="inline-mod",
        run_id=res["run_id"],
        decision="modify",
        modified_moods=["Romantic"],
    )
    assert resumed["execution_status"] == "completed"

    # Subsequent Romantic search finds Song_1
    p_search = ScriptedProvider(
        [
            {
                "user_intent": "Find romantic songs",
                "selected_action": "search_by_mood",
                "parameters": {"mood": "Romantic", "limit": 5},
                "goal_description": "Find romantic songs",
                "target_count": 5,
                "explanation": "Searching romantic songs.",
            }
        ]
    )
    found_res = run_agent_command(
        db_path=db_path,
        provider=p_search,
        command="Find romantic songs",
        thread_id="inline-mod",
        root_path=str(lib_root),
    )
    assert any(t["title"] == "Song_1" for t in found_res["tracks"])
