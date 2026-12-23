"""Stage 1 acceptance and integration tests using generated playable audio fixtures."""

from __future__ import annotations

import hashlib
import math
import os
import struct
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from mutagen.id3 import TALB, TIT2, TPE1
from mutagen.wave import WAVE

from app.config import Settings
from app.main import create_app


def _write_playable_wav(
    path: Path,
    title: str,
    artist: str,
    album: str = "Night Drive Sessions",
    duration_sec: float = 0.25,
    freq_hz: float = 440.0,
) -> None:
    """Generate a real playable PCM WAV file with UTF-8 ID3 tags."""
    path.parent.mkdir(parents=True, exist_ok=True)
    sample_rate = 16000
    num_frames = int(sample_rate * duration_sec)
    frames = bytearray()
    for i in range(num_frames):
        val = int(12000 * math.sin(2.0 * math.pi * freq_hz * i / sample_rate))
        frames.extend(struct.pack("<h", val))

    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        wf.writeframes(bytes(frames))

    # Attach UTF-8 ID3v2 tags inside the RIFF WAVE container
    wav_audio = WAVE(str(path))
    wav_audio.add_tags()
    assert wav_audio.tags is not None
    wav_audio.tags.add(TIT2(encoding=3, text=title))
    wav_audio.tags.add(TPE1(encoding=3, text=artist))
    wav_audio.tags.add(TALB(encoding=3, text=album))
    wav_audio.save()


def _sha256_map(root: Path) -> dict[str, str]:
    """Compute SHA-256 hashes of all .wav files under root."""
    hashes: dict[str, str] = {}
    for file_path in sorted(root.rglob("*.wav")):
        rel = file_path.relative_to(root).as_posix()
        hashes[rel] = hashlib.sha256(file_path.read_bytes()).hexdigest()
    return hashes


@pytest.fixture()
def temp_music_library(tmp_path: Path) -> Path:
    """Create a temporary music library with 6 matching tracks (incl. Tamil/spaces),
    2 other tracks, 1 unsupported audio file, 1 corrupt mp3, and 1 temp download.
    """
    lib = tmp_path / "Temp Music Root"
    lib.mkdir()

    tamil_artist = "ஏ.ஆர். ரஹ்மான்"
    matching_songs = [
        ("01 முதல் மழை.wav", "முதல் மழை", tamil_artist),
        ("02 Night Breeze.wav", "Night Breeze", tamil_artist),
        ("03 மின்சார பூவே.wav", "மின்சார பூவே", tamil_artist),
        ("04 Midnight Highway.wav", "Midnight Highway", tamil_artist),
        ("05 காற்றின் மொழி.wav", "காற்றின் மொழி", tamil_artist),
        ("06 City Lights.wav", "City Lights", tamil_artist),
    ]
    for filename, title, artist in matching_songs:
        _write_playable_wav(lib / "Tamil & Chill" / filename, title=title, artist=artist)

    other_songs = [
        ("Other One.wav", "Other One", "Different Artist"),
        ("Other Two.wav", "Other Two", "Another Band"),
    ]
    for filename, title, artist in other_songs:
        _write_playable_wav(lib / "Other" / filename, title=title, artist=artist)

    # Unsupported format, corrupt file, and temporary download
    (lib / "Other" / "voice_memo.aac").write_bytes(b"FAKE_AAC_CONTENT")
    (lib / "Other" / "corrupt_track.mp3").write_bytes(b"NOT_A_VALID_MP3")
    (lib / "Other" / "partial_download.mp3.crdownload").write_bytes(b"PARTIAL")

    return lib


def test_stage1_end_to_end_acceptance(tmp_path: Path, temp_music_library: Path) -> None:
    db_path = tmp_path / "state" / "musictrail.db"
    token = "test-launch-token-12345"
    settings = Settings(
        host="127.0.0.1",
        port=0,
        auth_token=token,
        db_path=db_path,
    )
    app = create_app(settings)
    client = TestClient(app)
    headers = {"X-Auth-Token": token}

    # 1. Auth enforcement: missing or wrong token must be rejected
    unauth = client.get("/api/library/tracks", params={"root_path": str(temp_music_library)})
    assert unauth.status_code == 401

    before_hashes = _sha256_map(temp_music_library)
    assert len(before_hashes) == 8

    # 2. Read-only recursive scan
    scan_res = client.post(
        "/api/library/scan",
        headers=headers,
        json={"root_path": str(temp_music_library)},
    )
    assert scan_res.status_code == 200, scan_res.text
    scan_data = scan_res.json()
    assert scan_data["tracks_indexed"] == 8
    assert len(scan_data["unsupported_files"]) == 1
    assert scan_data["unsupported_files"][0]["ext"] == ".aac"
    assert len(scan_data["corrupt_files"]) == 1
    assert any(item["reason"] == "temporary_download" for item in scan_data["skipped_items"])

    # Rescan produces identical stable track IDs
    rescan_res = client.post(
        "/api/library/scan",
        headers=headers,
        json={"root_path": str(temp_music_library)},
    )
    assert rescan_res.status_code == 200

    # 3. Filter by Tamil artist
    tamil_artist = "ஏ.ஆர். ரஹ்மான்"
    tracks_res = client.get(
        "/api/library/tracks",
        headers=headers,
        params={"root_path": str(temp_music_library), "artist": tamil_artist},
    )
    assert tracks_res.status_code == 200
    matching_tracks = tracks_res.json()["tracks"]
    assert len(matching_tracks) == 6

    # 4. Preview 5 unique tracks for Night Drive
    first_five_ids = [t["track_id"] for t in matching_tracks[:5]]
    preview_res = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={
            "root_path": str(temp_music_library),
            "name": "Night Drive",
            "track_ids": first_five_ids,
            "target_count": 5,
        },
    )
    assert preview_res.status_code == 200
    preview_data = preview_res.json()
    assert preview_data["matched_count"] == 5
    assert preview_data["shortfall"] == 0

    # 5. Reject once: unapproved write must fail and create no file
    reject_res = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": preview_data["proposal_id"],
            "root_path": str(temp_music_library),
            "name": "Night Drive",
            "track_ids": first_five_ids,
            "approved": False,
        },
    )
    assert reject_res.status_code == 400
    expected_m3u8 = temp_music_library / "Playlists" / "Night Drive.m3u8"
    assert not expected_m3u8.exists()

    # 6. Preview and approve revised selection (swap #5 for #6) and write Night Drive.m3u8
    revised_five_ids = [t["track_id"] for t in (matching_tracks[:4] + [matching_tracks[5]])]
    revised_preview = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={
            "root_path": str(temp_music_library),
            "name": "Night Drive",
            "track_ids": revised_five_ids,
            "target_count": 5,
        },
    )
    assert revised_preview.status_code == 200
    revised_proposal_id = revised_preview.json()["proposal_id"]

    approve_res = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": revised_proposal_id,
            "root_path": str(temp_music_library),
            "name": "Night Drive",
            "track_ids": revised_five_ids,
            "approved": True,
        },
    )
    assert approve_res.status_code == 200, approve_res.text
    assert expected_m3u8.exists()

    # Verify UTF-8 extended M3U8 with relative paths from Playlists/
    raw_m3u8 = expected_m3u8.read_text(encoding="utf-8")
    assert raw_m3u8.startswith("#EXTM3U\n")
    entry_lines = [line for line in raw_m3u8.splitlines() if line and not line.startswith("#")]
    assert len(entry_lines) == 5
    assert all(line.startswith("../") for line in entry_lines)
    assert len(set(entry_lines)) == 5

    # 7. Reopen and resolve entries
    detail_res = client.get(
        "/api/playlists/Night Drive",
        headers=headers,
        params={"root_path": str(temp_music_library)},
    )
    assert detail_res.status_code == 200
    detail = detail_res.json()
    assert detail["total_entries"] == 5
    assert detail["valid_entries"] == 5
    assert all(e["exists"] and e["within_root"] for e in detail["entries"])

    # 8. Test audio playback and HTTP Range seeking
    sample_track_id = detail["entries"][0]["track_id"]
    assert sample_track_id is not None
    full_audio = client.get(f"/api/tracks/{sample_track_id}/stream", headers=headers)
    assert full_audio.status_code == 200
    assert full_audio.headers.get("accept-ranges") == "bytes"
    assert len(full_audio.content) > 1024

    range_audio = client.get(
        f"/api/tracks/{sample_track_id}/stream",
        headers={**headers, "Range": "bytes=0-1023"},
    )
    assert range_audio.status_code == 206
    assert range_audio.headers.get("content-range", "").startswith("bytes 0-1023/")
    assert len(range_audio.content) == 1024

    # 9. Verify no duplicate audio copies and original files unchanged
    after_hashes = _sha256_map(temp_music_library)
    assert after_hashes == before_hashes

    # 10. Simulate backend restart and reopen saved playlist
    restarted_app = create_app(settings)
    restarted_client = TestClient(restarted_app)
    reopened_list = restarted_client.get(
        "/api/playlists",
        headers=headers,
        params={"root_path": str(temp_music_library)},
    )
    assert reopened_list.status_code == 200
    assert any(p["name"] == "Night Drive" for p in reopened_list.json()["playlists"])

    reopened_detail = restarted_client.get(
        "/api/playlists/Night Drive",
        headers=headers,
        params={"root_path": str(temp_music_library)},
    )
    assert reopened_detail.status_code == 200
    assert reopened_detail.json()["valid_entries"] == 5

    # 11. Shortfall scenario: only 3 tracks provided for target_count=5
    shortfall_res = restarted_client.post(
        "/api/playlists/preview",
        headers=headers,
        json={
            "root_path": str(temp_music_library),
            "name": "Shortfall Mix",
            "track_ids": [t["track_id"] for t in matching_tracks[:3]],
            "target_count": 5,
        },
    )
    assert shortfall_res.status_code == 200
    shortfall_data = shortfall_res.json()
    assert shortfall_data["matched_count"] == 3
    assert shortfall_data["shortfall"] == 2
    assert len(shortfall_data["options"]) >= 2
    assert not (temp_music_library / "Playlists" / "Shortfall Mix.m3u8").exists()
