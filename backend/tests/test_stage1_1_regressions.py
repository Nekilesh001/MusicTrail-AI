"""Stage 1.1 regression tests for overwrite protection, proposal validation, and FS safety."""

from __future__ import annotations

import os
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.playlists import resolve_safe_playlist_destination, write_m3u8_playlist


def _write_wav(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 400)


@pytest.fixture()
def api_env(tmp_path: Path):
    lib = tmp_path / "TestLib"
    _write_wav(lib / "Artist A" / "Track 1.wav")
    _write_wav(lib / "Artist A" / "Track 2.wav")
    _write_wav(lib / "Artist A" / "Track 3.wav")

    db_path = tmp_path / "state" / "musictrail.db"
    token = "stage11-token"
    app = create_app(Settings(host="127.0.0.1", port=0, auth_token=token, db_path=db_path))
    client = TestClient(app)
    headers = {"X-Auth-Token": token}

    scan = client.post("/api/library/scan", headers=headers, json={"root_path": str(lib)})
    assert scan.status_code == 200
    tracks = client.get(
        "/api/library/tracks",
        headers=headers,
        params={"root_path": str(lib)},
    ).json()["tracks"]
    assert len(tracks) == 3

    return client, headers, lib, tracks


def test_duplicate_playlist_conflict_and_cancelled_replacement(api_env) -> None:
    client, headers, lib, tracks = api_env
    first_two = [tracks[0]["track_id"], tracks[1]["track_id"]]

    p1 = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "Roadtrip", "track_ids": first_two, "target_count": 2},
    ).json()
    assert p1["existing_playlist"] is False
    assert p1["operation_type"] == "create_playlist"

    c1 = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p1["proposal_id"],
            "root_path": str(lib),
            "name": "Roadtrip",
            "track_ids": first_two,
            "approved": True,
        },
    )
    assert c1.status_code == 200
    m3u8_path = lib / "Playlists" / "Roadtrip.m3u8"
    original_content = m3u8_path.read_text(encoding="utf-8")

    # Preview again with same name -> conflict detected
    new_two = [tracks[1]["track_id"], tracks[2]["track_id"]]
    p2 = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "Roadtrip", "track_ids": new_two, "target_count": 2},
    ).json()
    assert p2["existing_playlist"] is True
    assert p2["operation_type"] == "replace_playlist"

    # Attempt execution without allow_replace=True -> blocked with 409 and original preserved
    blocked = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p2["proposal_id"],
            "root_path": str(lib),
            "name": "Roadtrip",
            "track_ids": new_two,
            "approved": True,
            "allow_replace": False,
        },
    )
    assert blocked.status_code == 409
    assert m3u8_path.read_text(encoding="utf-8") == original_content

    # Cancel/reject replacement proposal
    rej = client.post(f"/api/playlists/proposals/{p2['proposal_id']}/reject", headers=headers)
    assert rej.status_code == 200
    assert m3u8_path.read_text(encoding="utf-8") == original_content


def test_explicitly_approved_replacement(api_env) -> None:
    client, headers, lib, tracks = api_env
    first_two = [tracks[0]["track_id"], tracks[1]["track_id"]]
    p1 = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "Evening", "track_ids": first_two, "target_count": 2},
    ).json()
    assert (
        client.post(
            "/api/playlists",
            headers=headers,
            json={
                "proposal_id": p1["proposal_id"],
                "root_path": str(lib),
                "name": "Evening",
                "track_ids": first_two,
                "approved": True,
            },
        ).status_code
        == 200
    )

    replacement_ids = [tracks[2]["track_id"]]
    p2 = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "Evening", "track_ids": replacement_ids, "target_count": 1},
    ).json()
    assert p2["existing_playlist"] is True

    rep = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p2["proposal_id"],
            "root_path": str(lib),
            "name": "Evening",
            "track_ids": replacement_ids,
            "approved": True,
            "allow_replace": True,
        },
    )
    assert rep.status_code == 200
    content = (lib / "Playlists" / "Evening.m3u8").read_text(encoding="utf-8")
    assert "Track 3.wav" in content
    assert "Track 1.wav" not in content


def test_original_playlist_preserved_on_atomic_write_failure(tmp_path: Path, monkeypatch) -> None:
    lib = tmp_path / "AtomicLib"
    _write_wav(lib / "A.wav")
    _write_wav(lib / "B.wav")
    track_a = {"track_id": "id_a", "rel_path": "A.wav", "artist": "Art", "title": "A", "duration_sec": 1}
    track_b = {"track_id": "id_b", "rel_path": "B.wav", "artist": "Art", "title": "B", "duration_sec": 1}

    dest = write_m3u8_playlist(lib, "SafeList", [track_a], allow_replace=False)
    original = dest.read_text(encoding="utf-8")

    def _boom(_src, _dst):
        raise OSError("Simulated disk failure during os.replace")

    monkeypatch.setattr(os, "replace", _boom)
    with pytest.raises(OSError, match="Simulated disk failure"):
        write_m3u8_playlist(lib, "SafeList", [track_b], allow_replace=True)

    assert dest.read_text(encoding="utf-8") == original
    leftover_tmps = list((lib / "Playlists").glob("*.tmp"))
    assert leftover_tmps == []


def test_proposal_validation_invalid_rejected_replayed_and_mismatched(api_env) -> None:
    client, headers, lib, tracks = api_env
    ids = [tracks[0]["track_id"], tracks[1]["track_id"]]

    # 1. Invalid proposal ID
    bad_id = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": "does-not-exist",
            "root_path": str(lib),
            "name": "Mix",
            "track_ids": ids,
            "approved": True,
        },
    )
    assert bad_id.status_code == 404

    # 2. Rejected proposal cannot be executed
    p_rej = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "Mix", "track_ids": ids, "target_count": 2},
    ).json()
    assert client.post(f"/api/playlists/proposals/{p_rej['proposal_id']}/reject", headers=headers).status_code == 200
    exec_rej = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p_rej["proposal_id"],
            "root_path": str(lib),
            "name": "Mix",
            "track_ids": ids,
            "approved": True,
        },
    )
    assert exec_rej.status_code == 409

    # 3. Changed song selection after preview -> 409
    p_valid = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "Mix", "track_ids": ids, "target_count": 2},
    ).json()
    changed_tracks = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p_valid["proposal_id"],
            "root_path": str(lib),
            "name": "Mix",
            "track_ids": [tracks[0]["track_id"], tracks[2]["track_id"]],
            "approved": True,
        },
    )
    assert changed_tracks.status_code == 409

    # 4. Changed playlist name after preview -> 409
    changed_name = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p_valid["proposal_id"],
            "root_path": str(lib),
            "name": "Different Mix",
            "track_ids": ids,
            "approved": True,
        },
    )
    assert changed_name.status_code == 409

    # 5. Execute valid proposal once -> 200, then replay -> 409
    first_exec = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p_valid["proposal_id"],
            "root_path": str(lib),
            "name": "Mix",
            "track_ids": ids,
            "approved": True,
        },
    )
    assert first_exec.status_code == 200

    replay = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p_valid["proposal_id"],
            "root_path": str(lib),
            "name": "Mix",
            "track_ids": ids,
            "approved": True,
            "allow_replace": True,
        },
    )
    assert replay.status_code == 409


def test_missing_tracks_between_preview_and_execution(api_env) -> None:
    client, headers, lib, tracks = api_env
    ids = [tracks[0]["track_id"], tracks[1]["track_id"]]

    p = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "Vanished", "track_ids": ids, "target_count": 2},
    ).json()

    # Delete one track from disk before execution
    missing_file = lib / tracks[1]["rel_path"]
    missing_file.unlink()

    res = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p["proposal_id"],
            "root_path": str(lib),
            "name": "Vanished",
            "track_ids": ids,
            "approved": True,
        },
    )
    assert res.status_code == 409
    assert not (lib / "Playlists" / "Vanished.m3u8").exists()


def test_invalid_destination_and_unauthorized_root(api_env, tmp_path: Path) -> None:
    client, headers, lib, tracks = api_env
    ids = [tracks[0]["track_id"]]

    # Invalid playlist destination name
    bad_preview = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "../escape", "track_ids": ids, "target_count": 1},
    )
    assert bad_preview.status_code == 400

    # Unauthorized library root (never scanned/authorized)
    unauth_root = tmp_path / "UnauthorizedRoot"
    unauth_root.mkdir()
    res = client.get("/api/playlists", headers=headers, params={"root_path": str(unauth_root)})
    assert res.status_code == 404


def test_playlists_dir_outside_authorized_root_blocked(tmp_path: Path, monkeypatch) -> None:
    lib = tmp_path / "LibRoot"
    lib.mkdir()
    outside = tmp_path / "OutsidePlaylists"
    outside.mkdir()
    (lib / "Playlists").mkdir()

    orig_resolve = Path.resolve

    def _fake_resolve(self: Path, strict: bool = False) -> Path:
        if self.name == "Playlists" and self.parent == lib.resolve():
            return outside
        return orig_resolve(self, strict=strict)

    monkeypatch.setattr(Path, "resolve", _fake_resolve)
    with pytest.raises(ValueError, match="escapes authorized library root"):
        resolve_safe_playlist_destination(lib, "Test")


def test_stale_playlist_replacement_rejected_when_file_changes_after_preview(api_env) -> None:
    client, headers, lib, tracks = api_env
    first = [tracks[0]["track_id"]]
    second = [tracks[1]["track_id"]]

    p1 = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "StaleCheck", "track_ids": first, "target_count": 1},
    ).json()
    assert (
        client.post(
            "/api/playlists",
            headers=headers,
            json={
                "proposal_id": p1["proposal_id"],
                "root_path": str(lib),
                "name": "StaleCheck",
                "track_ids": first,
                "approved": True,
            },
        ).status_code
        == 200
    )

    # Preview replacement
    p2 = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "StaleCheck", "track_ids": second, "target_count": 1},
    ).json()
    assert p2["existing_playlist"] is True

    # External edit to the playlist file on disk before approval execution
    playlist_file = lib / "Playlists" / "StaleCheck.m3u8"
    newer_content = "#EXTM3U\n#EXTINF:1,External - Newer\n../Artist A/Track 3.wav\n"
    playlist_file.write_text(newer_content, encoding="utf-8")

    # Execution must fail with 409, preserve the newer file, and invalidate the proposal
    res = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p2["proposal_id"],
            "root_path": str(lib),
            "name": "StaleCheck",
            "track_ids": second,
            "approved": True,
            "allow_replace": True,
        },
    )
    assert res.status_code == 409
    assert playlist_file.read_text(encoding="utf-8") == newer_content

    # Retrying the invalidated proposal must also fail with 409
    retry = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p2["proposal_id"],
            "root_path": str(lib),
            "name": "StaleCheck",
            "track_ids": second,
            "approved": True,
            "allow_replace": True,
        },
    )
    assert retry.status_code == 409


def test_create_proposal_cannot_be_converted_to_replacement(api_env) -> None:
    client, headers, lib, tracks = api_env
    ids = [tracks[0]["track_id"]]

    # Preview while playlist does NOT exist -> operation_type == "create_playlist"
    p = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={"root_path": str(lib), "name": "RaceList", "track_ids": ids, "target_count": 1},
    ).json()
    assert p["operation_type"] == "create_playlist"

    # File appears on disk after preview
    playlists_dir = lib / "Playlists"
    playlists_dir.mkdir(parents=True, exist_ok=True)
    existing = playlists_dir / "RaceList.m3u8"
    existing.write_text("#EXTM3U\n", encoding="utf-8")

    # Attempting to convert create_playlist into replacement via allow_replace=True must fail with 409
    res = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p["proposal_id"],
            "root_path": str(lib),
            "name": "RaceList",
            "track_ids": ids,
            "approved": True,
            "allow_replace": True,
        },
    )
    assert res.status_code == 409
    assert existing.read_text(encoding="utf-8") == "#EXTM3U\n"
