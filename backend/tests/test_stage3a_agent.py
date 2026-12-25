"""Stage 3A tests: actual tool execution, working memory, and contextual follow-ups."""

from __future__ import annotations

import json
import wave
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from mutagen.id3 import TALB, TIT2, TPE1
from mutagen.wave import WAVE

from app.config import Settings
from app.llm.groq_provider import GroqProvider
from app.main import create_app


def _write_tagged_wav(path: Path, title: str, artist: str, album: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(16000)
        wf.writeframes(b"\x00\x00" * 400)
    wav = WAVE(str(path))
    wav.add_tags()
    assert wav.tags is not None
    wav.tags.add(TIT2(encoding=3, text=title))
    wav.tags.add(TPE1(encoding=3, text=artist))
    wav.tags.add(TALB(encoding=3, text=album))
    wav.save()


@pytest.fixture(autouse=True)
def _isolate_dotenv(monkeypatch) -> None:
    monkeypatch.setattr("app.llm.provider_factory.load_local_dotenv", lambda *_a, **_kw: None)


def test_stage3a_search_play_selection_and_memory_persistence(tmp_path: Path, monkeypatch) -> None:
    lib = tmp_path / "MusicLib"
    _write_tagged_wav(lib / "AM" / "Do I Wanna Know.wav", "Do I Wanna Know?", "Arctic Monkeys", "AM")
    _write_tagged_wav(lib / "AM" / "R U Mine.wav", "R U Mine?", "Arctic Monkeys", "AM")
    _write_tagged_wav(lib / "AM" / "Arabella.wav", "Arabella", "Arctic Monkeys", "AM")
    _write_tagged_wav(lib / "Other" / "Other.wav", "Other Song", "Another Band", "Other")

    db_path = tmp_path / "state.db"
    token = "stage3a-token"
    settings = Settings(host="127.0.0.1", port=0, auth_token=token, db_path=db_path)
    app = create_app(settings)
    client = TestClient(app)
    headers = {"X-Auth-Token": token}

    assert client.post("/api/library/scan", headers=headers, json={"root_path": str(lib)}).status_code == 200

    # Sequence of mocked LLM decisions simulating real Groq responses
    decisions = [
        # 1. "Find me Artic monkey songs" -> search_local_tracks
        {
            "user_intent": "Find songs by Arctic Monkeys",
            "selected_action": "search_local_tracks",
            "parameters": {"artist": "Arctic Monkeys"},
            "goal_description": "Find Arctic Monkeys songs in local library",
            "target_count": None,
            "explanation": "Searching your library for Arctic Monkeys.",
        },
        # 2. "Play the first one." -> play_track(index=1)
        {
            "user_intent": "Play the first search result",
            "selected_action": "play_track",
            "parameters": {"index": 1},
            "goal_description": "Play the first song from the search results",
            "target_count": None,
            "explanation": "Playing the first track.",
        },
        # 3. "Add these songs to my playlist." -> update_selection(add_all)
        {
            "user_intent": "Add all found songs to selection",
            "selected_action": "update_selection",
            "parameters": {"mode": "add_all", "indices": []},
            "goal_description": "Add found songs to playlist selection",
            "target_count": None,
            "explanation": "Adding those songs to your selection.",
        },
        # 4. "Remove the second song from the selection." -> update_selection(remove_indices=[2])
        {
            "user_intent": "Remove second song from selection",
            "selected_action": "update_selection",
            "parameters": {"mode": "remove_indices", "indices": [2]},
            "goal_description": "Remove the second song from selection",
            "target_count": None,
            "explanation": "Removing the second song.",
        },
        # 5. "Create a playlist named Arctic Mix." -> create_playlist (proposes, does NOT write)
        {
            "user_intent": "Create playlist Arctic Mix",
            "selected_action": "create_playlist",
            "parameters": {"playlist_name": "Arctic Mix"},
            "goal_description": "Create playlist Arctic Mix",
            "target_count": 2,
            "explanation": "Preparing Arctic Mix for your approval.",
        },
        # 6. "Find five more like these." -> find_similar_music (planned, honest)
        {
            "user_intent": "Find similar songs",
            "selected_action": "find_similar_music",
            "parameters": {"artist": "Arctic Monkeys"},
            "goal_description": "Find 5 similar songs",
            "target_count": 5,
            "explanation": "Online similarity discovery is planned for Stage 4.",
        },
    ]
    idx = {"i": 0}

    def _next_resp(_req):
        payload = decisions[idx["i"]]
        idx["i"] += 1
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})

    mock_http = httpx.Client(transport=httpx.MockTransport(_next_resp))
    monkeypatch.setattr(
        "app.main.create_provider",
        lambda **_kw: GroqProvider(api_key="k", model="openai/gpt-oss-20b", http_client=mock_http),
    )

    thread_id = "user-thread-1"

    # Turn 1: Search
    r1 = client.post(
        "/api/agent/run",
        headers=headers,
        json={"command": "Find me Artic monkey songs", "root_path": str(lib), "thread_id": thread_id},
    )
    assert r1.status_code == 200
    d1 = r1.json()
    assert len(d1["tracks"]) == 3
    assert all(t["artist"] == "Arctic Monkeys" for t in d1["tracks"])
    assert d1["activity"]["selected_action"] == "search_local_tracks"
    assert d1["activity"]["goal_satisfied"] is True

    # Turn 2: Play first one -> must await playback confirmation (goal_satisfied=False until ack)
    r2 = client.post(
        "/api/agent/run",
        headers=headers,
        json={"command": "Play the first one.", "root_path": str(lib), "thread_id": thread_id},
    )
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["playback_command"] is not None
    assert d2["playback_command"]["track"]["track_id"] == d1["tracks"][0]["track_id"]
    assert d2["activity"]["execution_status"] == "awaiting_playback_confirmation"
    assert d2["activity"]["goal_satisfied"] is False

    # Confirm playback via /api/agent/playback-ack
    ack = client.post(
        "/api/agent/playback-ack",
        headers=headers,
        json={
            "thread_id": thread_id,
            "request_id": d2["playback_command"]["request_id"],
            "status": "playing",
            "track": d2["playback_command"]["track"],
        },
    )
    assert ack.status_code == 200
    assert ack.json()["goal_satisfied"] is True

    # Turn 3: Add all to selection
    r3 = client.post(
        "/api/agent/run",
        headers=headers,
        json={"command": "Add these songs to my playlist.", "root_path": str(lib), "thread_id": thread_id},
    )
    assert r3.status_code == 200
    assert len(r3.json()["selected_track_ids"]) == 3

    # Turn 4: Remove second song
    r4 = client.post(
        "/api/agent/run",
        headers=headers,
        json={"command": "Remove the second song from the selection.", "root_path": str(lib), "thread_id": thread_id},
    )
    assert r4.status_code == 200
    assert len(r4.json()["selected_track_ids"]) == 2

    # Turn 5 (after simulated backend restart!): Create playlist uses persisted working memory
    restarted_client = TestClient(create_app(settings))
    r5 = restarted_client.post(
        "/api/agent/run",
        headers=headers,
        json={"command": "Create a playlist named Arctic Mix.", "root_path": str(lib), "thread_id": thread_id},
    )
    assert r5.status_code == 200
    d5 = r5.json()
    assert d5["playlist_proposal_request"]["name"] == "Arctic Mix"
    assert len(d5["playlist_proposal_request"]["track_ids"]) == 2
    assert not (lib / "Playlists" / "Arctic Mix.m3u8").exists()

    # Turn 6: Unavailable online feature explained honestly
    r6 = restarted_client.post(
        "/api/agent/run",
        headers=headers,
        json={"command": "Find five more like these.", "root_path": str(lib), "thread_id": thread_id},
    )
    assert r6.status_code == 200
    assert r6.json()["activity"]["execution_status"] == "planned_not_implemented"
