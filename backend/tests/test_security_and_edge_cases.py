"""Security, edge-case, and subprocess startup tests for Stage 1."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import wave
from pathlib import Path

import httpx
import pytest

from app.playlists import read_m3u8_playlist, validate_playlist_name
from app.scanner import scan_directory


def _write_untagged_wav(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 800)


def test_missing_tags_fallback(tmp_path: Path) -> None:
    lib = tmp_path / "UntaggedLib"
    _write_untagged_wav(lib / "Mystery Track.wav")

    report = scan_directory(lib)
    assert len(report.tracks) == 1
    track = report.tracks[0]
    assert track["title"] == "Mystery Track"
    assert track["artist"] == "Unknown Artist"
    assert track["album"] == "Unknown Album"


@pytest.mark.parametrize(
    "bad_name",
    ["", "   ", "..", "foo..bar", "CON", "NUL", "com1", "bad/name", "bad\\name", "bad:name"],
)
def test_playlist_name_validation_rejects_unsafe_names(bad_name: str) -> None:
    with pytest.raises(ValueError):
        validate_playlist_name(bad_name)


def test_playlist_reader_blocks_path_escape(tmp_path: Path) -> None:
    lib = tmp_path / "SafeLib"
    playlists_dir = lib / "Playlists"
    playlists_dir.mkdir(parents=True)

    outside_file = tmp_path / "outside.wav"
    _write_untagged_wav(outside_file)

    m3u8 = playlists_dir / "EscapeTest.m3u8"
    m3u8.write_text("#EXTM3U\n#EXTINF:1,Evil - Escape\n../../outside.wav\n", encoding="utf-8")

    detail = read_m3u8_playlist(lib, "EscapeTest")
    assert detail["total_entries"] == 1
    assert detail["valid_entries"] == 0
    assert detail["entries"][0]["within_root"] is False
    assert detail["entries"][0]["exists"] is False


@pytest.mark.parametrize("iteration", range(10))
def test_ephemeral_port_backend_subprocess(tmp_path: Path, iteration: int) -> None:
    backend_dir = Path(__file__).resolve().parent.parent
    env = {
        **os.environ,
        "MUSICTRAIL_HOST": "127.0.0.1",
        "MUSICTRAIL_PORT": "0",
        "MUSICTRAIL_AUTH_TOKEN": "subproc-token",
        "MUSICTRAIL_DB_PATH": str(tmp_path / f"subproc_{iteration}.db"),
        "PYTHONUNBUFFERED": "1",
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "app.main"],
        cwd=str(backend_dir),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        assert proc.stdout is not None
        ready_line = proc.stdout.readline().strip()
        payload = json.loads(ready_line)
        assert payload["status"] == "ready"
        port = int(payload["port"])
        assert port > 0

        resp = httpx.get(f"http://127.0.0.1:{port}/health", timeout=5.0)
        assert resp.status_code == 200
        assert resp.json() == {"status": "ok"}
    finally:
        proc.terminate()
        proc.wait(timeout=5)
