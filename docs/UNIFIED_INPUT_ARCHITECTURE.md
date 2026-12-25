# MusicTrail AI — Unified Input & Extensible Agent Architecture

This document defines the unified input architecture and shared state contracts for Stage 3A and beyond.

## 1. Interchangeable Input Methods

MusicTrail AI supports three interchangeable input modes that share the **same agent, conversation thread, working memory, and execution state**, allowing users to switch modes mid-task without losing context:

1. **Text commands** (`input_type: "text"`)
2. **Voice commands** (`input_type: "voice"` — future STT adapter produces text)
3. **Bulk song input** (`input_type: "bulk_text"`, `"txt_import"`, `"csv_import"`)

All input adapters normalize into a single `NormalizedCommand` (`backend/app/input_contracts.py`) before entering the agent:
- `conversation_id`
- `thread_id`
- `input_type`
- `raw_text`
- `song_requests` (`[{title, artist, raw_text}]`)
- `metadata`

## 2. Shared Agent State Contract

The LangGraph checkpointed state (`AgentConversationState`) maintains JSON-serializable working memory across turns and input-mode switches:

| Field | Purpose |
|-------|---------|
| `conversation_id` | Logical conversation identifier |
| `thread_id` | LangGraph SQLite checkpoint thread key |
| `run_id` | Current agent run execution identifier |
| `input_type` | Input method used for the active turn |
| `command_history` | Ordered history of normalized user commands |
| `current_goal` | Active goal description |
| `song_requests` | Parsed individual or bulk song requests |
| `artist_preferences` | Explicit/session artist preferences |
| `playlist_name` | Target playlist name in context |
| `pending_clarifications` | Unresolved questions awaiting user answer |
| `selected_tracks` | Candidate/approved track IDs |
| `rejected_tracks` | Tracks rejected in the current context |
| `user_feedback` | Likes, dislikes, skips, and edits |
| `download_queue_reference` | Reference ID to a queued download batch |

## 3. Decoupled External Music Source Adapters

External discovery and download providers (MusicBrainz, ListenBrainz, Jamendo, or future sources) sit behind separate provider adapter interfaces. The agent interacts only with normalized track/source schemas and never couples directly to a specific download provider's API or URL scheme.

## 4. Planned Capabilities Enabled by This Contract

- Individual song searches, song+artist matching, and multi-song bulk requests
- Voice-based follow-up instructions and context-aware commands
- Duplicate detection before download or playlist addition
- Authorized individual and bulk downloads -> unorganized download inbox -> recently downloaded collection
- Automatic playlist recommendations and physical folder organization
- One canonical physical audio file referenced by multiple `.m3u8` playlists
