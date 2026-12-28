# MusicTrail AI — Persistent Memory & LangGraph Human-in-the-Loop (HITL)

## 1. Database Schema & Migrations (`backend/app/database.py`)

Schema updates use a versioned `schema_migrations` table (`LATEST_SCHEMA_VERSION = 3`):

- **Migration 1**: Baseline `libraries`, `tracks`, `playlists`, `playlist_proposals`, `preferences`, `agent_threads`.
- **Migration 2**: `track_audio_features`, `track_moods`, `track_activities`.
- **Migration 3**: `recommendation_feedback`, `user_preferences`, `conversations`, `agent_runs`, `execution_receipts`.

`replace_library_tracks()` uses `ON CONFLICT(track_id) DO UPDATE` instead of deleting all rows on rescan, ensuring cached audio features and human mood corrections survive rescans.

## 2. LangGraph StateGraph & SQLite Checkpointing (`backend/app/agent_runner.py`)

- Compiled with `langgraph-checkpoint-sqlite` (`SqliteSaver`) stored in `musictrail_checkpoints.sqlite` alongside the main database.
- **Nodes**:
  - `decide`: Calls the active LLM provider (`groq` or `nvidia`) with working memory summary and previous step outcomes. Enforces `MAX_MODEL_DECISIONS = 8` and `MAX_CONSECUTIVE_NO_PROGRESS = 2`.
  - `execute`: Validates and runs `search_by_mood`, `search_local_tracks`, `select_ranked_tracks`, playback actions, memory recall (`recall_memory`, `get_search_history`, `get_recently_played`, `get_selection`, `get_current_track`), or prepares a server-side `playlist_proposal`. Prevents repeating identical 0-result queries.
  - `approval_gate`: Separate node that calls LangGraph `interrupt(pending_approval)` for file-changing operations (`create_playlist`), pausing execution with zero further LLM calls.
  - `apply_proposal`: Separate node executed ONLY after `Command(resume={"decision": ...})`! Checks `execution_receipts` by `proposal_id` to guarantee idempotency (preventing duplicate execution after restart or double-click).
  - `evaluate`: Routes back to `decide` when multi-step continuation is needed within budget, or ends.

## 3. Conversation Persistence & Playback Session Deduplication

- Every agent command updates `conversations` and `agent_runs` in SQLite.
- On restart, the UI restores the active conversation (`GET /api/conversations`) and any interrupted runs (`GET /api/agent/pending-approvals`), allowing the user to **Approve**, **Reject**, **Cancel**, or request **Alternatives**.
- Playback confirmation (`acknowledge_playback`) tracks `playback_session_id` and `is_resume`: resuming a paused track continues the same listening session without adding duplicate `recently_played` entries, while deliberate replays create new events and `GET /api/agent/recently-played?distinct=true` provides a deduplicated view.


## Milestone B.1 Contextual Continuation & Track Correction HITL
- **Persisted Search Contexts (`agent_search_contexts`)**: Stores `thread_id`, `run_id`, `mood`, `activity`, `artist`, `language`, `requested_count`, `excluded_artists`, `rejected_track_ids`, and `previous_results` for typed continuation actions (`POST /api/agent/continue`), rejecting stale or already-consumed continuations.
- **HITL Classification Edits & Undo**: `update_track_mood` and `update_track_language` interrupt at `approval_gate` before writing to SQLite (`track_moods`, `track_languages`). Snapshots in `track_intelligence_meta.previous_human_snapshot_json` support `undo_human_correction` without modifying audio files.
