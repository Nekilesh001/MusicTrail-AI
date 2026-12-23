# MusicTrail AI — Architecture

## High-Level System Architecture

MusicTrail AI is a local-first Windows desktop application composed of two cooperating processes:

1. **Electron Main + Preload + React Renderer (`frontend/`)**:
   - **Main Process** (`electron/main.ts`):
     - Spawns the Python FastAPI backend on `127.0.0.1` using an ephemeral port (`0`).
     - Generates a per-launch 32-byte cryptographically random token (`MUSICTRAIL_AUTH_TOKEN`) and passes it to the backend via environment variable.
     - Enforces strict security boundaries: `contextIsolation: true`, `sandbox: true`, `nodeIntegration: false`, navigation/new-window blocking, and sender URL validation on all IPC handlers.
     - Proxies all backend API requests and audio stream requests so the renderer never sees the backend port or auth token.
     - Terminates the backend process cleanly on app exit.
   - **Preload Script** (`electron/preload.ts`):
     - Exposes a minimal, typed `window.musictrail` API via `contextBridge`.
     - Validates or passes only structured IPC calls (`pickFolder`, `scanLibrary`, `getTracks`, `previewPlaylist`, `createPlaylist`, `getPlaylists`, `getPlaylistEntries`, `getTrackAudioUrl`, `getBackendStatus`).
   - **React + Vite + TypeScript UI** (`src/`):
     - Renders the library view, folder picker, artist filter, track selection, playlist preview/approval modal, saved playlist viewer, and HTML5 audio player with seeking.

2. **Python FastAPI Backend (`backend/`)**:
   - **API Layer** (`app/main.py`):
     - Listens on `127.0.0.1:<ephemeral_port>` and prints a single JSON readiness line (`{"port": ..., "status": "ready"}`) to stdout so Electron can discover the port.
     - Enforces `X-Auth-Token` verification on all endpoints via FastAPI dependency.
     - No permissive CORS (`CORSMiddleware` is not needed since Electron main proxies requests, or restricted strictly if needed).
   - **Scanner** (`app/scanner.py`):
     - Read-only recursive directory traversal.
     - Excludes program/system directories, temporary downloads (`.part`, `.crdownload`, `.tmp`), and symlinks/junctions pointing outside the allowed library root.
     - Extracts metadata using `mutagen` for `.mp3`, `.flac`, and `.wav`.
     - Gracefully handles Unicode (including Tamil, spaces, etc.), missing tags, corrupt files, and permission errors without aborting the scan.
     - Computes deterministic stable `track_id` values and stores relative paths from the library root.
     - Reports unsupported audio formats honestly in scan summaries.
   - **Database** (`app/database.py`):
     - SQLite database storing `libraries`, `tracks`, and `playlists` metadata.
   - **Playlist Engine** (`app/playlists.py`):
     - Generates UTF-8 extended M3U (`#EXTM3U` / `#EXTINF`) files under `<root>/Playlists/<Name>.m3u8`.
     - Writes relative paths from the playlist directory (e.g., `../Artist/song.mp3`).
     - Resolves saved `.m3u8` entries back to existing files on disk and detects missing/broken links.
   - **Audio Streamer** (`app/main.py`):
     - Serves local audio bytes by `track_id` only (never arbitrary file paths) with HTTP `206 Partial Content` range support for seeking (`FileResponse` / `StreamingResponse`).
