# MusicTrail AI — Agent Architecture (Stage 3A.2)

## Overview

MusicTrail AI uses a single, bounded, tool-using agent backed by SQLite working memory (`agent_threads`) and a LangGraph `StateGraph` execution loop (`backend/app/agent_runner.py`).

## Separated Working Memory

Working memory is persisted per `thread_id` in `agent_threads` (`state_json`) with distinct concerns:

1. **Chronological Search History (`search_history`):** Timestamped list of searches (`artist`, `query`, `mood`, `matched_count`, `timestamp`), preserving repeated searches (e.g., `Arctic Monkeys` -> `Adele` -> `Arctic Monkeys` ensures `last_searched_artist` is `Arctic Monkeys`).
2. **Explicit Artist Preferences (`artist_preferences`):** Separate from search history; searching for an artist does not automatically make it a permanent preference.
3. **Current Playback State (`current_playback`):** Tracks `track_id`, `title`, `artist`, `state` (`idle`, `awaiting_confirmation`, `playing`, `paused`, `error`), and `playback_request_id`.
4. **Recently Played (`recently_played`):** Updated only after real frontend `HTMLAudioElement` playback confirmation via `POST /api/agent/playback-ack`.
5. **Recent Search Results (`last_search_results`):** Ordered list of tracks with stable `track_id`s for positional follow-ups (`"Play the first one"`).
6. **Selected Tracks (`selected_tracks`) & Pending Goal (`pending_goal`):** Tracks queued for playlist creation and any unmet shortfall goal.

## Playback Execution & Acknowledgement

- Backend playback tools (`play_track`, `pause_playback`, `resume_playback`, `next_track`, `previous_track`) return `execution_status: "awaiting_playback_confirmation"`, `goal_satisfied: false`, and a unique `playback_command.request_id`.
- `AudioPlayer.tsx` explicitly invokes `audio.play()` / `audio.pause()`, awaits the `play()` promise, listens for media `error` events, and sends `POST /api/agent/playback-ack` with the matching `request_id`.
- `goal_satisfied` becomes `true` **only** after confirmed playback.

## Mood-Based Search Foundation

When a mood/vibe query returns zero literal metadata matches, the LangGraph loop fetches a bounded batch of up to 40 real library tracks and asks the LLM to select matching `track_id`s (`select_ranked_tracks`). Every returned `track_id` is validated against the SQLite candidate batch, and inferred mood is explicitly distinguished from verified metadata.


## Milestone A Updates
- Added `search_by_mood` action routing directly to `recommend_tracks()` instead of repeating literal `search_local_tracks` queries.
- Separated `approval_gate` (`interrupt()`) and `apply_proposal` (`Command(resume=...)` + `execution_receipts` idempotency) nodes backed by `SqliteSaver` checkpoints.
- Added `playback_session_id` and `is_resume` tracking to deduplicate `recently_played` on pause/resume. See [MEMORY_AND_HITL.md](MEMORY_AND_HITL.md).
