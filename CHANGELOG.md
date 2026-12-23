# Changelog

All notable changes to MusicTrail AI will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- **Stage 1.1 (Overwrite Protection & Atomic Writes):** Added existing playlist conflict detection in previews and execution-time rechecks; implemented atomic M3U8 writes (`os.fsync` + `os.replace` with temp-file cleanup) so original playlists are preserved on failure.
- **Stage 1.1 (Server-Side Proposal Validation):** Added `playlist_proposals` SQLite table with unique `proposal_id`, expiration, status lifecycle (`pending`, `rejected`, `expired`, `approved_consumed`), exact parameter matching, and track-on-disk revalidation.
- **Stage 1.1 (Authorized Roots & FS Safety):** Restricted Electron IPC and backend endpoints to user-authorized library roots; added symlink/junction escape checks on `Playlists/` and target `.m3u8` files.
- **Stage 1.1 (Frontend Refactor & Invalidation):** Extracted `LibrarySelector`, `TrackTable`, `PlaylistBuilder`, `PlaylistPreview`, `SavedPlaylists`, and `AudioPlayer`; added automatic preview invalidation on input/selection changes and explicit replacement confirmation UI.
- **Stage 1.1 (Tests):** Added backend regression tests (`backend/tests/test_stage1_1_regressions.py`) and Vitest frontend component tests (`frontend/src/App.test.tsx`).

### Added (Earlier)
- **Stage 0 (GitHub Init):** Initialized `main` and `dev` branches with `.gitignore`, `.env.example`, `README.md`, `STATUS.md`, `CHANGELOG.md`, `docs/ARCHITECTURE.md`, and `docs/TESTING.md`.
- **Stage 1 (Backend & Desktop):** Implemented FastAPI backend, read-only MP3/FLAC/WAV scanner, UTF-8 M3U8 playlists, HTTP Range audio streaming, and Electron + React + TypeScript desktop shell.
