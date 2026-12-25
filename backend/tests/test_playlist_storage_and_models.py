"""Regression tests for playlist storage modes (reference & physical folder) and model discovery."""

from __future__ import annotations

import hashlib
import json
import shutil
import wave
from collections import namedtuple
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.groq_provider import GroqProvider
from app.main import create_app


def _write_wav(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 800)


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(autouse=True)
def _isolate_dotenv(monkeypatch) -> None:
    monkeypatch.setattr("app.llm.provider_factory.load_local_dotenv", lambda *_a, **_kw: None)


@pytest.fixture()
def storage_env(tmp_path: Path):
    lib = tmp_path / "MusicRoot"
    _write_wav(lib / "Album A" / "முதல் மழை.wav")
    _write_wav(lib / "Album A" / "Track.wav")
    _write_wav(lib / "Album B" / "Track.wav")  # Duplicate filename in another subfolder

    db_path = tmp_path / "state" / "musictrail.db"
    token = "storage-token"
    settings = Settings(host="127.0.0.1", port=0, auth_token=token, db_path=db_path)
    app = create_app(settings)
    client = TestClient(app)
    headers = {"X-Auth-Token": token}

    scan = client.post("/api/library/scan", headers=headers, json={"root_path": str(lib)})
    assert scan.status_code == 200
    tracks = client.get("/api/library/tracks", headers=headers, params={"root_path": str(lib)}).json()["tracks"]
    assert len(tracks) == 3

    return client, headers, lib, tracks, settings


def test_physical_folder_creation_unicode_duplicate_filenames_and_rescan_exclusion(storage_env) -> None:
    client, headers, lib, tracks, settings = storage_env
    ids = [t["track_id"] for t in tracks]
    source_hashes = {t["rel_path"]: _sha256(lib / t["rel_path"]) for t in tracks}

    # Preview in physical_folder mode
    prev = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={
            "root_path": str(lib),
            "name": "Tamil Mix",
            "track_ids": ids,
            "target_count": 3,
            "storage_mode": "physical_folder",
            "include_m3u8": True,
        },
    )
    assert prev.status_code == 200
    p_data = prev.json()
    assert p_data["storage_mode"] == "physical_folder"
    assert p_data["estimated_bytes"] > 0
    assert p_data["target_rel_path"] == "Playlists/Tamil Mix/"

    # Approve and copy
    create = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": p_data["proposal_id"],
            "root_path": str(lib),
            "name": "Tamil Mix",
            "track_ids": ids,
            "storage_mode": "physical_folder",
            "include_m3u8": True,
            "approved": True,
        },
    )
    assert create.status_code == 200, create.text
    folder = lib / "Playlists" / "Tamil Mix"
    assert folder.is_dir()
    assert (folder / "முதல் மழை.wav").is_file()
    assert (folder / "Track.wav").is_file()
    assert (folder / "Track (2).wav").is_file()  # Duplicate filename handled safely!
    m3u8 = folder / "Tamil Mix.m3u8"
    assert m3u8.is_file()
    m3u8_text = m3u8.read_text(encoding="utf-8")
    assert "Track (2).wav" in m3u8_text

    # Original source files preserved unchanged
    for rel, expected_hash in source_hashes.items():
        assert _sha256(lib / rel) == expected_hash

    # Rescanning library must exclude Playlists/ so no duplicate tracks are indexed
    rescan = client.post("/api/library/scan", headers=headers, json={"root_path": str(lib)})
    assert rescan.status_code == 200
    assert rescan.json()["tracks_indexed"] == 3

    # Also create a reference playlist and verify both formats persist after restart
    prev_ref = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={
            "root_path": str(lib),
            "name": "Ref Only",
            "track_ids": [ids[0]],
            "target_count": 1,
            "storage_mode": "reference",
        },
    ).json()
    assert (
        client.post(
            "/api/playlists",
            headers=headers,
            json={
                "proposal_id": prev_ref["proposal_id"],
                "root_path": str(lib),
                "name": "Ref Only",
                "track_ids": [ids[0]],
                "storage_mode": "reference",
                "approved": True,
            },
        ).status_code
        == 200
    )

    restarted_client = TestClient(create_app(settings))
    listed = restarted_client.get("/api/playlists", headers=headers, params={"root_path": str(lib)}).json()["playlists"]
    names = {p["name"] for p in listed}
    assert {"Tamil Mix", "Ref Only"} <= names

    detail_phys = restarted_client.get("/api/playlists/Tamil Mix", headers=headers, params={"root_path": str(lib)}).json()
    assert detail_phys["storage_mode"] == "physical_folder"
    assert detail_phys["valid_entries"] == 3

    detail_ref = restarted_client.get("/api/playlists/Ref Only", headers=headers, params={"root_path": str(lib)}).json()
    assert detail_ref["storage_mode"] == "reference"
    assert detail_ref["valid_entries"] == 1


def test_storage_mode_approval_mismatch_and_cancelled_copy(storage_env) -> None:
    client, headers, lib, tracks, _ = storage_env
    ids = [tracks[0]["track_id"]]

    prev = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={
            "root_path": str(lib),
            "name": "Mismatch",
            "track_ids": ids,
            "target_count": 1,
            "storage_mode": "reference",
        },
    ).json()

    # Attempt to execute as physical_folder when previewed as reference -> 409
    mismatch = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": prev["proposal_id"],
            "root_path": str(lib),
            "name": "Mismatch",
            "track_ids": ids,
            "storage_mode": "physical_folder",
            "approved": True,
        },
    )
    assert mismatch.status_code == 409
    assert not (lib / "Playlists" / "Mismatch").exists()

    # Cancelled copy operation writes nothing
    prev2 = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={
            "root_path": str(lib),
            "name": "CancelledCopy",
            "track_ids": ids,
            "target_count": 1,
            "storage_mode": "physical_folder",
        },
    ).json()
    assert client.post(f"/api/playlists/proposals/{prev2['proposal_id']}/reject", headers=headers).status_code == 200
    assert not (lib / "Playlists" / "CancelledCopy").exists()


def test_insufficient_disk_space_and_partial_copy_rollback(storage_env, monkeypatch) -> None:
    client, headers, lib, tracks, _ = storage_env
    ids = [t["track_id"] for t in tracks]

    # 1. Insufficient disk space -> HTTP 507, nothing created
    prev = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={
            "root_path": str(lib),
            "name": "NoSpace",
            "track_ids": ids,
            "target_count": 3,
            "storage_mode": "physical_folder",
        },
    ).json()

    DiskUsage = namedtuple("DiskUsage", ["total", "used", "free"])
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: DiskUsage(10_000, 9_900, 100))
    no_space = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": prev["proposal_id"],
            "root_path": str(lib),
            "name": "NoSpace",
            "track_ids": ids,
            "storage_mode": "physical_folder",
            "approved": True,
        },
    )
    assert no_space.status_code == 507
    assert not (lib / "Playlists" / "NoSpace").exists()
    monkeypatch.undo()

    # 2. Partial copy failure rolls back incomplete staging folder cleanly
    prev2 = client.post(
        "/api/playlists/preview",
        headers=headers,
        json={
            "root_path": str(lib),
            "name": "PartialFail",
            "track_ids": ids,
            "target_count": 3,
            "storage_mode": "physical_folder",
        },
    ).json()

    orig_copy2 = shutil.copy2
    call_count = 0

    def _fail_second_copy(src, dst, *args, **kwargs):
        nonlocal call_count
        call_count += 1
        if call_count == 2:
            raise OSError("Simulated I/O error mid-copy")
        return orig_copy2(src, dst, *args, **kwargs)

    monkeypatch.setattr(shutil, "copy2", _fail_second_copy)
    failed = client.post(
        "/api/playlists",
        headers=headers,
        json={
            "proposal_id": prev2["proposal_id"],
            "root_path": str(lib),
            "name": "PartialFail",
            "track_ids": ids,
            "storage_mode": "physical_folder",
            "approved": True,
        },
    )
    assert failed.status_code == 400
    assert not (lib / "Playlists" / "PartialFail").exists()
    # No leftover staging directories
    assert list((lib / "Playlists").glob("*.staging")) == []


def test_dynamic_model_discovery_preferences_and_errors(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "state.db"
    token = "models-token"
    app = create_app(Settings(host="127.0.0.1", port=0, auth_token=token, db_path=db_path))
    client = TestClient(app)
    headers = {"X-Auth-Token": token}

    models_payload = {
        "data": [
            {"id": "whisper-large-v3", "owned_by": "OpenAI"},
            {"id": "openai/gpt-oss-20b", "owned_by": "OpenAI"},
            {"id": "llama-3.1-8b-instant", "owned_by": "Meta"},
        ]
    }
    mock_http = httpx.Client(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json=models_payload))
    )
    monkeypatch.setattr(
        "app.main.create_provider_for_discovery",
        lambda **_kw: GroqProvider(api_key="gsk_secret_do_not_leak", model="", http_client=mock_http),
    )

    res = client.get("/api/llm/models", headers=headers, params={"provider": "groq"})
    assert res.status_code == 200
    data = res.json()
    assert data["provider"] == "groq"
    assert "gsk_secret_do_not_leak" not in res.text
    by_id = {m["id"]: m for m in data["models"]}
    assert by_id["openai/gpt-oss-20b"]["is_chat_candidate"] is True
    assert by_id["whisper-large-v3"]["is_chat_candidate"] is False

    # Save preferences and verify /api/llm/status reflects saved model
    save = client.post(
        "/api/llm/preferences",
        headers=headers,
        json={"provider": "groq", "model": "openai/gpt-oss-20b"},
    )
    assert save.status_code == 200
    status = client.get("/api/llm/status", headers=headers).json()
    assert status["active_provider"] == "groq"
    assert status["active_model"] == "openai/gpt-oss-20b"

    # Rate limit during model discovery -> 429 with Retry-After
    rl_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(429, headers={"Retry-After": "9"}, json={"error": {"message": "slow down"}})
        )
    )
    monkeypatch.setattr(
        "app.main.create_provider_for_discovery",
        lambda **_kw: GroqProvider(api_key="k", model="", http_client=rl_http),
    )
    rl_res = client.get("/api/llm/models", headers=headers, params={"provider": "groq"})
    assert rl_res.status_code == 429
    assert rl_res.headers.get("retry-after") == "9"

    # Unavailable provider (missing API key) -> 400
    from app.llm.provider_factory import create_provider_for_discovery as real_discovery

    monkeypatch.setattr("app.main.create_provider_for_discovery", real_discovery)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    unavail = client.get("/api/llm/models", headers=headers, params={"provider": "groq"})
    assert unavail.status_code == 400
