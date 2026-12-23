# MusicTrail AI

MusicTrail AI is a Windows desktop application for local music library management, playlist creation, and (in upcoming stages) an autonomous Human-in-the-Loop AI agent built with Electron, React, TypeScript, Python, FastAPI, SQLite, and LangGraph.

## Project Status

Currently in **Stage 1: A real disk playlist without API keys**. See [STATUS.md](STATUS.md) for current progress and [MusicTrail-Build.md](MusicTrail-Build.md) for the full specification.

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

## Running Tests

- **Backend unit & Stage 1 acceptance tests**:
  ```powershell
  .\.venv\Scripts\python.exe -m pytest backend\tests -v
  ```
- **Frontend typecheck & build**:
  ```powershell
  npm --prefix frontend run typecheck
  npm --prefix frontend run build
  ```

## Documentation

- [MusicTrail-Build.md](MusicTrail-Build.md) — Primary project specification
- [STATUS.md](STATUS.md) — Stage-by-stage progress & test results
- [CHANGELOG.md](CHANGELOG.md) — Versioned change history
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — System architecture & security model
- [docs/TESTING.md](docs/TESTING.md) — Testing strategy & Stage 1 acceptance test guide
