# MusicTrail AI — Testing Strategy

## Overview

Every stage of MusicTrail AI is verified with automated tests using generated temporary fixtures (never touching any personal music library) and manual verification steps.

## Stage 1 Testing

### Automated Tests (`backend/tests/`)
- **Scanner Tests**:
  - Recursive scan of `.mp3`, `.flac`, `.wav` with Unicode tags (including Tamil characters and spaces).
  - Handling of missing tags, corrupt/zero-byte audio files, and unsupported formats (`.aac`, `.ogg`, etc.).
  - Exclusion of temporary download files (`.tmp`, `.part`, `.crdownload`) and symlinks/junctions escaping the library root.
  - Stable `track_id` generation across rescans.
- **Stage 1 Acceptance Test (`test_stage1_acceptance.py`)**:
  - Generates a temporary library with 6 matching tracks (including Tamil artist/title tags and spaces) and 2 non-matching tracks.
  - Previews 5 unique tracks for `Night Drive`.
  - Rejects the preview once and verifies no `.m3u8` file was written to disk.
  - Approves a revised 5-track selection and writes `Playlists/Night Drive.m3u8` under the root.
  - Reopens and resolves all 5 entries from `Night Drive.m3u8`, verifying 5 unique existing files, UTF-8 encoding, and relative paths from `Playlists/`.
  - Tests audio playback and HTTP Range seeking (`Range: bytes=0-1023` -> `206 Partial Content`) for a track ID.
  - Verifies original audio files are byte-for-byte unchanged (SHA-256) and no duplicate audio files were created.
  - Simulates backend restart (new FastAPI app + DB instance) and reopens the saved playlist.
  - Tests shortfall scenario (only 3 matching tracks for a 5-track request) and verifies shortfall reporting.

### Frontend & Desktop Checks
- `npm --prefix frontend run typecheck`
- `npm --prefix frontend run build`
- One-command launcher (`npm --prefix frontend run dev:desktop`)
