# MusicTrail AI — Backend API Reference

All endpoints are served locally by FastAPI on `127.0.0.1:<ephemeral_port>`. Requests from Electron include the per-session `X-MusicTrail-Token` header.

## Health & Library

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/health` | Readiness probe (`{"status": "ok"}`). |
| `POST` | `/api/libraries/scan` | Scan an authorized music folder and return indexed tracks + scan summary. |
| `GET` | `/api/tracks` | List tracks with optional `artist`, `mood`, `activity`, `language`, and `search` filters. |
| `GET` | `/api/tracks/{track_id}/stream` | Stream audio with HTTP `206 Partial Content` and `Accept-Ranges: bytes` support. |

## Playlists & Approvals

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/playlists/preview` | Create a server-side `proposal_id` (`reference` or `physical_folder`) with conflict & fingerprint detection. |
| `POST` | `/api/playlists` | Execute an approved `proposal_id` (validating fingerprint, storage mode, and destination). |
| `POST` | `/api/playlists/proposals/{proposal_id}/reject` | Reject a pending proposal without modifying disk files. |
| `GET` | `/api/playlists` | List saved Reference M3U8 playlists and Physical Playlist Folders. |
| `GET` | `/api/playlists/{name}` | Read resolved playlist entries. |

## LLM Provider & Music Intelligence

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `GET` | `/api/llm/status` | Active provider, model, and credential configuration status (no raw keys). |
| `GET` | `/api/llm/models` | Discover available Groq/NVIDIA models dynamically. |
| `POST` | `/api/llm/preferences` | Persist selected provider and model preferences. |
| `POST` | `/api/llm/test` | Verify structured JSON output compatibility with the active provider/model. |
| `POST` | `/api/analysis/start` | Start background analysis (`all`, `new`, `enrich_missing`, `retry_failed`, `force_all`). |
| `GET` | `/api/analysis/status` | Current analysis progress (`completed`, `pending`, `failed`, `last_error`). |
| `GET` | `/api/analysis/stats` | Library intelligence breakdown (`total_tracks`, `locally_analyzed`, `cloud_enriched`, `unknown_language`, `failed_tracks`, `remaining_tracks`). |
| `POST` | `/api/analysis/pause` / `resume` / `cancel` | Control active background analysis. |
| `POST` | `/api/tracks/{track_id}/feedback` | Record human feedback (`like`, `dislike`, mood corrections, language overrides). |
| `GET` | `/api/preferences` / `POST` / `DELETE` | Inspect, save, or forget long-term user preferences. |

## Autonomous Agent, Discovery, Voice, Bulk & Inbox

| Method | Endpoint | Purpose |
| :--- | :--- | :--- |
| `POST` | `/api/agent/command` | Execute a normalized command through the bounded LangGraph loop. |
| `POST` | `/api/agent/continue` | Execute a typed structured continuation action (`accept_partial`, `relax_constraints`, etc.). |
| `POST` | `/api/agent/resume` | Approve, modify, or reject a pending HITL proposal (`thread_id`, `run_id`, `proposal_id`). |
| `POST` | `/api/agent/cancel` | Cancel an active agent run. |
| `POST` | `/api/agent/playback-ack` | Confirm actual HTMLAudioElement playback (`playing` or `error`) back to the agent. |
| `GET` | `/api/agent/approvals/pending` | List unresolved HITL proposals across restarts. |
| `GET` | `/api/conversations` | List saved conversation threads and messages. |
| `POST` | `/api/voice/transcribe` | Local Faster-Whisper transcription (English, Tamil, mixed). |
| `POST` | `/api/bulk/parse` / `/api/bulk/batches` | Parse and persist bulk song request batches. |
| `GET` | `/api/discovery/search` | Search MusicBrainz / ListenBrainz / Cover Art Archive metadata. |
| `POST` | `/api/inbox/import` / `POST /api/inbox/download` | Import local files or download authorized HTTPS audio atomically via `.part` staging. |
| `POST` | `/api/organization/propose` / `apply` / `undo` | Propose, approve, execute, and undo physical file organization. |
