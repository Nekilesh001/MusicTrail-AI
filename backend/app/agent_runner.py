"""Stage 3A.2 LangGraph StateGraph agent loop, working memory, and playback acknowledgement."""

from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, TypedDict

from langgraph.checkpoint.sqlite import SqliteSaver
from langgraph.graph import END, StateGraph
from langgraph.types import Command, interrupt

from .database import (
    add_user_preference,
    create_playlist_proposal,
    get_agent_run,
    get_agent_search_context,
    get_connection,
    get_library_by_id,
    get_library_by_root,
    get_playlist_proposal,
    get_preferences,
    get_receipt_by_proposal,
    get_track_intelligence_detail,
    get_track_with_library,
    get_tracks_by_ids,
    list_artists,
    list_playlists,
    list_user_preferences,
    load_agent_thread_state,
    query_tracks,
    record_execution_receipt,
    save_agent_search_context,
    save_agent_thread_state,
    set_human_track_moods,
    update_agent_search_context_status,
    update_playlist_proposal_status,
    upsert_agent_run,
    upsert_conversation,
    upsert_playlist,
    upsert_track_language,
)
from .discovery_service import DiscoveryError, MusicDiscoveryService
from .input_contracts import AgentConversationState, InputType, normalize_text_command
from .llm.base import LLMProvider
from .llm.schemas import StructuredDecision, compute_action_metadata
from .music_intelligence.mood_classifier import normalize_language
from .music_intelligence.recommendation import normalize_mood, recommend_tracks
from .music_intelligence.similarity import find_similar_tracks
from .playlists import (
    build_playlist_preview,
    compute_file_fingerprint,
    discover_disk_playlists,
    read_m3u8_playlist,
    resolve_safe_playlist_destination,
    validate_playlist_name,
    write_m3u8_playlist,
    write_physical_playlist_folder,
)

MAX_MODEL_DECISIONS = 8
MAX_CONSECUTIVE_NO_PROGRESS = 2


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class AgentGraphState(TypedDict):
    thread_id: str
    run_id: str
    root_path: str | None
    command: str
    input_type: str
    model_decisions_count: int
    consecutive_no_progress: int
    cancelled: bool
    needs_followup_turn: bool
    should_continue: bool
    candidate_tracks: list[dict[str, Any]]
    last_decision: dict[str, Any] | None
    steps: list[dict[str, Any]]
    assistant_message: str
    tracks: list[dict[str, Any]]
    online_candidates: list[dict[str, Any]]
    playlists: list[dict[str, Any]]
    playback_command: dict[str, Any] | None
    playlist_proposal_request: dict[str, Any] | None
    selected_track_ids: list[str]
    requested_count: int | None
    matched_count: int | None
    remaining_count: int | None
    goal_satisfied: bool
    execution_status: str
    clarification_options: list[str]
    clarification_actions: list[dict[str, str]]
    executed_queries: list[str]
    pending_approval: dict[str, Any] | None
    approval_decision: dict[str, Any] | None
    # Working memory persisted across turns
    wm_state: dict[str, Any]
    wm_last_results: list[dict[str, Any]]
    wm_search_history: list[dict[str, Any]]
    wm_recently_played: list[dict[str, Any]]
    wm_current_playback: dict[str, Any]
    wm_pending_goal: dict[str, Any] | None


def _load_thread_memory(
    db_path: Path,
    thread_id: str,
) -> tuple[
    AgentConversationState,
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    dict[str, Any],
    dict[str, Any] | None,
]:
    with get_connection(db_path) as conn:
        raw = load_agent_thread_state(conn, thread_id)
    if not raw:
        state = AgentConversationState(
            conversation_id=thread_id,
            thread_id=thread_id,
            run_id=uuid.uuid4().hex[:12],
        )
        return (
            state,
            [],
            [],
            [],
            {"state": "idle", "track_id": None, "title": None, "artist": None, "playback_request_id": None},
            None,
        )

    last_results = list(raw.pop("last_search_results", []))
    search_history = list(raw.pop("search_history", []))
    recently_played = list(raw.pop("recently_played", []))
    current_playback = dict(
        raw.pop(
            "current_playback",
            {"state": "idle", "track_id": None, "title": None, "artist": None, "playback_request_id": None},
        )
    )
    pending_goal = raw.pop("pending_goal", None)
    state = AgentConversationState.model_validate(raw)
    return state, last_results, search_history, recently_played, current_playback, pending_goal


def _save_thread_memory(
    db_path: Path,
    state: AgentConversationState,
    *,
    last_results: list[dict[str, Any]],
    search_history: list[dict[str, Any]],
    recently_played: list[dict[str, Any]],
    current_playback: dict[str, Any],
    pending_goal: dict[str, Any] | None,
) -> None:
    payload = state.model_dump()
    payload["last_search_results"] = last_results[:50]
    payload["search_history"] = search_history[-50:]
    payload["recently_played"] = recently_played[-50:]
    payload["current_playback"] = current_playback
    payload["pending_goal"] = pending_goal
    with get_connection(db_path) as conn:
        save_agent_thread_state(conn, state.thread_id, payload)


def _search_tracks_in_db(
    db_path: Path,
    root_path: str | None,
    params: dict[str, Any],
    target_count: int | None,
) -> tuple[list[dict[str, Any]], str | None]:
    if not root_path or not root_path.strip():
        return [], "No music library folder is currently selected."

    resolved_root = str(Path(root_path).resolve())
    with get_connection(db_path) as conn:
        lib = get_library_by_root(conn, resolved_root)
        if not lib:
            return [], "The selected music folder has not been scanned yet."

        lib_id = int(lib["id"])
        artist = params.get("artist")
        search_term = (
            params.get("query")
            or params.get("album")
            or params.get("mood")
            or params.get("language")
        )
        tracks = query_tracks(conn, lib_id, artist=artist, search=search_term)
        if not tracks and artist:
            tracks = query_tracks(conn, lib_id, search=artist)

    limit = target_count if target_count is not None else 50
    return tracks[:limit], None


def _get_candidate_batch(
    db_path: Path,
    root_path: str | None,
    limit: int = 40,
) -> list[dict[str, Any]]:
    if not root_path or not root_path.strip():
        return []
    resolved_root = str(Path(root_path).resolve())
    with get_connection(db_path) as conn:
        lib = get_library_by_root(conn, resolved_root)
        if not lib:
            return []
        return query_tracks(conn, int(lib["id"]))[:limit]


def _last_searched_artist(search_history: list[dict[str, Any]]) -> str | None:
    for entry in reversed(search_history):
        if entry.get("artist"):
            return str(entry["artist"])
    return None


def _norm_title(val: Any) -> str:
    import re

    cleaned = re.sub(r"\.(mp3|wav|flac|ogg|opus)$", "", str(val or "").strip(), flags=re.IGNORECASE)
    return re.sub(r"[\s_\-]+", " ", cleaned).strip().lower()


def _resolve_track_from_context(
    db_path: Path,
    root_path: str | None,
    params: dict[str, Any],
    last_results: list[dict[str, Any]],
    current_playback: dict[str, Any],
) -> tuple[str, dict[str, Any] | list[dict[str, Any]] | None]:
    """Resolve a track by ID, 1-based index, normalized partial title, or active playback."""
    if params.get("track_id"):
        with get_connection(db_path) as conn:
            tr = get_track_with_library(conn, str(params["track_id"]))
        return ("found", tr) if tr else ("none", None)

    if params.get("index") is not None:
        idx = int(params["index"]) - 1
        if 0 <= idx < len(last_results):
            return ("found", last_results[idx])
        return ("none", None)

    title_q = _norm_title(params.get("title"))
    if title_q:
        # 1. Check recent results first
        recent_matches = [
            t for t in last_results if title_q in _norm_title(t.get("title"))
        ]
        if len(recent_matches) == 1:
            return ("found", recent_matches[0])
        if len(recent_matches) > 1:
            return ("ambiguous", recent_matches[:5])

        # 2. Check full library
        if root_path and root_path.strip():
            resolved_root = str(Path(root_path).resolve())
            with get_connection(db_path) as conn:
                lib = get_library_by_root(conn, resolved_root)
                if lib:
                    all_tracks = query_tracks(conn, int(lib["id"]))
                    exact = [t for t in all_tracks if _norm_title(t.get("title")) == title_q]
                    if len(exact) == 1:
                        return ("found", exact[0])
                    partial = [t for t in all_tracks if title_q in _norm_title(t.get("title"))]
                    if len(partial) == 1:
                        return ("found", partial[0])
                    if len(partial) > 1:
                        return ("ambiguous", partial[:5])
        return ("none", None)

    if current_playback.get("track_id"):
        with get_connection(db_path) as conn:
            tr = get_track_with_library(conn, str(current_playback["track_id"]))
        if tr:
            return ("found", tr)

    if len(last_results) == 1:
        return ("found", last_results[0])

    return ("none", None)


def _build_agent_graph(db_path: Path, provider: LLMProvider):
    """Compile a LangGraph StateGraph for bounded iterative agent execution."""

    def decide_node(gs: AgentGraphState) -> dict[str, Any]:
        if gs["cancelled"]:
            return {
                "should_continue": False,
                "execution_status": "cancelled",
                "assistant_message": "Run cancelled.",
            }
        if gs["model_decisions_count"] >= MAX_MODEL_DECISIONS:
            return {
                "should_continue": False,
                "execution_status": "stopped_max_decisions",
                "assistant_message": "Stopped after reaching the maximum of 8 model decisions for this run.",
            }
        if gs["consecutive_no_progress"] >= MAX_CONSECUTIVE_NO_PROGRESS:
            return {
                "should_continue": False,
                "execution_status": "stopped_no_progress",
                "assistant_message": "Stopped after two consecutive steps made no further progress.",
            }

        lib_context: dict[str, Any] = {"library_scanned": False, "track_count": 0}
        root_path = gs["root_path"]
        if root_path and root_path.strip():
            resolved_root = str(Path(root_path).resolve())
            with get_connection(db_path) as conn:
                lib = get_library_by_root(conn, resolved_root)
                if lib:
                    all_tracks = query_tracks(conn, int(lib["id"]))
                    artists = list_artists(conn, int(lib["id"]))
                    lib_context = {
                        "library_scanned": True,
                        "track_count": len(all_tracks),
                        "sample_artists": artists[:15],
                    }

        wm_state = gs["wm_state"]
        wm_summary = {
            "last_searched_artist": _last_searched_artist(gs["wm_search_history"]),
            "search_history": gs["wm_search_history"][-5:],
            "artist_preferences": wm_state.get("artist_preferences", []),
            "current_playback": gs["wm_current_playback"],
            "recently_played": gs["wm_recently_played"][-5:],
            "selected_track_count": len(wm_state.get("selected_tracks", [])),
            "playlist_name": wm_state.get("playlist_name"),
            "pending_goal": gs["wm_pending_goal"],
            "last_search_results": [
                {
                    "index": idx + 1,
                    "track_id": t["track_id"],
                    "title": t["title"],
                    "artist": t["artist"],
                }
                for idx, t in enumerate(gs["wm_last_results"][:10])
            ],
        }

        context: dict[str, Any] = {
            **lib_context,
            "working_memory": wm_summary,
            "previous_steps": [
                {"iteration": s["iteration"], "tool": s["tool"], "outcome": s["outcome"]}
                for s in gs["steps"]
            ],
        }
        if gs["candidate_tracks"]:
            context["candidate_tracks"] = [
                {
                    "track_id": t["track_id"],
                    "title": t["title"],
                    "artist": t["artist"],
                    "album": t["album"],
                    "fmt": t["fmt"],
                }
                for t in gs["candidate_tracks"]
            ]

        remaining_budget = max(1, MAX_MODEL_DECISIONS - gs["model_decisions_count"])
        max_attempts = min(2, remaining_budget)
        decision, attempts_used = provider.decide_action_with_recovery(
            gs["command"],
            context=context,
            max_attempts=max_attempts,
        )

        return {
            "model_decisions_count": gs["model_decisions_count"] + attempts_used,
            "last_decision": decision.model_dump(),
            "needs_followup_turn": False,
        }

    def execute_node(gs: AgentGraphState) -> dict[str, Any]:
        raw_dec = gs["last_decision"]
        if not raw_dec:
            return {"needs_followup_turn": False, "execution_status": "error"}

        decision = StructuredDecision.model_validate(raw_dec)
        meta = compute_action_metadata(decision)
        action = decision.selected_action
        params = decision.parameters
        iter_num = len(gs["steps"]) + 1

        wm_state = dict(gs["wm_state"])
        wm_state["current_goal"] = decision.goal_description
        last_results = list(gs["wm_last_results"])
        search_history = list(gs["wm_search_history"])
        recently_played = list(gs["wm_recently_played"])
        current_playback = dict(gs["wm_current_playback"])
        pending_goal = gs["wm_pending_goal"]

        matched_tracks = list(gs["tracks"])
        online_candidates = list(gs.get("online_candidates", []))
        found_playlists = list(gs["playlists"])
        playback_cmd = gs["playback_command"]
        proposal_req = gs["playlist_proposal_request"]
        candidate_tracks = list(gs["candidate_tracks"])

        requested_count = decision.target_count or gs["requested_count"]
        matched_count = gs["matched_count"]
        remaining_count = gs["remaining_count"]
        goal_satisfied = False
        execution_status = "completed"
        assistant_message = decision.explanation
        clarification_options: list[str] = []
        clarification_actions: list[dict[str, str]] = []
        needs_followup_turn = False
        made_progress = False
        step_outcome = "Completed"
        result_count = 0
        executed_queries = list(gs.get("executed_queries", []))
        pending_approval = gs.get("pending_approval")

        query_sig = f"{action}:{json.dumps(params, sort_keys=True)}"

        if action == "search_by_mood":
            if not gs["root_path"] or not gs["root_path"].strip():
                execution_status = "blocked"
                step_outcome = "No music library folder is currently selected."
                assistant_message = step_outcome
            elif query_sig in executed_queries:
                execution_status = "insufficient_results"
                step_outcome = "Skipped duplicate mood search that already ran."
                assistant_message = "Already searched with those mood criteria; please adjust your request or provide feedback."
            else:
                executed_queries.append(query_sig)
                resolved_root = str(Path(gs["root_path"]).resolve())
                with get_connection(db_path) as conn:
                    lib = get_library_by_root(conn, resolved_root)
                    if not lib:
                        execution_status = "blocked"
                        step_outcome = "The selected music folder has not been scanned yet."
                        assistant_message = step_outcome
                    else:
                        rec = recommend_tracks(
                            conn,
                            library_id=int(lib["id"]),
                            mood=params.get("mood"),
                            activity=params.get("activity"),
                            artist=params.get("artist"),
                            language=params.get("language"),
                            excluded_artists=params.get("excluded_artists"),
                            preferred_genres=params.get("preferred_genres"),
                            rejected_track_ids=wm_state.get("rejected_tracks", []),
                            limit=requested_count or params.get("limit") or 5,
                        )
                        found_recs = rec["matches"]
                        low_conf = rec["low_confidence_suggestions"]
                        matched_tracks = found_recs
                        last_results = found_recs
                        result_count = len(found_recs)
                        matched_count = result_count
                        made_progress = result_count > 0
                        search_history.append(
                            {
                                "artist": params.get("artist"),
                                "query": gs["command"],
                                "mood": params.get("mood") or params.get("activity"),
                                "matched_count": result_count,
                                "timestamp": _utc_now(),
                            }
                        )
                        if requested_count is not None:
                            remaining_count = max(0, requested_count - result_count)
                            goal_satisfied = result_count >= requested_count
                        else:
                            remaining_count = 0
                            goal_satisfied = result_count > 0

                        if result_count == 0 and low_conf:
                            matched_tracks = low_conf
                            last_results = low_conf
                            execution_status = "insufficient_results"
                            step_outcome = f"0 confident mood matches; surfaced {len(low_conf)} low-confidence suggestion(s)."
                            assistant_message = (
                                "No high-confidence mood matches were found (run Music Analysis in Settings or edit track moods), "
                                f"but here are {len(low_conf)} low-confidence suggestion(s)."
                            )
                            clarification_options = [
                                "Analyze library in Settings",
                                "Change mood or criteria",
                                "Cancel the request",
                            ]
                            clarification_actions = [
                                {"action": "analyze_library", "label": "Analyze library in Settings"},
                                {"action": "change_search_criteria", "label": "Change mood or criteria"},
                                {"action": "cancel_request", "label": "Cancel the request"},
                            ]
                            save_agent_search_context(
                                conn,
                                run_id=gs["run_id"],
                                thread_id=gs["thread_id"],
                                context={
                                    "original_goal": decision.goal_description,
                                    "mood": params.get("mood"),
                                    "activity": params.get("activity"),
                                    "artist": params.get("artist"),
                                    "language": params.get("language"),
                                    "requested_count": requested_count or params.get("limit") or 5,
                                    "excluded_artists": params.get("excluded_artists", []),
                                    "rejected_track_ids": wm_state.get("rejected_tracks", []),
                                    "previous_results": [t["track_id"] for t in low_conf],
                                    "root_path": gs["root_path"],
                                },
                            )
                        elif result_count == 0:
                            execution_status = "insufficient_results"
                            unk_note = (
                                f" ({rec['unknown_language_count']} track(s) have Unknown language.)"
                                if rec.get("unknown_language_count")
                                else ""
                            )
                            step_outcome = f"Found 0 matching tracks for the requested mood/constraints.{unk_note}"
                            assistant_message = (
                                f"No matching tracks were found for those mood and constraint criteria.{unk_note}"
                            )
                            clarification_options = [
                                "Relax constraints",
                                "Change search criteria",
                                "Cancel the request",
                            ]
                            clarification_actions = [
                                {"action": "relax_constraints", "label": "Relax constraints"},
                                {"action": "change_search_criteria", "label": "Change search criteria"},
                                {"action": "cancel_request", "label": "Cancel the request"},
                            ]
                            if rec.get("unknown_language_count"):
                                clarification_options.insert(0, "Include unknown-language tracks")
                                clarification_actions.insert(
                                    0,
                                    {"action": "include_unknown_language", "label": "Include unknown-language tracks"},
                                )
                            save_agent_search_context(
                                conn,
                                run_id=gs["run_id"],
                                thread_id=gs["thread_id"],
                                context={
                                    "original_goal": decision.goal_description,
                                    "mood": params.get("mood"),
                                    "activity": params.get("activity"),
                                    "artist": params.get("artist"),
                                    "language": params.get("language"),
                                    "requested_count": requested_count or params.get("limit") or 5,
                                    "excluded_artists": params.get("excluded_artists", []),
                                    "rejected_track_ids": wm_state.get("rejected_tracks", []),
                                    "previous_results": [t["track_id"] for t in found_recs],
                                    "root_path": gs["root_path"],
                                },
                            )
                        elif requested_count is not None and result_count < requested_count:
                            execution_status = "insufficient_results"
                            step_outcome = f"Found {result_count} of {requested_count} requested mood match(es)."
                            assistant_message = (
                                f"Found {result_count} matching track(s), which is {remaining_count} short of "
                                f"your requested {requested_count}. Accept these, adjust criteria, or cancel?"
                            )
                            clarification_options = [
                                "Accept available results",
                                "Relax constraints",
                                "Change search criteria",
                                "Cancel the request",
                            ]
                            clarification_actions = [
                                {"action": "accept_available_results", "label": "Accept available results"},
                                {"action": "relax_constraints", "label": "Relax constraints"},
                                {"action": "change_search_criteria", "label": "Change search criteria"},
                                {"action": "cancel_request", "label": "Cancel the request"},
                            ]
                            save_agent_search_context(
                                conn,
                                run_id=gs["run_id"],
                                thread_id=gs["thread_id"],
                                context={
                                    "original_goal": decision.goal_description,
                                    "mood": params.get("mood"),
                                    "activity": params.get("activity"),
                                    "artist": params.get("artist"),
                                    "language": params.get("language"),
                                    "requested_count": requested_count or params.get("limit") or 5,
                                    "excluded_artists": params.get("excluded_artists", []),
                                    "rejected_track_ids": wm_state.get("rejected_tracks", []),
                                    "previous_results": [t["track_id"] for t in found_recs],
                                    "root_path": gs["root_path"],
                                },
                            )
                            pending_goal = {
                                "goal": decision.goal_description,
                                "requested_count": requested_count,
                                "matched_count": result_count,
                                "remaining_count": remaining_count,
                                "status": "insufficient_results",
                            }
                        else:
                            step_outcome = f"Recommended {result_count} track(s) matching your mood criteria."
                            assistant_message = f"Found {result_count} track(s) matching your mood request."
                            pending_goal = None
                            if (
                                ("playlist" in gs["command"].lower())
                                and gs["model_decisions_count"] < MAX_MODEL_DECISIONS
                            ):
                                wm_state["selected_tracks"] = [str(t["track_id"]) for t in matched_tracks]
                                needs_followup_turn = True
                                step_outcome += " Proceeding to prepare playlist."

        elif action == "search_local_tracks":
            if query_sig in executed_queries:
                execution_status = "insufficient_results"
                step_outcome = "Skipped repeated identical search query."
                assistant_message = "Already ran that exact search with no new results. Please adjust your criteria."
                clarification_options = ["Change search criteria", "Cancel the request"]
            else:
                executed_queries.append(query_sig)
                found, err = _search_tracks_in_db(
                    db_path, gs["root_path"], params, decision.target_count
                )
                if err:
                    execution_status = "blocked"
                    step_outcome = err
                    assistant_message = err
                else:
                    # If mood/descriptive query yielded 0 literal matches, check analyzed mood profiles first, then LLM candidate ranking
                    is_mood_or_vibe = bool(params.get("mood") or (params.get("query") and not params.get("artist")))
                    if len(found) == 0 and is_mood_or_vibe and gs["root_path"]:
                        resolved_root = str(Path(gs["root_path"]).resolve())
                        with get_connection(db_path) as conn:
                            lib = get_library_by_root(conn, resolved_root)
                            if lib:
                                rec = recommend_tracks(
                                    conn,
                                    library_id=int(lib["id"]),
                                    mood=params.get("mood") or params.get("query"),
                                    artist=params.get("artist"),
                                    language=params.get("language"),
                                    rejected_track_ids=wm_state.get("rejected_tracks", []),
                                    limit=requested_count or 5,
                                )
                                if rec["matches"]:
                                    found = rec["matches"]
                    if (
                        len(found) == 0
                        and is_mood_or_vibe
                        and not gs["candidate_tracks"]
                        and gs["model_decisions_count"] < MAX_MODEL_DECISIONS
                    ):
                        batch = _get_candidate_batch(db_path, gs["root_path"], limit=40)
                        if batch:
                            candidate_tracks = batch
                            needs_followup_turn = True
                            made_progress = True
                            execution_status = "ranking_candidates"
                            step_outcome = f"Retrieved {len(batch)} candidate track(s) for metadata-assisted mood ranking."
                            result_count = len(batch)
                        else:
                            matched_tracks = []
                            matched_count = 0
                            step_outcome = "No tracks in library to evaluate for mood."
                            assistant_message = "Your scanned music library has no tracks to match."
                    else:
                        matched_tracks = found
                        last_results = found
                        result_count = len(found)
                        matched_count = result_count
                        made_progress = result_count > 0
                        search_history.append(
                            {
                                "artist": params.get("artist"),
                                "query": params.get("query"),
                                "mood": params.get("mood"),
                                "matched_count": result_count,
                                "timestamp": _utc_now(),
                            }
                        )

                        if requested_count is not None:
                            remaining_count = max(0, requested_count - result_count)
                            goal_satisfied = result_count >= requested_count
                        else:
                            remaining_count = 0
                            goal_satisfied = result_count > 0

                        if result_count == 0:
                            execution_status = "insufficient_results"
                            step_outcome = "Found 0 matching tracks in local library."
                            assistant_message = "No matching tracks were found in your scanned local library."
                            clarification_options = [
                                "Change search criteria",
                                "Cancel the request",
                            ]
                            clarification_actions = [
                                {"action": "change_search_criteria", "label": "Change search criteria"},
                                {"action": "cancel_request", "label": "Cancel the request"},
                            ]
                            with get_connection(db_path) as conn:
                                save_agent_search_context(
                                    conn,
                                    run_id=gs["run_id"],
                                    thread_id=gs["thread_id"],
                                    context={
                                        "original_goal": decision.goal_description,
                                        "mood": params.get("mood"),
                                        "activity": None,
                                        "artist": params.get("artist"),
                                        "language": params.get("language"),
                                        "requested_count": requested_count or 5,
                                        "excluded_artists": [],
                                        "rejected_track_ids": wm_state.get("rejected_tracks", []),
                                        "previous_results": [],
                                        "root_path": gs["root_path"],
                                    },
                                )
                        elif requested_count is not None and result_count < requested_count:
                            execution_status = "insufficient_results"
                            step_outcome = f"Found {result_count} of {requested_count} requested track(s) ({remaining_count} short)."
                            assistant_message = (
                                f"Found {result_count} matching track(s), which is {remaining_count} short of "
                                f"your requested {requested_count}. Would you like to accept these results, "
                                "change search criteria, or cancel?"
                            )
                            clarification_options = [
                                "Accept available results",
                                "Relax constraints",
                                "Change search criteria",
                                "Cancel the request",
                            ]
                            clarification_actions = [
                                {"action": "accept_available_results", "label": "Accept available results"},
                                {"action": "relax_constraints", "label": "Relax constraints"},
                                {"action": "change_search_criteria", "label": "Change search criteria"},
                                {"action": "cancel_request", "label": "Cancel the request"},
                            ]
                            with get_connection(db_path) as conn:
                                save_agent_search_context(
                                    conn,
                                    run_id=gs["run_id"],
                                    thread_id=gs["thread_id"],
                                    context={
                                        "original_goal": decision.goal_description,
                                        "mood": params.get("mood"),
                                        "activity": None,
                                        "artist": params.get("artist"),
                                        "language": params.get("language"),
                                        "requested_count": requested_count,
                                        "excluded_artists": [],
                                        "rejected_track_ids": wm_state.get("rejected_tracks", []),
                                        "previous_results": [str(t["track_id"]) for t in found],
                                        "root_path": gs["root_path"],
                                    },
                                )
                            pending_goal = {
                                "goal": decision.goal_description,
                                "requested_count": requested_count,
                                "matched_count": result_count,
                                "remaining_count": remaining_count,
                                "status": "insufficient_results",
                            }
                        else:
                            step_outcome = f"Found {result_count} matching track(s) in local library."
                            assistant_message = f"Found {result_count} matching track(s) in your local library."
                            pending_goal = None
                            if (
                                ("playlist" in gs["command"].lower())
                                and gs["model_decisions_count"] < MAX_MODEL_DECISIONS
                            ):
                                wm_state["selected_tracks"] = [str(t["track_id"]) for t in matched_tracks]
                                needs_followup_turn = True
                                step_outcome += " Proceeding to prepare playlist."

        elif action == "select_ranked_tracks":
            valid_by_id = {str(t["track_id"]): t for t in gs["candidate_tracks"]}
            requested_ids = [str(tid) for tid in params.get("track_ids", [])]
            validated_tracks = [valid_by_id[tid] for tid in requested_ids if tid in valid_by_id]
            rejected_ids = [tid for tid in requested_ids if tid not in valid_by_id]

            if decision.target_count:
                validated_tracks = validated_tracks[: decision.target_count]

            matched_tracks = validated_tracks
            last_results = validated_tracks
            candidate_tracks = []
            result_count = len(validated_tracks)
            matched_count = result_count
            made_progress = result_count > 0
            search_history.append(
                {
                    "artist": None,
                    "query": gs["command"],
                    "mood": params.get("inferred_mood"),
                    "matched_count": result_count,
                    "timestamp": _utc_now(),
                }
            )
            if requested_count is not None:
                remaining_count = max(0, requested_count - result_count)
                goal_satisfied = result_count >= requested_count
            else:
                goal_satisfied = result_count > 0

            mood_label = params.get("inferred_mood") or "requested mood"
            if result_count == 0:
                execution_status = "insufficient_results"
                step_outcome = "No candidate tracks matched the requested mood based on available metadata."
                assistant_message = (
                    "Your library metadata (titles, artists, albums) did not have enough information "
                    f"to confidently match '{mood_label}'."
                )
            else:
                note = f" (ignored {len(rejected_ids)} unverified ID(s))" if rejected_ids else ""
                step_outcome = f"Ranked {result_count} verified track(s) for inferred mood '{mood_label}'{note}."
                assistant_message = (
                    f"Selected {result_count} track(s) from your library based on metadata "
                    f"(inferred mood: {mood_label}; audio mood tags are not verified)."
                )

        elif action in {"recall_memory", "get_search_history", "get_recently_played", "get_selection", "get_current_track"}:
            made_progress = True
            goal_satisfied = True
            topic = params.get("topic", "all") if action == "recall_memory" else action
            if action == "get_search_history" or (action == "recall_memory" and topic in {"last_artist", "search_history"}):
                last_artist = _last_searched_artist(search_history)
                result_count = len(search_history)
                if topic == "last_artist":
                    assistant_message = (
                        f"The last artist you searched for was {last_artist}."
                        if last_artist
                        else "You have not searched for any artist in this conversation yet."
                    )
                    step_outcome = f"Recalled last searched artist: {last_artist or 'none'}."
                else:
                    artists_seq = [e["artist"] for e in search_history if e.get("artist")]
                    assistant_message = (
                        f"Recent artist searches: {', '.join(artists_seq[-10:])}."
                        if artists_seq
                        else "No search history recorded yet."
                    )
                    step_outcome = f"Retrieved {len(search_history)} search history entry(ies)."
            elif action == "get_recently_played" or (action == "recall_memory" and topic == "recently_played"):
                limit = int(params.get("limit") or 10)
                seen_ids: set[str] = set()
                distinct_recent: list[dict[str, Any]] = []
                for item in reversed(recently_played):
                    tid = str(item.get("track_id") or "")
                    if tid and tid not in seen_ids:
                        seen_ids.add(tid)
                        distinct_recent.append(item)
                result_count = len(recently_played)
                if distinct_recent:
                    recent_titles = [f"{r['title']} ({r['artist']})" for r in distinct_recent[:limit]]
                    assistant_message = f"Recently played: {', '.join(recent_titles)}."
                else:
                    assistant_message = "No tracks have been confirmed as played in this session yet."
                step_outcome = f"Retrieved {result_count} recently played event(s) ({len(distinct_recent)} distinct track(s))."
            elif action == "get_selection" or (action == "recall_memory" and topic == "selection"):
                sel = wm_state.get("selected_tracks", [])
                result_count = len(sel)
                assistant_message = f"You currently have {result_count} track(s) selected for a playlist."
                step_outcome = f"Retrieved {result_count} selected track(s)."
            elif action == "get_current_track" or (action == "recall_memory" and topic == "current_track"):
                if current_playback.get("track_id"):
                    assistant_message = (
                        f"Current track: '{current_playback['title']}' by {current_playback['artist']} "
                        f"(state: {current_playback['state']})."
                    )
                    result_count = 1
                else:
                    assistant_message = "No track is currently loaded in the player."
                step_outcome = f"Checked player state: {current_playback.get('state', 'idle')}."
            else:
                last_artist = _last_searched_artist(search_history)
                sel_count = len(wm_state.get("selected_tracks", []))
                assistant_message = (
                    f"Last searched artist: {last_artist or 'none'}. "
                    f"Selected tracks: {sel_count}. "
                    f"Player state: {current_playback.get('state', 'idle')}."
                )
                step_outcome = "Recalled working memory summary."

        elif action == "play_track":
            chosen: dict[str, Any] | None = None
            if params.get("index") is not None:
                idx = int(params["index"]) - 1
                if 0 <= idx < len(last_results):
                    chosen = last_results[idx]
            elif params.get("track_id"):
                with get_connection(db_path) as conn:
                    chosen = get_track_with_library(conn, str(params["track_id"]))
            elif params.get("query") and gs["root_path"]:
                found, _ = _search_tracks_in_db(db_path, gs["root_path"], {"query": params["query"]}, 1)
                chosen = found[0] if found else None

            if chosen:
                req_id = uuid.uuid4().hex
                playback_cmd = {
                    "request_id": req_id,
                    "action": "play",
                    "track": {
                        "track_id": chosen["track_id"],
                        "title": chosen["title"],
                        "artist": chosen["artist"],
                    },
                }
                current_playback = {
                    "state": "awaiting_confirmation",
                    "track_id": chosen["track_id"],
                    "title": chosen["title"],
                    "artist": chosen["artist"],
                    "playback_request_id": req_id,
                }
                execution_status = "awaiting_playback_confirmation"
                goal_satisfied = False  # Confirmed only via /api/agent/playback-ack!
                made_progress = True
                result_count = 1
                step_outcome = f"Dispatched playback request for '{chosen['title']}' (awaiting audio confirmation)."
                assistant_message = f"Starting playback of '{chosen['title']}' by {chosen['artist']}..."
            else:
                execution_status = "no_match"
                step_outcome = "Requested track could not be resolved."
                assistant_message = "I could not find that track in recent results or your library."

        elif action in {"pause_playback", "resume_playback", "next_track", "previous_track"}:
            action_map = {
                "pause_playback": "pause",
                "resume_playback": "resume",
                "next_track": "next",
                "previous_track": "previous",
            }
            req_id = uuid.uuid4().hex
            playback_cmd = {
                "request_id": req_id,
                "action": action_map[action],
                "track": None,
            }
            current_playback = {
                **current_playback,
                "state": "awaiting_confirmation",
                "playback_request_id": req_id,
            }
            execution_status = "awaiting_playback_confirmation"
            goal_satisfied = False
            made_progress = True
            step_outcome = f"Dispatched '{action_map[action]}' command (awaiting player confirmation)."
            assistant_message = f"Requesting player to {action_map[action]}..."

        elif action == "list_playlists":
            if not gs["root_path"] or not gs["root_path"].strip():
                execution_status = "blocked"
                step_outcome = "No music folder selected."
                assistant_message = "Select a music folder first to view saved playlists."
            else:
                resolved_root = str(Path(gs["root_path"]).resolve())
                with get_connection(db_path) as conn:
                    lib = get_library_by_root(conn, resolved_root)
                    db_pls = list_playlists(conn, int(lib["id"])) if lib else []
                disk_pls = discover_disk_playlists(resolved_root)
                merged = {p["name"]: p for p in disk_pls}
                for p in db_pls:
                    merged[p["name"]] = p
                found_playlists = list(merged.values())
                result_count = len(found_playlists)
                goal_satisfied = True
                made_progress = True
                step_outcome = f"Found {result_count} saved playlist(s)."
                assistant_message = (
                    f"You have {result_count} saved playlist(s) in this library."
                    if found_playlists
                    else "No saved playlists were found in this library yet."
                )

        elif action == "update_selection":
            mode = params.get("mode", "add_all")
            indices = [int(i) for i in params.get("indices", [])]
            sel = list(wm_state.get("selected_tracks", []))
            if mode == "clear":
                sel = []
            elif mode == "add_all":
                for t in last_results:
                    tid = str(t["track_id"])
                    if tid not in sel:
                        sel.append(tid)
            elif mode == "add_indices":
                for i in indices:
                    if 1 <= i <= len(last_results):
                        tid = str(last_results[i - 1]["track_id"])
                        if tid not in sel:
                            sel.append(tid)
            elif mode == "remove_indices":
                to_remove: set[str] = set()
                for i in indices:
                    if 1 <= i <= len(sel):
                        to_remove.add(sel[i - 1])
                    elif 1 <= i <= len(last_results):
                        to_remove.add(str(last_results[i - 1]["track_id"]))
                sel = [tid for tid in sel if tid not in to_remove]
            wm_state["selected_tracks"] = sel
            result_count = len(sel)
            goal_satisfied = True
            made_progress = True
            step_outcome = f"Updated playlist selection ({result_count} track(s))."
            assistant_message = f"Updated playlist selection ({result_count} track(s) selected)."

        elif action == "create_playlist":
            pl_name = str(params["playlist_name"])
            wm_state["playlist_name"] = pl_name
            candidate_ids = list(wm_state.get("selected_tracks", []))
            if not candidate_ids and (params.get("mood") or params.get("language")) and gs["root_path"]:
                resolved_root = str(Path(gs["root_path"]).resolve())
                with get_connection(db_path) as conn:
                    lib = get_library_by_root(conn, resolved_root)
                    if lib:
                        rec = recommend_tracks(
                            conn,
                            library_id=int(lib["id"]),
                            mood=params.get("mood"),
                            artist=params.get("artist"),
                            language=params.get("language"),
                            rejected_track_ids=wm_state.get("rejected_tracks", []),
                            limit=decision.target_count or 5,
                        )
                        found_recs = rec["matches"] or rec["low_confidence_suggestions"]
                        candidate_ids = [str(t["track_id"]) for t in found_recs]
                        matched_tracks = found_recs
                        last_results = found_recs
            if not candidate_ids and params.get("artist"):
                found, _ = _search_tracks_in_db(
                    db_path, gs["root_path"], {"artist": params["artist"]}, decision.target_count
                )
                candidate_ids = [str(t["track_id"]) for t in found]
            elif not candidate_ids and last_results:
                candidate_ids = [str(t["track_id"]) for t in last_results]

            if candidate_ids:
                cmd_lower = gs["command"].lower()
                inferred_mode = params.get("storage_mode")
                if not inferred_mode and ("physical" in cmd_lower or "playlist folder" in cmd_lower):
                    inferred_mode = "physical_folder"
                if not inferred_mode:
                    with get_connection(db_path) as conn:
                        inferred_mode = get_preferences(conn).get("preferred_storage_mode")
                storage_mode = "physical_folder" if inferred_mode == "physical_folder" else "reference"

                proposal_req = {
                    "name": pl_name,
                    "track_ids": candidate_ids,
                    "target_count": decision.target_count or len(candidate_ids),
                    "storage_mode": storage_mode,
                }
                if gs["root_path"] and gs["root_path"].strip():
                    resolved_root = str(Path(gs["root_path"]).resolve())
                    with get_connection(db_path) as conn:
                        lib = get_library_by_root(conn, resolved_root)
                        if lib:
                            try:
                                safe_name = validate_playlist_name(pl_name)
                                tracks_for_pl = get_tracks_by_ids(conn, int(lib["id"]), candidate_ids)
                                preview = build_playlist_preview(
                                    resolved_root,
                                    safe_name,
                                    tracks_for_pl,
                                    decision.target_count or len(tracks_for_pl),
                                    storage_mode=storage_mode,
                                    include_m3u8=True,
                                )
                                proposal_id = uuid.uuid4().hex
                                ordered_ids = [str(t["track_id"]) for t in preview["tracks"]]
                                proposal = create_playlist_proposal(
                                    conn,
                                    proposal_id=proposal_id,
                                    library_id=int(lib["id"]),
                                    root_path=resolved_root,
                                    playlist_name=preview["name"],
                                    track_ids=ordered_ids,
                                    destination_rel_path=preview["target_rel_path"],
                                    operation_type=preview["operation_type"],
                                    storage_mode=preview["storage_mode"],
                                    include_m3u8=preview["include_m3u8"],
                                    estimated_bytes=preview["estimated_bytes"],
                                    copy_plan=preview["copy_plan"],
                                    allow_replace=bool(preview.get("existing_playlist")),
                                    existing_file_fingerprint=preview.get("existing_file_fingerprint"),
                                    target_count=decision.target_count or len(ordered_ids),
                                )
                                pending_approval = {
                                    "proposal_id": proposal["proposal_id"],
                                    "library_id": int(lib["id"]),
                                    "playlist_name": preview["name"],
                                    "track_ids": ordered_ids,
                                    "destination": preview["target_rel_path"],
                                    "storage_mode": preview["storage_mode"],
                                    "operation_type": preview["operation_type"],
                                    "existing_conflict": bool(preview.get("existing_playlist")),
                                }
                            except Exception:
                                pending_approval = None
                execution_status = "awaiting_human_approval"
                made_progress = True
                result_count = len(candidate_ids)
                step_outcome = f"Prepared proposal '{pl_name}' with {result_count} track(s) for human approval."
                assistant_message = (
                    f"Prepared a playlist proposal for '{pl_name}' with {result_count} track(s). "
                    "Please review and approve it in the modal dialog."
                )
            else:
                execution_status = "clarification_needed"
                step_outcome = "No tracks selected for playlist creation."
                assistant_message = (
                    f"I'm ready to prepare '{pl_name}', but no tracks are selected yet. "
                    "Search for songs or select tracks first."
                )

        elif action in {"get_track_intelligence", "explain_recommendation"}:
            status_res, target = _resolve_track_from_context(
                db_path, gs["root_path"], params, last_results, current_playback
            )
            if status_res == "ambiguous" and isinstance(target, list):
                execution_status = "clarification_needed"
                titles = ", ".join(f"'{t['title']}' ({t['artist']})" for t in target[:4])
                assistant_message = f"Multiple tracks matched: {titles}. Which one did you mean?"
                step_outcome = f"Ambiguous track lookup ({len(target)} matches)."
            elif status_res != "found" or not isinstance(target, dict):
                execution_status = "no_match"
                assistant_message = "Could not find that track in your library or recent results."
                step_outcome = "Track not found."
            else:
                with get_connection(db_path) as conn:
                    detail = get_track_intelligence_detail(conn, str(target["track_id"]))
                if not detail:
                    execution_status = "no_match"
                    assistant_message = "Track intelligence record not found."
                    step_outcome = "Missing intelligence record."
                else:
                    made_progress = True
                    goal_satisfied = True
                    result_count = 1
                    moods_str = ", ".join(
                        f"{m['mood']} ({m['source']}, {int(m['confidence']*100)}%)"
                        for m in detail["moods"]
                        if not m.get("is_excluded")
                    ) or "Unknown"
                    acts_str = ", ".join(a["activity"] for a in detail["activities"]) or "None"
                    if action == "explain_recommendation":
                        ev = detail.get("evidence_summary") or "No audio/metadata evidence recorded yet."
                        assistant_message = (
                            f"'{detail['title']}' by {detail['artist']} — Language: {detail['language']} "
                            f"({detail['language_source']}); Moods: {moods_str}; Activities: {acts_str}. "
                            f"Evidence: {ev}"
                        )
                    else:
                        assistant_message = (
                            f"Intelligence for '{detail['title']}' ({detail['artist']}): "
                            f"Moods: {moods_str} | Language: {detail['language']} ({detail['language_source']}) | "
                            f"BPM: {detail.get('bpm') or 'N/A'} | Activities: {acts_str}."
                        )
                    step_outcome = f"Inspected intelligence for '{detail['title']}'."

        elif action in {"update_track_mood", "update_track_language"}:
            status_res, target = _resolve_track_from_context(
                db_path, gs["root_path"], params, last_results, current_playback
            )
            if status_res == "ambiguous" and isinstance(target, list):
                execution_status = "clarification_needed"
                titles = ", ".join(f"'{t['title']}' ({t['artist']})" for t in target[:4])
                assistant_message = f"Multiple tracks matched: {titles}. Which track should be updated?"
                step_outcome = f"Ambiguous track lookup ({len(target)} matches)."
            elif status_res != "found" or not isinstance(target, dict):
                execution_status = "no_match"
                assistant_message = "Could not identify which track to update."
                step_outcome = "Target track not found."
            else:
                prop_id = uuid.uuid4().hex
                with get_connection(db_path) as conn:
                    existing_detail = get_track_intelligence_detail(conn, str(target["track_id"])) or {}
                existing_moods = [
                    str(m["mood"])
                    for m in existing_detail.get("moods", [])
                    if not m.get("is_excluded")
                ]
                existing_language = str(existing_detail.get("language") or "Unknown")
                if action == "update_track_mood":
                    norm_moods = [normalize_mood(m) or m for m in params.get("moods", [])]
                    pending_approval = {
                        "proposal_id": prop_id,
                        "operation_type": "update_track_mood",
                        "track_id": str(target["track_id"]),
                        "title": str(target["title"]),
                        "artist": str(target.get("artist") or "Unknown Artist"),
                        "existing_moods": existing_moods,
                        "moods": norm_moods,
                        "excluded_moods": list(params.get("excluded_moods", [])),
                        "consequences": "Updates SQLite mood classification as a human override; original audio files are not modified.",
                    }
                    assistant_message = (
                        f"Prepared mood update for '{target['title']}' by {target.get('artist') or 'Unknown Artist'}: "
                        f"{', '.join(norm_moods)}. Please approve, modify, or reject this change."
                    )
                else:
                    lang_name, lang_code = normalize_language(str(params["language"]))
                    if lang_name == "Unknown":
                        lang_name = str(params["language"]).strip().title()
                    pending_approval = {
                        "proposal_id": prop_id,
                        "operation_type": "update_track_language",
                        "track_id": str(target["track_id"]),
                        "title": str(target["title"]),
                        "artist": str(target.get("artist") or "Unknown Artist"),
                        "existing_language": existing_language,
                        "language": lang_name,
                        "language_code": lang_code,
                        "consequences": "Updates SQLite language classification as a human override; original audio files are not modified.",
                    }
                    assistant_message = (
                        f"Prepared language update for '{target['title']}' by {target.get('artist') or 'Unknown Artist'} "
                        f"to {lang_name}. Please approve, modify, or reject this change."
                    )
                execution_status = "awaiting_human_approval"
                made_progress = True
                result_count = 1
                step_outcome = f"Prepared {action} proposal for '{target['title']}' (awaiting human approval)."

        elif action == "find_similar_local_tracks":
            status_res, target = _resolve_track_from_context(
                db_path, gs["root_path"], params, last_results, current_playback
            )
            if status_res != "found" or not isinstance(target, dict) or not gs["root_path"]:
                execution_status = "no_match"
                assistant_message = "Could not identify a seed track in your scanned library."
                step_outcome = "Seed track not found."
            else:
                resolved_root = str(Path(gs["root_path"]).resolve())
                with get_connection(db_path) as conn:
                    lib = get_library_by_root(conn, resolved_root)
                    detail = get_track_intelligence_detail(conn, str(target["track_id"])) if lib else None
                    if lib and detail:
                        seed_mood = next(
                            (m["mood"] for m in detail["moods"] if not m.get("is_excluded") and m["mood"] != "Unknown"),
                            None,
                        )
                        seed_act = detail["activities"][0]["activity"] if detail["activities"] else None
                        requested_count = params.get("limit") or decision.target_count or 5
                        cmd_l = gs["command"].lower()
                        rec = find_similar_tracks(
                            conn,
                            library_id=int(lib["id"]),
                            seed_track_id=str(target["track_id"]),
                            limit=requested_count,
                            rejected_track_ids=wm_state.get("rejected_tracks", []),
                            more_emotional=("more emotional" in cmd_l),
                            less_energetic=("less energetic" in cmd_l),
                            diverse=True,
                        )
                        matched_tracks = rec["matches"]
                        last_results = matched_tracks
                        result_count = len(matched_tracks)
                        matched_count = result_count
                        remaining_count = max(0, requested_count - result_count)
                        made_progress = result_count > 0
                        goal_satisfied = result_count >= requested_count
                        if goal_satisfied:
                            assistant_message = (
                                f"Found {result_count} track(s) with a similar vibe to '{detail['title']}'."
                            )
                        else:
                            execution_status = "insufficient_results"
                            assistant_message = (
                                f"Found {result_count} of {requested_count} requested similar track(s) for "
                                f"'{detail['title']}' ({remaining_count} short)."
                            )
                            clarification_actions = [
                                *([{"action": "accept_available_results", "label": "Accept available results"}] if result_count > 0 else []),
                                {"action": "relax_constraints", "label": "Relax constraints"},
                                {"action": "change_search_criteria", "label": "Change search criteria"},
                                {"action": "cancel_request", "label": "Cancel the request"},
                            ]
                            clarification_options = [a["label"] for a in clarification_actions]
                            save_agent_search_context(
                                conn,
                                run_id=gs["run_id"],
                                thread_id=gs["thread_id"],
                                context={
                                    "original_goal": decision.goal_description,
                                    "mood": seed_mood,
                                    "activity": seed_act,
                                    "artist": None,
                                    "language": None,
                                    "requested_count": requested_count,
                                    "excluded_artists": [],
                                    "rejected_track_ids": [str(target["track_id"])],
                                    "previous_results": [str(t["track_id"]) for t in matched_tracks],
                                    "root_path": gs["root_path"],
                                },
                            )
                        step_outcome = f"Found {result_count} of {requested_count} similar track(s)."
                    else:
                        execution_status = "blocked"
                        assistant_message = "Library is not scanned."
                        step_outcome = assistant_message

        elif action in {"refine_search", "relax_constraints"}:
            if not gs["root_path"]:
                execution_status = "blocked"
                assistant_message = "No music folder selected."
                step_outcome = assistant_message
            else:
                resolved_root = str(Path(gs["root_path"]).resolve())
                with get_connection(db_path) as conn:
                    lib = get_library_by_root(conn, resolved_root)
                    if lib:
                        relax_type = params.get("relax_type") if action == "relax_constraints" else None
                        rec = recommend_tracks(
                            conn,
                            library_id=int(lib["id"]),
                            mood=params.get("mood"),
                            activity=params.get("activity"),
                            artist=None if relax_type == "drop_artist" else params.get("artist"),
                            language=None if relax_type == "drop_language" else params.get("language"),
                            include_related_moods=(relax_type == "include_related_moods"),
                            include_unknown_language=(relax_type == "include_unknown_language"),
                            limit=params.get("limit") or requested_count or 5,
                        )
                        matched_tracks = rec["matches"]
                        last_results = matched_tracks
                        result_count = len(matched_tracks)
                        made_progress = result_count > 0
                        goal_satisfied = result_count > 0
                        assistant_message = f"Updated search returned {result_count} track(s)."
                        step_outcome = assistant_message

        elif action in {"remember_preference", "get_preferences", "forget_preference"}:
            made_progress = True
            goal_satisfied = True
            with get_connection(db_path) as conn:
                if action == "remember_preference" and params.get("value"):
                    add_user_preference(conn, str(params.get("pref_type") or "preferred_mood"), str(params["value"]))
                    assistant_message = f"Remembered preference: {params.get('pref_type')} = {params['value']}."
                    step_outcome = assistant_message
                elif action == "forget_preference" and params.get("value"):
                    conn.execute(
                        "DELETE FROM user_preferences WHERE pref_type = ? AND lower(value) = lower(?)",
                        (str(params.get("pref_type") or "preferred_mood"), str(params["value"])),
                    )
                    conn.commit()
                    assistant_message = f"Removed preference '{params['value']}'."
                    step_outcome = assistant_message
                else:
                    prefs_list = list_user_preferences(conn)
                    if prefs_list:
                        summary = ", ".join(f"{p['pref_type'].replace('_', ' ')}: {p['value']}" for p in prefs_list)
                        assistant_message = f"Your saved music preferences: {summary}."
                    else:
                        assistant_message = "You have no saved long-term preferences yet."
                    step_outcome = f"Retrieved {len(prefs_list)} preference(s)."

        elif action in {"get_artist_top_tracks", "search_online_music"}:
            disc = MusicDiscoveryService()
            with get_connection(db_path) as conn:
                try:
                    lib_id = None
                    local_by_key: dict[tuple[str, str], str] = {}
                    if gs["root_path"]:
                        lib = get_library_by_root(conn, str(Path(gs["root_path"]).resolve()))
                        if lib:
                            lib_id = int(lib["id"])
                            for lt in query_tracks(conn, library_id=lib_id):
                                k = (
                                    str(lt.get("title", "")).strip().lower(),
                                    str(lt.get("artist", "")).strip().lower(),
                                )
                                local_by_key[k] = str(lt["track_id"])

                    req_qty = int(params.get("limit") or decision.target_count or 5)
                    requested_count = req_qty

                    if action == "get_artist_top_tracks":
                        info = disc.get_artist_details(conn, artist_name=str(params["artist"]))
                        top_recs = info.get("popular_recordings", [])
                        if not top_recs:
                            online_candidates = []
                            matched_tracks = []
                            matched_count = 0
                            remaining_count = req_qty
                            result_count = 0
                            made_progress = True
                            goal_satisfied = False
                            execution_status = "insufficient_results"
                            genres_note = ", ".join(info.get("genres", [])[:4]) or "N/A"
                            assistant_message = (
                                f"ListenBrainz popularity rankings are unavailable for {info['name']} "
                                f"(genres: {genres_note}). I have not fabricated rankings. "
                                f"Would you like me to search ordinary MusicBrainz recordings or your local library instead?"
                            )
                            clarification_options = [
                                "Search ordinary recordings",
                                "Search local tracks",
                                "Cancel",
                            ]
                            clarification_actions = [
                                {"action": "change_search_criteria", "label": "Search ordinary recordings"},
                                {"action": "cancel_request", "label": "Cancel"},
                            ]
                            step_outcome = assistant_message
                        else:
                            sliced = top_recs[:req_qty]
                            online_candidates = []
                            for r in sliced:
                                r_title = str(r.get("title") or "Unknown")
                                r_artist = str(info["name"])
                                local_tid = local_by_key.get((r_title.strip().lower(), r_artist.strip().lower()))
                                online_candidates.append(
                                    {
                                        "mbid": str(r.get("recording_mbid") or r.get("mbid") or ""),
                                        "title": r_title,
                                        "artist": r_artist,
                                        "album": "",
                                        "duration_sec": None,
                                        "artwork_url": None,
                                        "external_url": (
                                            f"https://musicbrainz.org/recording/{r.get('recording_mbid')}"
                                            if r.get("recording_mbid")
                                            else ""
                                        ),
                                        "source": "ListenBrainz",
                                        "listen_count": r.get("total_listen_count"),
                                        "availability_status": "local_playable" if local_tid else "online_metadata",
                                        "local_track_id": local_tid,
                                        "authorized_download_url": None,
                                    }
                                )
                            matched_tracks = []
                            result_count = len(online_candidates)
                            matched_count = result_count
                            remaining_count = max(0, req_qty - matched_count)
                            made_progress = True
                            if matched_count >= req_qty:
                                goal_satisfied = True
                                execution_status = "completed"
                                titles = ", ".join(c["title"] for c in online_candidates[:5])
                                assistant_message = f"Top recordings for {info['name']} ({matched_count}): {titles}."
                            else:
                                goal_satisfied = False
                                execution_status = "insufficient_results"
                                assistant_message = (
                                    f"Found {matched_count} of {req_qty} popular recording(s) for {info['name']}."
                                )
                                clarification_options = ["Accept available results", "Cancel"]
                                clarification_actions = [
                                    {"action": "accept_available_results", "label": "Accept available results"},
                                    {"action": "cancel_request", "label": "Cancel"},
                                ]
                            step_outcome = assistant_message
                    else:
                        res_mb = disc.search_recordings(
                            conn,
                            title=params.get("query"),
                            artist=params.get("artist"),
                            library_id=lib_id,
                            limit=req_qty,
                        )
                        items_mb = res_mb.get("items", [])
                        online_candidates = [
                            {
                                **item,
                                "authorized_download_url": item.get("authorized_download_url"),
                            }
                            for item in items_mb
                        ]
                        matched_tracks = []
                        result_count = len(online_candidates)
                        matched_count = result_count
                        remaining_count = max(0, req_qty - matched_count)
                        made_progress = result_count > 0
                        if result_count == 0:
                            goal_satisfied = False
                            execution_status = "insufficient_results"
                            assistant_message = "No online metadata matches found."
                        elif remaining_count > 0 and decision.target_count is not None:
                            goal_satisfied = False
                            execution_status = "insufficient_results"
                            note_suffix = f" ({res_mb['status_note']})" if res_mb.get("status_note") else ""
                            assistant_message = (
                                f"Found {matched_count} of {req_qty} online metadata match(es) via {res_mb.get('provider', 'MusicBrainz')}{note_suffix}."
                            )
                            clarification_options = ["Accept available results", "Cancel"]
                            clarification_actions = [
                                {"action": "accept_available_results", "label": "Accept available results"},
                                {"action": "cancel_request", "label": "Cancel"},
                            ]
                        else:
                            goal_satisfied = True
                            execution_status = "completed"
                            note_suffix = f" ({res_mb['status_note']})" if res_mb.get("status_note") else ""
                            cache_note = " (from cache)" if res_mb.get("from_cache") and not res_mb.get("stale") else ""
                            assistant_message = (
                                f"Found {result_count} online metadata match(es) via {res_mb.get('provider', 'MusicBrainz')}{cache_note}{note_suffix}. "
                                f"Select a candidate below to inspect or play if available locally."
                            )
                        step_outcome = assistant_message
                except DiscoveryError as exc:
                    execution_status = "blocked"
                    goal_satisfied = False
                    assistant_message = exc.message
                    step_outcome = exc.message

        elif action == "add_to_playlist":
            pl_name = str(params["playlist_name"])
            candidate_ids = list(wm_state.get("selected_tracks", [])) or [str(t["track_id"]) for t in last_results]
            if not candidate_ids:
                execution_status = "clarification_needed"
                goal_satisfied = False
                assistant_message = "No tracks selected to add to playlist."
                step_outcome = assistant_message
            else:
                try:
                    safe_name = validate_playlist_name(pl_name)
                except ValueError as exc:
                    execution_status = "clarification_needed"
                    goal_satisfied = False
                    assistant_message = str(exc)
                    step_outcome = str(exc)
                else:
                    existing_ids: list[str] = []
                    newly_added_ids: list[str] = []
                    skipped_duplicates: list[str] = []
                    pending_approval = None

                    if gs["root_path"]:
                        with get_connection(db_path) as conn:
                            resolved_root = Path(gs["root_path"]).resolve()
                            lib = get_library_by_root(conn, str(resolved_root))
                            if lib:
                                all_lib_tracks = query_tracks(conn, library_id=int(lib["id"]))
                                tracks_by_rel = {str(t["rel_path"]): t for t in all_lib_tracks}
                                tracks_by_id = {str(t["track_id"]): t for t in all_lib_tracks}
                                try:
                                    existing_pl = read_m3u8_playlist(resolved_root, safe_name, tracks_by_rel)
                                    for entry in existing_pl.get("entries", []):
                                        tid = entry.get("track_id")
                                        if tid and tid not in existing_ids:
                                            existing_ids.append(str(tid))
                                except FileNotFoundError:
                                    existing_ids = []

                                existing_set = set(existing_ids)
                                for cid in candidate_ids:
                                    if cid in existing_set or cid in newly_added_ids:
                                        if cid not in skipped_duplicates:
                                            skipped_duplicates.append(cid)
                                    elif cid in tracks_by_id:
                                        newly_added_ids.append(cid)

                                if existing_ids and not newly_added_ids:
                                    execution_status = "completed"
                                    goal_satisfied = True
                                    made_progress = True
                                    result_count = 0
                                    assistant_message = (
                                        f"All {len(skipped_duplicates)} selected track(s) are already in "
                                        f"'{safe_name}' ({len(existing_ids)} existing track(s) preserved)."
                                    )
                                    step_outcome = assistant_message
                                else:
                                    final_ids = existing_ids + newly_added_ids
                                    final_tracks = get_tracks_by_ids(conn, int(lib["id"]), final_ids)
                                    prefs = get_preferences(conn)
                                    pref_storage = prefs.get("preferred_storage_mode")
                                    storage_mode = (
                                        params.get("storage_mode")
                                        or (pref_storage if pref_storage in {"reference", "physical_folder"} else None)
                                        or "reference"
                                    )
                                    preview = build_playlist_preview(
                                        resolved_root,
                                        safe_name,
                                        final_tracks,
                                        len(final_tracks),
                                        storage_mode=storage_mode,
                                        include_m3u8=True,
                                    )
                                    proposal_id = uuid.uuid4().hex
                                    ordered_ids = [str(t["track_id"]) for t in preview["tracks"]]
                                    proposal = create_playlist_proposal(
                                        conn,
                                        proposal_id=proposal_id,
                                        library_id=int(lib["id"]),
                                        root_path=str(resolved_root),
                                        playlist_name=preview["name"],
                                        track_ids=ordered_ids,
                                        destination_rel_path=preview["target_rel_path"],
                                        operation_type=preview["operation_type"],
                                        storage_mode=preview["storage_mode"],
                                        include_m3u8=preview["include_m3u8"],
                                        estimated_bytes=preview["estimated_bytes"],
                                        copy_plan=preview["copy_plan"],
                                        allow_replace=bool(preview.get("existing_playlist")),
                                        existing_file_fingerprint=preview.get("existing_file_fingerprint"),
                                        target_count=len(ordered_ids),
                                    )
                                    pending_approval = {
                                        "proposal_id": proposal["proposal_id"],
                                        "library_id": int(lib["id"]),
                                        "playlist_name": preview["name"],
                                        "track_ids": ordered_ids,
                                        "destination": preview["target_rel_path"],
                                        "storage_mode": preview["storage_mode"],
                                        "operation_type": preview["operation_type"],
                                        "existing_conflict": bool(preview.get("existing_playlist")),
                                        "existing_count": len(existing_ids),
                                        "newly_added_count": len(newly_added_ids),
                                        "skipped_duplicates": skipped_duplicates,
                                        "final_count": len(ordered_ids),
                                    }
                                    proposal_req = {
                                        "name": preview["name"],
                                        "track_ids": ordered_ids,
                                        "target_count": len(ordered_ids),
                                        "storage_mode": preview["storage_mode"],
                                    }
                                    execution_status = "awaiting_human_approval"
                                    goal_satisfied = False
                                    made_progress = True
                                    result_count = len(newly_added_ids)
                                    assistant_message = (
                                        f"Prepared append to '{preview['name']}': "
                                        f"{len(existing_ids)} existing + {len(newly_added_ids)} new = {len(ordered_ids)} total "
                                        f"(skipped {len(skipped_duplicates)} duplicate(s); mode: {preview['storage_mode']}). "
                                        f"Please approve to save."
                                    )
                                    step_outcome = assistant_message
                    if pending_approval is None and execution_status != "completed":
                        proposal_req = {
                            "name": safe_name,
                            "track_ids": candidate_ids,
                            "target_count": len(candidate_ids),
                            "storage_mode": params.get("storage_mode") or "reference",
                        }
                        execution_status = "awaiting_human_approval"
                        goal_satisfied = False
                        made_progress = True
                        result_count = len(candidate_ids)
                        assistant_message = f"Prepared addition of {result_count} track(s) to '{safe_name}' for approval."
                        step_outcome = assistant_message

        elif not meta["is_implemented"]:
            execution_status = "planned_not_implemented"
            step_outcome = f"'{action}' is planned for a future stage and is not available yet."
            assistant_message = (
                f"'{action}' is planned for an upcoming stage and is not available yet. "
                f"{decision.explanation}"
            )
        else:
            execution_status = (
                "clarification_needed" if action == "request_clarification" else "unsupported"
            )
            step_outcome = decision.explanation

        new_step = {
            "iteration": iter_num,
            "tool": action,
            "parameters": params,
            "outcome": step_outcome,
            "result_count": result_count,
            "status": execution_status,
            "goal_progress": "Satisfied" if goal_satisfied else execution_status,
        }
        next_no_progress = 0 if made_progress else gs["consecutive_no_progress"] + 1

        return {
            "wm_state": wm_state,
            "wm_last_results": last_results,
            "wm_search_history": search_history,
            "wm_recently_played": recently_played,
            "wm_current_playback": current_playback,
            "wm_pending_goal": pending_goal,
            "tracks": matched_tracks,
            "online_candidates": online_candidates,
            "playlists": found_playlists,
            "playback_command": playback_cmd,
            "playlist_proposal_request": proposal_req,
            "selected_track_ids": list(wm_state.get("selected_tracks", [])),
            "candidate_tracks": candidate_tracks,
            "requested_count": requested_count,
            "matched_count": matched_count,
            "remaining_count": remaining_count,
            "goal_satisfied": goal_satisfied,
            "execution_status": execution_status,
            "assistant_message": assistant_message,
            "clarification_options": clarification_options,
            "clarification_actions": clarification_actions,
            "needs_followup_turn": needs_followup_turn,
            "consecutive_no_progress": next_no_progress,
            "executed_queries": executed_queries,
            "pending_approval": pending_approval,
            "steps": [*gs["steps"], new_step],
        }

    def approval_gate_node(gs: AgentGraphState) -> dict[str, Any]:
        payload = gs.get("pending_approval")
        if not payload:
            return {"approval_decision": None}
        resume_val = interrupt(payload)
        return {"approval_decision": resume_val if isinstance(resume_val, dict) else {"decision": str(resume_val)}}

    def apply_proposal_node(gs: AgentGraphState) -> dict[str, Any]:
        decision_obj = gs.get("approval_decision") or {}
        pending = gs.get("pending_approval") or {}
        user_choice = str(decision_obj.get("decision") or "cancel").lower()
        proposal_id = str(pending.get("proposal_id") or "")

        if user_choice in {"approve", "modify"} and proposal_id:
            op_type = str(pending.get("operation_type") or "")
            if op_type in {"update_track_mood", "update_track_language"}:
                with get_connection(db_path) as conn:
                    if get_receipt_by_proposal(conn, proposal_id):
                        return {
                            "execution_status": "completed",
                            "goal_satisfied": True,
                            "pending_approval": None,
                            "assistant_message": "Classification update was already applied.",
                        }
                    tid = str(pending["track_id"])
                    if op_type == "update_track_mood":
                        if user_choice == "modify":
                            raw_mods = [
                                str(m).strip()
                                for m in (decision_obj.get("modified_moods") or [])
                                if str(m).strip()
                            ]
                            if not raw_mods:
                                return {
                                    "execution_status": "failed",
                                    "goal_satisfied": False,
                                    "pending_approval": pending,
                                    "assistant_message": "Modified mood list cannot be empty.",
                                }
                            final_moods = [normalize_mood(m) or m for m in raw_mods]
                        else:
                            final_moods = list(pending.get("moods", []))
                        set_human_track_moods(
                            conn,
                            tid,
                            final_moods,
                            list(pending.get("excluded_moods", [])),
                        )
                        msg = f"Updated moods for '{pending.get('title')}' to {', '.join(final_moods)}."
                    else:
                        if user_choice == "modify":
                            raw_lang = str(decision_obj.get("modified_language") or "").strip()
                            if not raw_lang:
                                return {
                                    "execution_status": "failed",
                                    "goal_satisfied": False,
                                    "pending_approval": pending,
                                    "assistant_message": "Modified language cannot be empty.",
                                }
                        else:
                            raw_lang = str(pending["language"])
                        lang_name, lang_code = normalize_language(raw_lang)
                        if lang_name == "Unknown":
                            lang_name = raw_lang.strip().title()
                        upsert_track_language(
                            conn,
                            track_id=tid,
                            language=lang_name,
                            language_code=lang_code,
                            confidence=1.0,
                            classification_source="human",
                            user_override=True,
                        )
                        msg = f"Updated language for '{pending.get('title')}' to {lang_name}."
                    record_execution_receipt(
                        conn,
                        proposal_id=proposal_id,
                        thread_id=gs["thread_id"],
                        run_id=gs["run_id"],
                        operation_type=op_type,
                        destination=tid,
                        status="completed",
                    )
                    return {
                        "execution_status": "completed",
                        "goal_satisfied": True,
                        "pending_approval": None,
                        "assistant_message": msg,
                    }

            with get_connection(db_path) as conn:
                existing_receipt = get_receipt_by_proposal(conn, proposal_id)
                if existing_receipt:
                    return {
                        "execution_status": "completed",
                        "goal_satisfied": True,
                        "pending_approval": None,
                        "assistant_message": f"Playlist '{pending.get('playlist_name')}' was already created (duplicate execution prevented).",
                    }
                try:
                    proposal = get_playlist_proposal(conn, proposal_id)
                    if not proposal or proposal["status"] != "pending" or proposal.get("consumed_at"):
                        raise ValueError("Proposal is not pending or was already consumed.")
                    expires_at = proposal.get("expires_at")
                    if expires_at and datetime.fromisoformat(str(expires_at)) <= datetime.now(timezone.utc):
                        update_playlist_proposal_status(conn, proposal_id, "expired")
                        raise ValueError("Proposal has expired. Please generate a fresh preview.")
                    lib = get_library_by_id(conn, int(proposal["library_id"]))
                    if not lib:
                        raise ValueError("Library no longer exists.")
                    resolved_root = Path(lib["root_path"]).resolve()
                    safe_name = validate_playlist_name(str(proposal["playlist_name"]))
                    track_ids = json.loads(str(proposal["track_ids_json"]))
                    if pending.get("track_ids") and list(pending["track_ids"]) != list(track_ids):
                        raise ValueError("Proposal track selection mismatch.")
                    storage_mode = str(proposal.get("storage_mode") or "reference")
                    if pending.get("storage_mode") and pending["storage_mode"] != storage_mode:
                        raise ValueError("Proposal storage mode mismatch.")
                    if pending.get("destination") and pending["destination"] != proposal.get("destination_rel_path"):
                        raise ValueError("Proposal destination mismatch.")
                    tracks_for_pl = get_tracks_by_ids(conn, int(lib["id"]), track_ids)
                    if len(tracks_for_pl) != len(track_ids):
                        raise ValueError("One or more proposed tracks are no longer in the library.")
                    for tr in tracks_for_pl:
                        src_file = (resolved_root / str(tr["rel_path"])).resolve()
                        if not src_file.is_file():
                            raise ValueError(f"Source audio file is missing on disk: {tr['rel_path']}")
                    _, _, _, dest_path = resolve_safe_playlist_destination(
                        resolved_root, safe_name, storage_mode=storage_mode
                    )
                    allow_rep = (
                        proposal["operation_type"] == "replace_playlist"
                        and bool(decision_obj.get("allow_replace", False))
                    )
                    if proposal["operation_type"] == "replace_playlist":
                        if not allow_rep:
                            raise ValueError("Explicit replacement confirmation is required.")
                        if compute_file_fingerprint(dest_path) != proposal.get("existing_file_fingerprint"):
                            update_playlist_proposal_status(conn, proposal_id, "invalidated")
                            raise ValueError("Existing playlist changed on disk since preview.")
                    if storage_mode == "physical_folder":
                        written_path, _ = write_physical_playlist_folder(
                            resolved_root, safe_name, tracks_for_pl, include_m3u8=True, allow_replace=allow_rep
                        )
                        rel_path = f"Playlists/{written_path.name}/"
                    else:
                        written_path = write_m3u8_playlist(
                            resolved_root, safe_name, tracks_for_pl, allow_replace=allow_rep
                        )
                        rel_path = f"Playlists/{written_path.name}"
                    update_playlist_proposal_status(conn, proposal_id, "approved_consumed", mark_consumed=True)
                    upsert_playlist(conn, int(lib["id"]), safe_name, rel_path)
                    record_execution_receipt(
                        conn,
                        proposal_id=proposal_id,
                        thread_id=gs["thread_id"],
                        run_id=gs["run_id"],
                        operation_type=str(pending.get("operation_type") or proposal["operation_type"]),
                        destination=str(written_path),
                        status="completed",
                    )
                    return {
                        "execution_status": "completed",
                        "goal_satisfied": True,
                        "pending_approval": None,
                        "assistant_message": f"Created playlist '{safe_name}' with {len(tracks_for_pl)} track(s).",
                    }
                except Exception as exc:
                    return {
                        "execution_status": "failed",
                        "goal_satisfied": False,
                        "pending_approval": None,
                        "assistant_message": f"Playlist creation failed: {exc}",
                    }
        elif user_choice in {"reject", "cancel"}:
            return {
                "execution_status": "rejected" if user_choice == "reject" else "cancelled",
                "goal_satisfied": False,
                "pending_approval": None,
                "assistant_message": "Playlist creation cancelled by user. No files were written.",
            }
        elif user_choice == "alternatives":
            wm_state = dict(gs["wm_state"])
            rejected = list(wm_state.get("rejected_tracks", []))
            for tid in decision_obj.get("rejected_track_ids", []):
                if tid not in rejected:
                    rejected.append(tid)
            wm_state["rejected_tracks"] = rejected
            return {
                "wm_state": wm_state,
                "execution_status": "clarification_needed",
                "goal_satisfied": False,
                "pending_approval": None,
                "assistant_message": "Noted rejected track(s). Ask for alternatives or search again.",
            }
        return {
            "execution_status": "clarification_needed",
            "goal_satisfied": False,
            "pending_approval": None,
            "assistant_message": "Approval modified; please generate a fresh preview.",
        }

    def evaluate_node(gs: AgentGraphState) -> dict[str, Any]:
        can_continue = (
            gs["needs_followup_turn"]
            and not gs["cancelled"]
            and gs["model_decisions_count"] < MAX_MODEL_DECISIONS
            and gs["consecutive_no_progress"] < MAX_CONSECUTIVE_NO_PROGRESS
        )
        return {"should_continue": can_continue}

    def route_after_decide(gs: AgentGraphState) -> str:
        if gs["cancelled"] or gs["last_decision"] is None:
            return END
        return "execute"

    def route_after_execute(gs: AgentGraphState) -> str:
        if gs.get("pending_approval") and gs.get("execution_status") == "awaiting_human_approval":
            return "approval_gate"
        return "evaluate"

    def route_after_approval(gs: AgentGraphState) -> str:
        if gs.get("approval_decision") is not None:
            return "apply_proposal"
        return END

    def route_after_evaluate(gs: AgentGraphState) -> str:
        return "decide" if gs["should_continue"] else END

    builder = StateGraph(AgentGraphState)
    builder.add_node("decide", decide_node)
    builder.add_node("execute", execute_node)
    builder.add_node("approval_gate", approval_gate_node)
    builder.add_node("apply_proposal", apply_proposal_node)
    builder.add_node("evaluate", evaluate_node)

    builder.set_entry_point("decide")
    builder.add_conditional_edges("decide", route_after_decide, {"execute": "execute", END: END})
    builder.add_conditional_edges(
        "execute",
        route_after_execute,
        {"approval_gate": "approval_gate", "evaluate": "evaluate"},
    )
    builder.add_conditional_edges(
        "approval_gate",
        route_after_approval,
        {"apply_proposal": "apply_proposal", END: END},
    )
    builder.add_edge("apply_proposal", END)
    builder.add_conditional_edges("evaluate", route_after_evaluate, {"decide": "decide", END: END})

    ckpt_path = db_path.with_name(f"{db_path.stem}_checkpoints.sqlite")
    ckpt_conn = sqlite3.connect(str(ckpt_path), check_same_thread=False)
    return builder.compile(checkpointer=SqliteSaver(ckpt_conn)), ckpt_conn


def run_agent_command(
    *,
    db_path: Path,
    provider: LLMProvider,
    command: str,
    thread_id: str = "default",
    input_type: InputType = "text",
    root_path: str | None = None,
    cancelled: bool = False,
) -> dict[str, Any]:
    """Run the LangGraph-controlled agent loop and persist working memory."""
    normalized = normalize_text_command(
        conversation_id=thread_id,
        thread_id=thread_id,
        text=command,
        input_type=input_type,
    )
    (
        state,
        last_results,
        search_history,
        recently_played,
        current_playback,
        pending_goal,
    ) = _load_thread_memory(db_path, thread_id)

    run_id = uuid.uuid4().hex[:12]
    state.run_id = run_id
    state.input_type = normalized.input_type
    state.command_history.append({"input_type": normalized.input_type, "text": normalized.raw_text})
    state.command_history = state.command_history[-20:]

    graph, ckpt_conn = _build_agent_graph(db_path, provider)
    initial_gs: AgentGraphState = {
        "thread_id": state.thread_id,
        "run_id": run_id,
        "root_path": root_path,
        "command": normalized.raw_text,
        "input_type": normalized.input_type,
        "model_decisions_count": 0,
        "consecutive_no_progress": 0,
        "cancelled": cancelled,
        "needs_followup_turn": False,
        "should_continue": False,
        "candidate_tracks": [],
        "last_decision": None,
        "steps": [],
        "assistant_message": "",
        "tracks": [],
        "online_candidates": [],
        "playlists": [],
        "playback_command": None,
        "playlist_proposal_request": None,
        "selected_track_ids": list(state.selected_tracks),
        "requested_count": None,
        "matched_count": None,
        "remaining_count": None,
        "goal_satisfied": False,
        "execution_status": "completed",
        "clarification_options": [],
        "clarification_actions": [],
        "executed_queries": [],
        "pending_approval": None,
        "approval_decision": None,
        "wm_state": state.model_dump(),
        "wm_last_results": last_results,
        "wm_search_history": search_history,
        "wm_recently_played": recently_played,
        "wm_current_playback": current_playback,
        "wm_pending_goal": pending_goal,
    }

    try:
        final_gs = graph.invoke(
            initial_gs,
            config={"configurable": {"thread_id": state.thread_id}},
        )
    finally:
        ckpt_conn.close()

    updated_state = AgentConversationState.model_validate(final_gs["wm_state"])

    _save_thread_memory(
        db_path,
        updated_state,
        last_results=final_gs["wm_last_results"],
        search_history=final_gs["wm_search_history"],
        recently_played=final_gs["wm_recently_played"],
        current_playback=final_gs["wm_current_playback"],
        pending_goal=final_gs["wm_pending_goal"],
    )

    with get_connection(db_path) as conn:
        upsert_conversation(
            conn,
            thread_id=updated_state.thread_id,
            title=normalized.raw_text[:48],
            set_active=True,
        )
        upsert_agent_run(
            conn,
            {
                "run_id": run_id,
                "thread_id": updated_state.thread_id,
                "original_goal": normalized.raw_text,
                "current_goal": updated_state.current_goal or normalized.raw_text,
                "execution_status": final_gs["execution_status"],
                "iteration_count": final_gs["model_decisions_count"],
                "pending_approval": final_gs.get("pending_approval"),
                "result_summary": final_gs["assistant_message"],
            },
        )

    last_dec = final_gs["last_decision"] or {
        "user_intent": normalized.raw_text,
        "selected_action": "unsupported_request",
        "parameters": {},
        "goal_description": normalized.raw_text,
        "target_count": None,
        "explanation": final_gs["assistant_message"],
    }
    meta = compute_action_metadata(StructuredDecision.model_validate(last_dec))

    return {
        "thread_id": updated_state.thread_id,
        "run_id": run_id,
        "provider": provider.provider_name,
        "model": provider.model,
        "assistant_message": final_gs["assistant_message"],
        "tracks": final_gs["tracks"],
        "online_candidates": final_gs.get("online_candidates", []),
        "playlists": final_gs["playlists"],
        "playback_command": final_gs["playback_command"],
        "selected_track_ids": final_gs["selected_track_ids"],
        "playlist_proposal_request": final_gs["playlist_proposal_request"],
        "pending_approval": final_gs.get("pending_approval"),
        "clarification_options": final_gs["clarification_options"],
        "clarification_actions": final_gs.get("clarification_actions", []),
        "activity": {
            **meta,
            "execution_status": final_gs["execution_status"],
            "iterations": final_gs["model_decisions_count"],
            "steps": final_gs["steps"],
            "observations": [s["outcome"] for s in final_gs["steps"]],
            "requested_count": final_gs["requested_count"],
            "matched_count": final_gs["matched_count"],
            "remaining_count": final_gs["remaining_count"],
            "goal_satisfied": final_gs["goal_satisfied"],
        },
    }


def resume_agent_run(
    *,
    db_path: Path,
    provider: LLMProvider | None,
    thread_id: str,
    run_id: str,
    decision: str,
    allow_replace: bool = False,
    rejected_track_ids: list[str] | None = None,
    modified_moods: list[str] | None = None,
    modified_language: str | None = None,
) -> dict[str, Any]:
    """Resume an interrupted LangGraph HITL run using Command(resume=...)."""
    with get_connection(db_path) as conn:
        run_row = get_agent_run(conn, run_id)
        if not run_row:
            raise ValueError(f"Agent run '{run_id}' was not found.")
        if str(run_row["thread_id"]) != thread_id:
            raise ValueError("Thread ID does not match the pending agent run.")
        if str(run_row["execution_status"]) != "awaiting_human_approval":
            raise ValueError(
                f"Agent run '{run_id}' is not awaiting approval (status: {run_row['execution_status']})."
            )
        pending_raw = run_row.get("pending_approval_json")
        if not pending_raw:
            raise ValueError("No pending approval payload is stored for this run.")
        pending_obj = json.loads(str(pending_raw))
        prop_id = str(pending_obj.get("proposal_id") or "")
        if prop_id and get_receipt_by_proposal(conn, prop_id):
            raise ValueError("This proposal has already been executed (duplicate approval blocked).")

    class _DummyProvider(LLMProvider):
        provider_name = "groq"
        model = "resume"
        def _build_request_body(self, *args: Any, **kwargs: Any) -> dict[str, Any]: return {}
        def test_connection(self) -> dict[str, Any]: return {"ok": True}
        def complete_json(self, *, system_prompt: str, user_prompt: str) -> str: return "{}"
        def decide_action(self, command: str, context: dict[str, Any] | None = None) -> StructuredDecision:
            raise RuntimeError("No LLM call expected during HITL resume.")

    graph, ckpt_conn = _build_agent_graph(db_path, provider or _DummyProvider(api_key="", model="resume"))
    try:
        final_gs = graph.invoke(
            Command(
                resume={
                    "decision": decision,
                    "allow_replace": allow_replace,
                    "rejected_track_ids": rejected_track_ids or [],
                    "modified_moods": modified_moods or [],
                    "modified_language": modified_language,
                }
            ),
            config={"configurable": {"thread_id": thread_id}},
        )
    finally:
        ckpt_conn.close()

    updated_state = AgentConversationState.model_validate(final_gs["wm_state"])
    _save_thread_memory(
        db_path,
        updated_state,
        last_results=final_gs["wm_last_results"],
        search_history=final_gs["wm_search_history"],
        recently_played=final_gs["wm_recently_played"],
        current_playback=final_gs["wm_current_playback"],
        pending_goal=final_gs["wm_pending_goal"],
    )
    with get_connection(db_path) as conn:
        upsert_agent_run(
            conn,
            {
                "run_id": run_id,
                "thread_id": thread_id,
                "original_goal": updated_state.current_goal or "",
                "current_goal": updated_state.current_goal or "",
                "execution_status": final_gs["execution_status"],
                "iteration_count": final_gs["model_decisions_count"],
                "pending_approval": None,
                "result_summary": final_gs["assistant_message"],
            },
        )

    return {
        "thread_id": thread_id,
        "run_id": run_id,
        "execution_status": final_gs["execution_status"],
        "goal_satisfied": final_gs["goal_satisfied"],
        "assistant_message": final_gs["assistant_message"],
        "pending_approval": final_gs.get("pending_approval"),
    }


def acknowledge_playback(
    db_path: Path,
    *,
    thread_id: str,
    request_id: str,
    status: str,
    track: dict[str, Any] | None = None,
    error: str | None = None,
    playback_session_id: str | None = None,
    is_resume: bool = False,
) -> dict[str, Any]:
    """Confirm or fail a pending playback request and update working memory."""
    (
        state,
        last_results,
        search_history,
        recently_played,
        current_playback,
        pending_goal,
    ) = _load_thread_memory(db_path, thread_id)

    expected_req = current_playback.get("playback_request_id")
    if not expected_req or expected_req != request_id:
        raise ValueError("Stale or unknown playback confirmation request ID.")

    active_track = track or {
        "track_id": current_playback.get("track_id"),
        "title": current_playback.get("title"),
        "artist": current_playback.get("artist"),
    }
    session_id = playback_session_id or current_playback.get("playback_session_id") or request_id

    if status == "playing":
        was_paused = current_playback.get("state") == "paused" or is_resume
        last_event = recently_played[-1] if recently_played else None
        same_session = bool(
            last_event
            and last_event.get("track_id") == active_track.get("track_id")
            and (
                last_event.get("playback_session_id") == session_id
                or last_event.get("request_id") == request_id
                or was_paused
            )
        )
        current_playback = {
            **current_playback,
            **active_track,
            "state": "playing",
            "playback_request_id": request_id,
            "playback_session_id": session_id,
        }
        if active_track.get("track_id") and not same_session:
            recently_played.append(
                {
                    "track_id": active_track["track_id"],
                    "title": active_track.get("title", "Unknown"),
                    "artist": active_track.get("artist", "Unknown Artist"),
                    "played_at": _utc_now(),
                    "playback_session_id": session_id,
                    "request_id": request_id,
                }
            )
        goal_satisfied = True
        execution_status = "completed"
        message = (
            f"Playing '{active_track.get('title')}' by {active_track.get('artist')}."
            if active_track.get("title")
            else "Playback confirmed."
        )
    elif status == "paused":
        current_playback = {**current_playback, "state": "paused", "playback_request_id": request_id}
        goal_satisfied = True
        execution_status = "completed"
        message = "Playback paused."
    else:
        current_playback = {
            **current_playback,
            "state": "error",
            "playback_request_id": request_id,
            "error": error or "Audio playback failed.",
        }
        goal_satisfied = False
        execution_status = "playback_failed"
        message = f"Playback failed: {error or 'Unable to play audio.'}"

    _save_thread_memory(
        db_path,
        state,
        last_results=last_results,
        search_history=search_history,
        recently_played=recently_played,
        current_playback=current_playback,
        pending_goal=pending_goal,
    )

    return {
        "thread_id": thread_id,
        "request_id": request_id,
        "status": status,
        "goal_satisfied": goal_satisfied,
        "execution_status": execution_status,
        "message": message,
        "current_playback": current_playback,
    }



def continue_agent_search(
    *,
    db_path: Path,
    thread_id: str,
    run_id: str,
    action: str,
    updated_criteria: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Execute a typed structured continuation action against a persisted search context."""
    with get_connection(db_path) as conn:
        ctx_row = get_agent_search_context(conn, run_id)
        if not ctx_row:
            raise ValueError(f"Search context for run '{run_id}' was not found.")
        if str(ctx_row["thread_id"]) != thread_id:
            raise ValueError("Thread ID does not match this search context.")
        if str(ctx_row["status"]) != "active":
            raise ValueError(f"Continuation for run '{run_id}' is stale or already {ctx_row['status']}.")

        def _build_full_response(
            *,
            resp_run_id: str,
            status_str: str,
            satisfied: bool,
            tracks_out: list[dict[str, Any]],
            msg: str,
            req_cnt: int | None,
            mat_cnt: int | None,
            rem_cnt: int | None,
            actions_out: list[dict[str, str]],
            step_tool: str,
            params_out: dict[str, Any],
        ) -> dict[str, Any]:
            return {
                "thread_id": thread_id,
                "run_id": resp_run_id,
                "action": action,
                "provider": "groq",
                "model": "continuation",
                "assistant_message": msg,
                "tracks": tracks_out,
                "playlists": [],
                "playback_command": None,
                "selected_track_ids": [str(t["track_id"]) for t in tracks_out],
                "playlist_proposal_request": None,
                "clarification_options": [a["label"] for a in actions_out],
                "clarification_actions": actions_out,
                "preserved_criteria": params_out,
                "execution_status": status_str,
                "goal_satisfied": satisfied,
                "activity": {
                    "user_intent": str(ctx.get("original_goal") or action),
                    "selected_action": step_tool,
                    "parameters": params_out,
                    "goal_description": str(ctx.get("original_goal") or action),
                    "target_count": req_cnt,
                    "explanation": msg,
                    "requires_human_approval": False,
                    "action_status": "ready_for_preview",
                    "is_implemented": True,
                    "execution_status": status_str,
                    "iterations": int(ctx.get("step_count", 1)),
                    "steps": [
                        {
                            "iteration": int(ctx.get("step_count", 1)),
                            "tool": step_tool,
                            "parameters": params_out,
                            "outcome": msg,
                            "result_count": len(tracks_out),
                            "status": status_str,
                            "goal_progress": "Satisfied" if satisfied else status_str,
                        }
                    ],
                    "observations": [msg],
                    "requested_count": req_cnt,
                    "matched_count": mat_cnt,
                    "remaining_count": rem_cnt,
                    "goal_satisfied": satisfied,
                },
            }

        ctx = dict(ctx_row["context"])
        step_count = int(ctx.get("step_count", 1))
        if action == "cancel_request":
            update_agent_search_context_status(conn, run_id, "cancelled")
            return _build_full_response(
                resp_run_id=run_id,
                status_str="cancelled",
                satisfied=False,
                tracks_out=[],
                msg="Search request cancelled.",
                req_cnt=ctx.get("requested_count"),
                mat_cnt=0,
                rem_cnt=ctx.get("requested_count"),
                actions_out=[],
                step_tool="cancel_request",
                params_out={},
            )

        root_path = ctx.get("root_path")
        if not root_path:
            raise ValueError("No library root associated with search context.")
        lib = get_library_by_root(conn, str(Path(root_path).resolve()))
        if not lib:
            raise ValueError("Library root is not scanned.")

        if action == "accept_available_results":
            prev_ids = list(ctx.get("previous_results", []))
            accepted_tracks = get_tracks_by_ids(conn, int(lib["id"]), prev_ids) if prev_ids else []
            update_agent_search_context_status(conn, run_id, "consumed")
            return _build_full_response(
                resp_run_id=run_id,
                status_str="completed",
                satisfied=True,
                tracks_out=accepted_tracks,
                msg=f"Accepted {len(accepted_tracks)} available track(s).",
                req_cnt=len(accepted_tracks),
                mat_cnt=len(accepted_tracks),
                rem_cnt=0,
                actions_out=[],
                step_tool="accept_available_results",
                params_out={"accepted_count": len(accepted_tracks)},
            )

        if step_count >= MAX_MODEL_DECISIONS:
            update_agent_search_context_status(conn, run_id, "consumed")
            raise ValueError("Maximum continuation steps reached for this search.")

        mood = ctx.get("mood")
        activity = ctx.get("activity")
        artist = ctx.get("artist")
        language = ctx.get("language")
        limit = int(ctx.get("requested_count") or 5)
        include_related = bool(ctx.get("include_related_moods", False))
        include_unknown_lang = bool(ctx.get("include_unknown_language", False))

        if action == "relax_constraints":
            update_agent_search_context_status(conn, run_id, "consumed")
            next_run_id = uuid.uuid4().hex[:12]
            save_agent_search_context(
                conn,
                run_id=next_run_id,
                thread_id=thread_id,
                context={**ctx, "parent_run_id": run_id, "step_count": step_count + 1},
            )
            relax_choices = [
                {"action": "include_related_moods", "label": "Include related moods"},
                {"action": "include_unknown_language", "label": "Include unknown-language tracks"},
                {"action": "drop_language", "label": "Remove language constraint"},
                {"action": "reduce_count", "label": "Reduce requested count"},
                {"action": "cancel_request", "label": "Cancel"},
            ]
            return _build_full_response(
                resp_run_id=next_run_id,
                status_str="clarification_needed",
                satisfied=False,
                tracks_out=[],
                msg="Choose which constraint to relax while keeping your other search criteria:",
                req_cnt=limit,
                mat_cnt=len(ctx.get("previous_results", [])),
                rem_cnt=max(0, limit - len(ctx.get("previous_results", []))),
                actions_out=relax_choices,
                step_tool="relax_constraints",
                params_out={"mood": mood, "activity": activity, "artist": artist, "language": language, "limit": limit},
            )

        if action == "include_related_moods":
            include_related = True
        elif action == "include_unknown_language":
            include_unknown_lang = True
        elif action == "drop_language":
            language = None
        elif action == "reduce_count":
            prev_len = len(ctx.get("previous_results", []))
            limit = max(1, prev_len if prev_len > 0 else limit - 1)
        elif action == "change_search_criteria" and updated_criteria:
            if "mood" in updated_criteria:
                mood = updated_criteria["mood"]
            if "activity" in updated_criteria:
                activity = updated_criteria["activity"]
            if "artist" in updated_criteria:
                artist = updated_criteria["artist"]
            if "language" in updated_criteria:
                language = updated_criteria["language"]
            if "limit" in updated_criteria and updated_criteria["limit"]:
                limit = int(updated_criteria["limit"])

        executed_queries = list(ctx.get("executed_queries", []))
        cont_sig = json.dumps(
            {
                "mood": mood,
                "activity": activity,
                "artist": artist,
                "language": language,
                "limit": limit,
                "include_related": include_related,
                "include_unknown_lang": include_unknown_lang,
            },
            sort_keys=True,
        )
        if cont_sig in executed_queries:
            update_agent_search_context_status(conn, run_id, "consumed")
            next_run_id = uuid.uuid4().hex[:12]
            save_agent_search_context(
                conn,
                run_id=next_run_id,
                thread_id=thread_id,
                context={**ctx, "parent_run_id": run_id, "step_count": step_count + 1, "executed_queries": executed_queries},
            )
            return _build_full_response(
                resp_run_id=next_run_id,
                status_str="insufficient_results",
                satisfied=False,
                tracks_out=[],
                msg="Skipped duplicate search with identical criteria. Choose another option or change criteria.",
                req_cnt=limit,
                mat_cnt=0,
                rem_cnt=limit,
                actions_out=[
                    {"action": "change_search_criteria", "label": "Change search criteria"},
                    {"action": "cancel_request", "label": "Cancel"},
                ],
                step_tool=action,
                params_out={"mood": mood, "activity": activity, "artist": artist, "language": language, "limit": limit},
            )

        executed_queries.append(cont_sig)
        if artist and not mood and not activity and not language:
            found = query_tracks(conn, int(lib["id"]), artist=artist)[:limit]
        else:
            rec = recommend_tracks(
                conn,
                library_id=int(lib["id"]),
                mood=mood,
                activity=activity,
                artist=artist,
                language=language,
                excluded_artists=ctx.get("excluded_artists"),
                rejected_track_ids=ctx.get("rejected_track_ids"),
                include_related_moods=include_related,
                include_unknown_language=include_unknown_lang,
                limit=limit,
            )
            found = rec["matches"]

        matched_count = len(found)
        remaining_count = max(0, limit - matched_count)
        goal_satisfied = matched_count >= limit
        update_agent_search_context_status(conn, run_id, "consumed")

        if goal_satisfied:
            return _build_full_response(
                resp_run_id=run_id,
                status_str="completed",
                satisfied=True,
                tracks_out=found,
                msg=f"Found {matched_count} of {limit} requested track(s).",
                req_cnt=limit,
                mat_cnt=matched_count,
                rem_cnt=0,
                actions_out=[],
                step_tool=action,
                params_out={"mood": mood, "activity": activity, "artist": artist, "language": language, "limit": limit},
            )

        next_run_id = uuid.uuid4().hex[:12]
        save_agent_search_context(
            conn,
            run_id=next_run_id,
            thread_id=thread_id,
            context={
                **ctx,
                "parent_run_id": run_id,
                "step_count": step_count + 1,
                "mood": mood,
                "activity": activity,
                "artist": artist,
                "language": language,
                "requested_count": limit,
                "include_related_moods": include_related,
                "include_unknown_language": include_unknown_lang,
                "executed_queries": executed_queries,
                "previous_results": [str(t["track_id"]) for t in found],
            },
        )
        next_actions: list[dict[str, str]] = []
        if matched_count > 0:
            next_actions.append({"action": "accept_available_results", "label": "Accept available results"})
        next_actions.extend(
            [
                {"action": "relax_constraints", "label": "Relax constraints"},
                {"action": "change_search_criteria", "label": "Change search criteria"},
                {"action": "cancel_request", "label": "Cancel"},
            ]
        )
        msg = (
            f"Found {matched_count} of {limit} requested track(s) ({remaining_count} short) after {action.replace('_', ' ')}."
            if matched_count > 0
            else f"Found 0 of {limit} requested track(s) after {action.replace('_', ' ')}."
        )
        return _build_full_response(
            resp_run_id=next_run_id,
            status_str="insufficient_results",
            satisfied=False,
            tracks_out=found,
            msg=msg,
            req_cnt=limit,
            mat_cnt=matched_count,
            rem_cnt=remaining_count,
            actions_out=next_actions,
            step_tool=action,
            params_out={"mood": mood, "activity": activity, "artist": artist, "language": language, "limit": limit},
        )
