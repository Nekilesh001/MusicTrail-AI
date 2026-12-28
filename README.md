# MusicTrail AI

MusicTrail AI is a Windows desktop application for local music library management, playlist creation, and (in upcoming stages) an autonomous Human-in-the-Loop AI agent built with Electron, React, TypeScript, Python, FastAPI, SQLite, and LangGraph.

## Project Status

**Completed & Verified on `dev` (including Windows NSIS Installer)**. See [STATUS.md](STATUS.md), [docs/PROJECT_PRESENTATION.md](docs/PROJECT_PRESENTATION.md), [docs/INSTALLATION.md](docs/INSTALLATION.md), [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md), [docs/API_REFERENCE.md](docs/API_REFERENCE.md), and [MusicTrail-Build.md](MusicTrail-Build.md).

## Architecture Overview

```
+-----------------------------------+
|  Electron Main Process (Node)     |
|  - Manages window & preload IPC   |
|  - Spawns FastAPI on 127.0.0.1    |
|  - Holds per-launch auth token    |
+----------------+------------------+
                 | HTTP (localhost + X-Auth-Token)
+----------------v------------------+
|  Python FastAPI Backend           |
|  - Read-only recursive scanner    |
|  - SQLite library index           |
|  - M3U8 UTF-8 playlist writer     |
|  - Restricted track-ID streamer   |
+-----------------------------------+
```

## Prerequisites (Windows)

- **Python**: 3.11+
- **Node.js**: 22+ and npm 10+
- **Git**: 2.40+

## Quick Start (Windows PowerShell)

1. **Create Python virtual environment & install backend dependencies**:
   ```powershell
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1
   pip install -r backend\requirements.txt
   ```

2. **Install frontend / Electron dependencies**:
   ```powershell
   cd frontend
   npm install
   cd ..
   ```

3. **Launch the desktop application (one command)**:
   ```powershell
   npm --prefix frontend run dev:desktop
   ```

## Configuring LLM Credentials (Optional for Stage 2)

1. Copy `.env.example` to `.env` in the repository root (`d:\MusicTrail-AI\.env`).
2. Fill in **either** Groq or NVIDIA credentials:
   ```dotenv
   LLM_PROVIDER=groq
   GROQ_API_KEY=your_groq_key_here
   GROQ_MODEL=llama-3.3-70b-versatile
   ```
   Or for NVIDIA:
   ```dotenv
   LLM_PROVIDER=nvidia
   NVIDIA_API_KEY=your_nvidia_key_here
   NVIDIA_MODEL=nvidia/llama-3.1-70b-instruct
   ```
3. Never commit `.env` (it is ignored by `.gitignore`). Local scanning, playback, and manual playlists work without any API keys.

## Running Tests

- **Backend unit, Stage 1/1.1, and mocked Stage 2 tests**:
  ```powershell
  $env:PYTHONPATH="backend"; .\.venv\Scripts\python.exe -m pytest backend\tests -v
  ```
- **Opt-in live LLM test** (only after configuring `.env`):
  ```powershell
  $env:RUN_LIVE_LLM_TESTS="1"; $env:PYTHONPATH="backend"; .\.venv\Scripts\python.exe -m pytest backend\tests\test_stage2_live_opt_in.py -v
  ```
- **Frontend component tests, typecheck & build**:
  ```powershell
  Set-Location frontend
  npm test
  npm run typecheck
  npm run build
  ```

## Documentation

- [MusicTrail-Build.md](MusicTrail-Build.md) — Primary project specification
- [STATUS.md](STATUS.md) — Stage-by-stage progress & test results
- [CHANGELOG.md](CHANGELOG.md) — Versioned change history
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — System architecture & security model
- [docs/LLM_INTEGRATION.md](docs/LLM_INTEGRATION.md) — Stage 2 provider & structured decision guide
- [docs/UNIFIED_INPUT_ARCHITECTURE.md](docs/UNIFIED_INPUT_ARCHITECTURE.md) — Unified input & Stage 3A shared state contracts
- [docs/TESTING.md](docs/TESTING.md) — Testing strategy & test guide
