# MusicTrail AI — Development Status

**Current Stage:** Desktop Stabilization & UI Redesign (Complete — Awaiting Review)
**Active Branch:** `dev`
**Last Updated:** 2026-12-25

## Stage Overview

| Stage | Title | Status |
|-------|-------|--------|
| Stage 0 | GitHub Initialization (`main` & `dev`, `.gitignore`, `.env.example`, `README.md`) | Done |
| Stage 1 | A real disk playlist without API keys (Electron + React + FastAPI + SQLite + Mutagen) | Done |
| Stage 1.1 | Overwrite protection, proposals, readiness fix, stale replacement & async preview fixes | Done |
| Stage 2 | Command center and cloud model (Groq & NVIDIA provider adapter + structured decisions) | Done |
| Stage 2.1 | Strict per-action Pydantic schemas, shared provider validator, connection reset & async guards | Done |
| Stabilization | Playlist modal dialog, audio seeking fix, custom player, scanner report, sidebar UI & Electron E2E | Done (Awaiting Review) |
| Stage 3 | Actual agent, memory and pause/resume (LangGraph + SQLite checkpoints + Unified Input State) | Pending (Contracts Prepared) |
| Stage 4 | Online discovery (MusicBrainz & ListenBrainz) | Pending |
| Stage 5 | Licensed downloads (Jamendo) | Pending |
| Stage 6 | Physical organization and library management | Pending |
| Stage 7 | Desktop polish and delivery (PyInstaller + electron-builder) | Pending |

## Tested Runtime Versions

- **OS:** Windows 11
- **Python:** 3.11.9
- **Node.js:** v22.19.0
- **npm:** 10.9.3
- **Git:** 2.50.0.windows.2

## Test Commands & Results

1. **Backend pytest suite** (`$env:PYTHONPATH="backend"; .\.venv\Scripts\python.exe -m pytest backend\tests -v`):
   - **Result:** `67 passed, 1 skipped` (`test_stage2_live_opt_in.py` skipped without `RUN_LIVE_LLM_TESTS=1`).
2. **Frontend Vitest suite** (`Set-Location frontend; npm test`):
   - **Result:** `6 passed` (`src/App.test.tsx`).
3. **Frontend TypeScript & production build** (`Set-Location frontend; npm run typecheck; npm run build`):
   - **Result:** Passed with 0 TypeScript errors and clean Vite + Electron CommonJS build.
4. **Playwright Electron E2E** (`Set-Location frontend; npm run test:e2e`):
   - **Result:** `1 passed (4.0s)` (`e2e/desktop.spec.ts`: 10 generated WAV fixtures + 1 unsupported `.m4a`, scan, filter, play, seek at 25%/50%/90%, 1-song playlist reject/approve, physical `.m3u8` check, conflict detection, responsive viewports 1280x720..1920x1080, restart & reopen).

## Open Issues / Manual Verification

- Manual re-verification of `MT-01` through `MT-11` on Windows 11 (native OS folder dialog, physical Explorer folder open, Windows 125%/150% DPI scaling) is tracked in [docs/MANUAL_QA.md](docs/MANUAL_QA.md).
- Live LLM provider verification remains for the project owner with `.env` credentials.
