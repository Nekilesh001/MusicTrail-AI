# MusicTrail AI — Installation & Packaging Guide

## Prerequisites (Development)

- **Windows 10 / 11 (x64)**
- **Python 3.11+**
- **Node.js 20+ and npm 10+**

## 1. Backend Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
```

## 2. Environment Configuration

Copy `.env.example` to `.env` in the repository root and configure your optional API credentials:

```env
LLM_PROVIDER=groq
GROQ_API_KEY=your_key_here
GROQ_MODEL=openai/gpt-oss-20b
NVIDIA_API_KEY=
NVIDIA_MODEL=
MUSICBRAINZ_CONTACT=your-email@example.com
```

> Local library scanning, playback, playlist creation, Librosa audio analysis, and deterministic mood fallback all work offline without an API key.

## 3. Frontend Setup

```powershell
cd frontend
npm install
npm run build
```

## 4. Launch Desktop App (Development)

```powershell
cd frontend
npm run dev:desktop
```

## 5. Windows Packaging (PyInstaller + Electron Builder)

To build a standalone Windows NSIS installer (`MusicTrail AI-Setup-0.1.0.exe`):

1. Install packaging dependencies on your Windows build machine:
   - Python: `.\.venv\Scripts\python.exe -m pip install pyinstaller`
   - Node (`frontend/`): `npm install -D electron-builder`
2. Run the packaging script from the repository root:
   ```powershell
   .\scripts\build_windows.ps1
   ```
3. The script bundles `backend/app/main.py` via `backend/musictrail_backend.spec` into `backend/dist/musictrail-backend/`, builds the React + Electron TypeScript assets, and packages them via `electron-builder --win nsis` into `frontend/release/`.
   - User data (`musictrail.db`, `authorized-roots.json`) is stored in Electron `userData` and preserved across upgrades and uninstalls (`deleteAppDataOnUninstall: false`).
