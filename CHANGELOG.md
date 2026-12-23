# Changelog

All notable changes to MusicTrail AI will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added
- **Stage 0 (GitHub Init):** Initialized `main` and `dev` branches with `.gitignore`, `.env.example`, `README.md`, `STATUS.md`, `CHANGELOG.md`, `docs/ARCHITECTURE.md`, and `docs/TESTING.md`.
- **Stage 1 (Backend):** Implemented Python FastAPI backend (`backend/app/main.py`, `config.py`, `database.py`, `scanner.py`, `playlists.py`) with ephemeral loopback port binding, per-launch `X-Auth-Token` authentication, read-only recursive MP3/FLAC/WAV scanner with Unicode/Tamil support, UTF-8 M3U8 playlist preview/approval/creation/resolution, shortfall reporting, and HTTP Range audio streaming by `track_id`.
- **Stage 1 (Desktop UI):** Implemented Electron + React + Vite + TypeScript desktop app (`frontend/electron/main.ts`, `preload.ts`, `src/App.tsx`, `types.ts`, `styles.css`) with strict context isolation, sandboxing, IPC sender validation, custom `musictrail-media://` streaming protocol, folder picker, artist filter, selection, preview/approval, and persistent HTML5 audio player.
- **Stage 1 (Tests):** Added `backend/tests/test_stage1_acceptance.py` and `backend/tests/test_security_and_edge_cases.py` (14/14 passing).
