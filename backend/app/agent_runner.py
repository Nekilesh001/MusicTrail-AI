"""Stage 3A agent tool execution engine with SQLite-persisted working memory."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

from .database import (
    get_connection,
    get_library_by_root,
    get_track_with_library,
    list_artists,
    list_playlists,
    load_agent_thread_state,
    query_tracks,
    save_agent_thread_state,
)
from .input_contracts import AgentConversationState, InputType, normalize_text_command
from .llm.base import LLMProvider
from .llm.schemas import StructuredDecision, compute_action_metadata
from .playlists import discover_disk_playlists


def _load_or_init_thread(
    db_path: Path,
    thread_id: str,
) -> tuple[AgentConversationState, list[dict[str, Any]]]:
    with get_connection(db_path) as conn:
        raw = load_agent_thread_state(conn, thread_id)
    if not raw:
        state = AgentConversationState(
            conversation_id=thread_id,
            thread_id=thread_id,
            run_id=uuid.uuid4().hex[:12],
        )
        return state, []

    last_results = list(raw.pop("last_search_results", []))
    state = AgentConversationState.model_validate(raw)
    return state, last_results


def _save_thread(
    db_path: Path,
    state: AgentConversationState,
    last_results: list[dict[str, Any]],
) -> None:
    payload = state.model_dump()
    payload["last_search_results"] = last_results[:50]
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
            # Fallback to substring search on artist/title/album
            tracks = query_tracks(conn, lib_id, search=artist)

    limit = target_count if target_count is not None else 50
    return tracks[:limit], None


def run_agent_command(
    *,
    db_path: Path,
    provider: LLMProvider,
    command: str,
    thread_id: str = "default",
    input_type: InputType = "text",
    root_path: str | None = None,
) -> dict[str, Any]:
    """Normalize input, call LLM, validate action, execute supported tool, and update memory."""
    normalized = normalize_text_command(
        conversation_id=thread_id,
        thread_id=thread_id,
        text=command,
        input_type=input_type,
    )
    state, last_results = _load_or_init_thread(db_path, thread_id)
    run_id = uuid.uuid4().hex[:12]
    state.run_id = run_id
    state.input_type = normalized.input_type
    state.command_history.append(
        {"input_type": normalized.input_type, "text": normalized.raw_text}
    )
    state.command_history = state.command_history[-20:]

    lib_context: dict[str, Any] = {"library_scanned": False, "track_count": 0}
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

    working_memory_summary = {
        "last_artist": state.artist_preferences[-1] if state.artist_preferences else None,
        "selected_track_count": len(state.selected_tracks),
        "playlist_name": state.playlist_name,
        "last_search_results": [
            {
                "index": idx + 1,
                "track_id": t["track_id"],
                "title": t["title"],
                "artist": t["artist"],
            }
            for idx, t in enumerate(last_results[:10])
        ],
    }

    decision: StructuredDecision = provider.decide_action(
        normalized.raw_text,
        context={**lib_context, "working_memory": working_memory_summary},
    )
    meta = compute_action_metadata(decision)
    action = decision.selected_action
    params = decision.parameters
    state.current_goal = decision.goal_description

    iterations = 1
    observations: list[dict[str, Any]] = []
    matched_tracks: list[dict[str, Any]] = []
    found_playlists: list[dict[str, Any]] = []
    playback_track: dict[str, Any] | None = None
    playlist_proposal_request: dict[str, Any] | None = None
    goal_satisfied = False
    execution_status = "completed"
    assistant_message = decision.explanation

    if action == "search_local_tracks":
        matched_tracks, err = _search_tracks_in_db(
            db_path, root_path, params, decision.target_count
        )
        if err:
            execution_status = "blocked"
            assistant_message = err
            observations.append({"tool": action, "status": "blocked", "detail": err})
        else:
            last_results = matched_tracks
            if params.get("artist") and params["artist"] not in state.artist_preferences:
                state.artist_preferences.append(params["artist"])
                state.artist_preferences = state.artist_preferences[-5:]
            count = len(matched_tracks)
            goal_satisfied = count > 0 and (
                decision.target_count is None or count >= decision.target_count
            )
            observations.append(
                {
                    "tool": action,
                    "status": "ok",
                    "matched_count": count,
                    "target_count": decision.target_count,
                }
            )
            if count == 0:
                assistant_message = "No matching tracks were found in your scanned local library."
            elif decision.target_count and count < decision.target_count:
                assistant_message = (
                    f"Found {count} matching track(s) in your local library "
                    f"(requested {decision.target_count})."
                )
            else:
                assistant_message = f"Found {count} matching track(s) in your local library."

    elif action == "list_playlists":
        if not root_path or not root_path.strip():
            execution_status = "blocked"
            assistant_message = "Select a music folder first to view saved playlists."
        else:
            resolved_root = str(Path(root_path).resolve())
            with get_connection(db_path) as conn:
                lib = get_library_by_root(conn, resolved_root)
                db_pls = list_playlists(conn, int(lib["id"])) if lib else []
            disk_pls = discover_disk_playlists(resolved_root)
            merged = {p["name"]: p for p in disk_pls}
            for p in db_pls:
                merged[p["name"]] = p
            found_playlists = list(merged.values())
            goal_satisfied = True
            observations.append({"tool": action, "status": "ok", "playlist_count": len(found_playlists)})
            assistant_message = (
                f"You have {len(found_playlists)} saved playlist(s) in this library."
                if found_playlists
                else "No saved playlists were found in this library yet."
            )

    elif action == "play_track":
        chosen: dict[str, Any] | None = None
        if params.get("index") is not None:
            idx = int(params["index"]) - 1
            if 0 <= idx < len(last_results):
                chosen = last_results[idx]
        elif params.get("track_id"):
            with get_connection(db_path) as conn:
                chosen = get_track_with_library(conn, str(params["track_id"]))
        elif params.get("query") and root_path:
            found, _ = _search_tracks_in_db(db_path, root_path, {"query": params["query"]}, 1)
            chosen = found[0] if found else None

        if chosen:
            playback_track = {
                "track_id": chosen["track_id"],
                "title": chosen["title"],
                "artist": chosen["artist"],
            }
            goal_satisfied = True
            observations.append({"tool": action, "status": "ok", "track_id": chosen["track_id"]})
            assistant_message = f"Playing '{chosen['title']}' by {chosen['artist']}."
        else:
            execution_status = "no_match"
            observations.append({"tool": action, "status": "no_match"})
            assistant_message = "I could not find that track in the recent results or library."

    elif action == "update_selection":
        mode = params.get("mode", "add_all")
        indices = [int(i) for i in params.get("indices", [])]
        if mode == "clear":
            state.selected_tracks = []
        elif mode == "add_all":
            for t in last_results:
                tid = str(t["track_id"])
                if tid not in state.selected_tracks:
                    state.selected_tracks.append(tid)
        elif mode == "add_indices":
            for i in indices:
                if 1 <= i <= len(last_results):
                    tid = str(last_results[i - 1]["track_id"])
                    if tid not in state.selected_tracks:
                        state.selected_tracks.append(tid)
        elif mode == "remove_indices":
            to_remove: set[str] = set()
            for i in indices:
                if 1 <= i <= len(state.selected_tracks):
                    to_remove.add(state.selected_tracks[i - 1])
                elif 1 <= i <= len(last_results):
                    to_remove.add(str(last_results[i - 1]["track_id"]))
            state.selected_tracks = [tid for tid in state.selected_tracks if tid not in to_remove]

        goal_satisfied = True
        observations.append(
            {"tool": action, "mode": mode, "selected_count": len(state.selected_tracks)}
        )
        assistant_message = f"Updated playlist selection ({len(state.selected_tracks)} track(s) selected)."

    elif action == "create_playlist":
        pl_name = str(params["playlist_name"])
        state.playlist_name = pl_name
        candidate_ids = list(state.selected_tracks)
        if not candidate_ids and params.get("artist"):
            found, _ = _search_tracks_in_db(
                db_path, root_path, {"artist": params["artist"]}, decision.target_count
            )
            candidate_ids = [str(t["track_id"]) for t in found]
        elif not candidate_ids and last_results:
            candidate_ids = [str(t["track_id"]) for t in last_results]

        if candidate_ids:
            playlist_proposal_request = {
                "name": pl_name,
                "track_ids": candidate_ids,
                "target_count": decision.target_count or len(candidate_ids),
            }
            execution_status = "awaiting_human_approval"
            observations.append(
                {
                    "tool": action,
                    "status": "awaiting_human_approval",
                    "track_count": len(candidate_ids),
                }
            )
            assistant_message = (
                f"Prepared a playlist proposal for '{pl_name}' with {len(candidate_ids)} track(s). "
                "Please review and approve it in the modal dialog."
            )
        else:
            execution_status = "clarification_needed"
            observations.append({"tool": action, "status": "no_tracks_selected"})
            assistant_message = (
                f"I'm ready to prepare '{pl_name}', but no tracks are selected yet. "
                "Search for songs or select tracks first."
            )

    elif not meta["is_implemented"]:
        execution_status = "planned_not_implemented"
        observations.append({"tool": action, "status": "planned_not_implemented"})
        assistant_message = (
            f"'{action}' is planned for an upcoming stage and is not available yet. "
            f"{decision.explanation}"
        )

    else:
        execution_status = "clarification_needed" if action == "request_clarification" else "unsupported"
        observations.append({"tool": action, "status": execution_status})

    _save_thread(db_path, state, last_results)

    return {
        "thread_id": state.thread_id,
        "run_id": run_id,
        "provider": provider.provider_name,
        "model": provider.model,
        "assistant_message": assistant_message,
        "tracks": matched_tracks,
        "playlists": found_playlists,
        "playback_track": playback_track,
        "selected_track_ids": state.selected_tracks,
        "playlist_proposal_request": playlist_proposal_request,
        "activity": {
            **meta,
            "execution_status": execution_status,
            "iterations": iterations,
            "observations": observations,
            "goal_satisfied": goal_satisfied,
        },
    }
