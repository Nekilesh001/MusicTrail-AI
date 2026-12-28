# MusicTrail AI — Architecture

## High-Level System Architecture

MusicTrail AI is a local-first Windows desktop application composed of two cooperating processes:

1. **Electron Main + Preload + React Renderer (`frontend/`)**:
   - **Main Process** (`electron/main.ts`):
     - Spawns the Python FastAPI backend on `127.0.0.1` using an ephemeral port (`0`).
     - Generates a per-launch 32-byte cryptographically random token (`MUSICTRAIL_AUTH_TOKEN`) and passes it to the backend via environment variable.
     - Maintains an `authorizedRoots` allowlist populated only via the native folder picker (`dialog.showOpenDialog`) and persisted under `userData/authorized-roots.json`, rejecting arbitrary renderer-supplied paths.
     - Enforces strict security boundaries: `contextIsolation: true`, `sandbox: true`, `nodeIntegration: false`, navigation/new-window blocking, and sender URL validation on all IPC handlers.
     - Proxies all backend API requests and audio stream requests (`musictrail-media://track/<trackId>`) so the renderer never sees the backend port or auth token.
     - Terminates the backend process cleanly on app exit.
   - **Preload Script** (`electron/preload.ts`):
     - Exposes a minimal, typed `window.musictrail` API via `contextBridge`.
   - **React + Vite + TypeScript UI** (`src/`):
     - Modularized into `LibrarySelector`, `TrackTable`, `PlaylistBuilder`, `PlaylistPreview`, `SavedPlaylists`, and `AudioPlayer` under `src/components/`.
     - Automatically invalidates any pending preview (and notifies the backend to reject the stale proposal) whenever the selected tracks, playlist name, target count, or library root changes.

2. **Python FastAPI Backend (`backend/`)**:
   - **API Layer** (`app/main.py`):
     - Listens on `127.0.0.1:<ephemeral_port>` and emits a single JSON readiness line (`{"port": ..., "status": "ready"}`) to stdout.
     - Enforces `X-Auth-Token` verification on all endpoints.
     - Rejects filesystem roots and OS system directories as library roots, and requires an authorized/scanned library record for all library and playlist queries.
   - **Scanner** (`app/scanner.py`):
     - Read-only recursive directory traversal for `.mp3`, `.flac`, and `.wav` using `mutagen`.
     - Excludes system directories, temporary downloads, and symlinks/junctions escaping the root.
   - **Database** (`app/database.py`):
     - SQLite database storing `libraries`, `tracks`, `playlists`, and `playlist_proposals` (server-side pending/rejected/expired/consumed proposals).
   - **Playlist Engine** (`app/playlists.py`):
     - Validates playlist names and resolves `Playlists/` + target `.m3u8` paths strictly inside the authorized library root (blocking symlink/junction escapes).
     - Detects existing playlists at preview time and rechecks conflicts at execution time, requiring explicit replacement confirmation (`allow_replace: true`).
     - Writes UTF-8 extended M3U8 playlists atomically via a temporary sibling file + `os.fsync` + `os.replace`, preserving the original file on any failure.
   - **Audio Streamer** (`app/main.py`):
     - Serves local audio bytes by `track_id` only with HTTP `206 Partial Content` range support for seeking.
   - **LLM Decision Layer** (`app/llm/`):
     - Provider-independent interface (`GroqProvider`, `NvidiaProvider`) reading `.env` credentials server-side only, validating structured JSON decisions with Pydantic (`StructuredDecision`), and computing `requires_human_approval` in application code. See [docs/LLM_INTEGRATION.md](LLM_INTEGRATION.md).
   - **Unified Input & State Contracts** (`app/input_contracts.py`) & **LangGraph Agent** (`app/agent_runner.py`):
     - Normalizes `text`, `voice`, `bulk_text`, `txt_import`, and `csv_import` into `NormalizedCommand` and runs a bounded `StateGraph` loop (`decide` -> `execute` -> `evaluate`) with SQLite-persisted working memory (`agent_threads`) and verified playback acknowledgement (`/api/agent/playback-ack`). See [docs/AGENT_ARCHITECTURE.md](AGENT_ARCHITECTURE.md), [docs/LANGGRAPH_WORKFLOW.md](LANGGRAPH_WORKFLOW.md), and [docs/UNIFIED_INPUT_ARCHITECTURE.md](UNIFIED_INPUT_ARCHITECTURE.md).


## Milestone A Additions
- **Music Intelligence Engine (`backend/app/music_intelligence/`)**: Local audio descriptor extraction, hybrid mood/activity classification, constraint-aware recommendation, and background analysis service. See [MUSIC_INTELLIGENCE.md](MUSIC_INTELLIGENCE.md).
- **Database Migrations v2 & v3 (`backend/app/database.py`)**: Added `track_audio_features`, `track_moods`, `track_activities`, `recommendation_feedback`, `user_preferences`, `conversations`, `agent_runs`, and `execution_receipts`.


## Milestone B Architecture
- **Migration v4 (`backend/app/database.py`)**: `bulk_batches`, `bulk_batch_items`, `inbox_items`, `organization_history`, and `metadata_cache`.
- **Services**: `bulk_service.py`, `voice_service.py` (Faster-Whisper), `discovery_service.py` (MusicBrainz/ListenBrainz/Cover Art Archive), `inbox_service.py` (`watchdog`), `organization_service.py`, and `telegram_service.py`.

- **Similarity & Packaging**: `music_intelligence/similarity.py` (weighted multi-feature ranking with renormalization), `inbox_service.py` (`download_authorized_audio` atomic `.part` staging), `backend/musictrail_backend.spec`, `frontend/package.json` (`electron-builder` NSIS), and `scripts/build_windows.ps1`.
- **Extended Documentation**: See [DATABASE_SCHEMA.md](DATABASE_SCHEMA.md), [API_REFERENCE.md](API_REFERENCE.md), [INSTALLATION.md](INSTALLATION.md), and [PROJECT_PRESENTATION.md](PROJECT_PRESENTATION.md).
