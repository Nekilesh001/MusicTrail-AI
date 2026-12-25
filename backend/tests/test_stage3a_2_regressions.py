"""Stage 3A.2 regression tests: LangGraph loop, playback ack, memory, JSON recovery, mood."""

from __future__ import annotations

import json
import wave
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from mutagen.id3 import TALB, TIT2, TPE1
from mutagen.wave import WAVE

from app.agent_runner import run_agent_command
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


def _setup_env(tmp_path: Path):
    lib = tmp_path / "Lib"
    _write_tagged_wav(lib / "AM" / "505.wav", "505", "Arctic Monkeys", "Favourite Worst Nightmare")
    _write_tagged_wav(lib / "Adele" / "Strangers By Nature.wav", "Strangers By Nature", "Adele", "30")
    _write_tagged_wav(lib / "Night" / "Midnight Drive.wav", "Midnight Drive", "Chill Artist", "Late Night Drive")

    db_path = tmp_path / "state.db"
    token = "s3a2-tok"
    app = create_app(Settings(host="127.0.0.1", port=0, auth_token=token, db_path=db_path))
    client = TestClient(app)
    headers = {"X-Auth-Token": token}
    assert client.post("/api/library/scan", headers=headers, json={"root_path": str(lib)}).status_code == 200
    return client, headers, lib, db_path


def test_playback_ack_repeated_failed_paused_and_stale(tmp_path: Path, monkeypatch) -> None:
    client, headers, lib, _ = _setup_env(tmp_path)

    decisions = [
        {
            "user_intent": "Find Adele",
            "selected_action": "search_local_tracks",
            "parameters": {"artist": "Adele"},
            "goal_description": "Find Adele songs",
            "target_count": None,
            "explanation": "Searching for Adele.",
        },
        {
            "user_intent": "Play first",
            "selected_action": "play_track",
            "parameters": {"index": 1},
            "goal_description": "Play Strangers By Nature",
            "target_count": None,
            "explanation": "Starting playback.",
        },
        {
            "user_intent": "Play first again",
            "selected_action": "play_track",
            "parameters": {"index": 1},
            "goal_description": "Play Strangers By Nature again",
            "target_count": None,
            "explanation": "Starting playback.",
        },
        {
            "user_intent": "Pause",
            "selected_action": "pause_playback",
            "parameters": {},
            "goal_description": "Pause playback",
            "target_count": None,
            "explanation": "Pausing.",
        },
    ]
    idx = {"i": 0}
    mock_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                json={"choices": [{"message": {"content": json.dumps(decisions[idx.__setitem__("i", idx["i"] + 1) or idx["i"] - 1])}}]},
            )
        )
    )
    monkeypatch.setattr(
        "app.main.create_provider",
        lambda **_kw: GroqProvider(api_key="k", model="m", http_client=mock_http),
    )

    tid = "pb-thread"
    assert client.post("/api/agent/run", headers=headers, json={"command": "Find Adele", "root_path": str(lib), "thread_id": tid}).status_code == 200

    # Play #1 -> false success prevented before ack
    p1 = client.post("/api/agent/run", headers=headers, json={"command": "Play the first one", "root_path": str(lib), "thread_id": tid}).json()
    assert p1["activity"]["goal_satisfied"] is False
    assert p1["activity"]["execution_status"] == "awaiting_playback_confirmation"
    req1 = p1["playback_command"]["request_id"]

    # Failed playback ack
    fail_ack = client.post(
        "/api/agent/playback-ack",
        headers=headers,
        json={"thread_id": tid, "request_id": req1, "status": "failed", "error": "Autoplay blocked"},
    ).json()
    assert fail_ack["goal_satisfied"] is False
    assert fail_ack["execution_status"] == "playback_failed"

    # Repeated play command generates new request_id and succeeds on ack
    p2 = client.post("/api/agent/run", headers=headers, json={"command": "Play the first one", "root_path": str(lib), "thread_id": tid}).json()
    req2 = p2["playback_command"]["request_id"]
    assert req2 != req1

    # Stale request_id rejected with 409
    stale = client.post("/api/agent/playback-ack", headers=headers, json={"thread_id": tid, "request_id": req1, "status": "playing"})
    assert stale.status_code == 409

    ok_ack = client.post("/api/agent/playback-ack", headers=headers, json={"thread_id": tid, "request_id": req2, "status": "playing"}).json()
    assert ok_ack["goal_satisfied"] is True

    # Pause command
    pause_res = client.post("/api/agent/run", headers=headers, json={"command": "Pause", "root_path": str(lib), "thread_id": tid}).json()
    pause_ack = client.post(
        "/api/agent/playback-ack",
        headers=headers,
        json={"thread_id": tid, "request_id": pause_res["playback_command"]["request_id"], "status": "paused"},
    ).json()
    assert pause_ack["goal_satisfied"] is True
    assert pause_ack["current_playback"]["state"] == "paused"


def test_repeated_artist_search_ordering_and_memory_retrieval(tmp_path: Path, monkeypatch) -> None:
    client, headers, lib, _ = _setup_env(tmp_path)
    decisions = [
        {"user_intent": "s1", "selected_action": "search_local_tracks", "parameters": {"artist": "Arctic Monkeys"}, "goal_description": "s1", "target_count": None, "explanation": "s1"},
        {"user_intent": "s2", "selected_action": "search_local_tracks", "parameters": {"artist": "Adele"}, "goal_description": "s2", "target_count": None, "explanation": "s2"},
        {"user_intent": "s3", "selected_action": "search_local_tracks", "parameters": {"artist": "Arctic Monkeys"}, "goal_description": "s3", "target_count": None, "explanation": "s3"},
        {"user_intent": "mem", "selected_action": "recall_memory", "parameters": {"topic": "last_artist"}, "goal_description": "recall", "target_count": None, "explanation": "recall"},
    ]
    idx = {"i": 0}
    mock_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(
                200,
                json={"choices": [{"message": {"content": json.dumps(decisions[idx.__setitem__("i", idx["i"] + 1) or idx["i"] - 1])}}]},
            )
        )
    )
    monkeypatch.setattr("app.main.create_provider", lambda **_kw: GroqProvider(api_key="k", model="m", http_client=mock_http))

    tid = "mem-thread"
    for cmd in ["Search Arctic Monkeys", "Search Adele", "Search Arctic Monkeys"]:
        assert client.post("/api/agent/run", headers=headers, json={"command": cmd, "root_path": str(lib), "thread_id": tid}).status_code == 200

    mem = client.post("/api/agent/run", headers=headers, json={"command": "What was the last artist I searched for?", "root_path": str(lib), "thread_id": tid}).json()
    assert "Arctic Monkeys" in mem["assistant_message"]
    assert mem["activity"]["goal_satisfied"] is True


def test_insufficient_results_reports_exact_counts_and_options(tmp_path: Path, monkeypatch) -> None:
    client, headers, lib, _ = _setup_env(tmp_path)
    dec = {
        "user_intent": "Find 10 Arctic Monkeys songs",
        "selected_action": "search_local_tracks",
        "parameters": {"artist": "Arctic Monkeys"},
        "goal_description": "Find 10 songs by Arctic Monkeys",
        "target_count": 10,
        "explanation": "Searching.",
    }
    mock_http = httpx.Client(
        transport=httpx.MockTransport(
            lambda _r: httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(dec)}}]})
        )
    )
    monkeypatch.setattr("app.main.create_provider", lambda **_kw: GroqProvider(api_key="k", model="m", http_client=mock_http))

    res = client.post("/api/agent/run", headers=headers, json={"command": "Find me 10 songs by Arctic Monkeys.", "root_path": str(lib)}).json()
    assert res["activity"]["requested_count"] == 10
    assert res["activity"]["matched_count"] == 1
    assert res["activity"]["remaining_count"] == 9
    assert res["activity"]["goal_satisfied"] is False
    assert res["activity"]["execution_status"] == "insufficient_results"
    assert len(res["clarification_options"]) >= 2


def test_json_error_recovery_provider_400_and_malformed_json() -> None:
    # 1. Provider returns 400 Failed to validate JSON on attempt 1, succeeds on attempt 2 without response_format
    calls = {"n": 0}

    def _handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        body = json.loads(req.content.decode("utf-8"))
        if calls["n"] == 1:
            assert "response_format" in body
            return httpx.Response(400, json={"error": {"message": "Failed to validate JSON", "code": "json_validate_failed"}})
        assert "response_format" not in body
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "user_intent": "recall",
                                    "selected_action": "recall_memory",
                                    "parameters": {"topic": "last_artist"},
                                    "goal_description": "recall",
                                    "target_count": None,
                                    "explanation": "Recalling.",
                                }
                            )
                        }
                    }
                ]
            },
        )

    provider = GroqProvider(api_key="k", model="m", http_client=httpx.Client(transport=httpx.MockTransport(_handler)))
    dec, attempts = provider.decide_action_with_recovery("What was the last artist?", max_attempts=2)
    assert attempts == 2
    assert dec.selected_action == "recall_memory"

    # 2. Malformed JSON on attempt 1, valid JSON on attempt 2
    calls2 = {"n": 0}

    def _handler2(_req: httpx.Request) -> httpx.Response:
        calls2["n"] += 1
        content = "{bad json" if calls2["n"] == 1 else json.dumps(
            {
                "user_intent": "list",
                "selected_action": "list_playlists",
                "parameters": {},
                "goal_description": "list",
                "target_count": None,
                "explanation": "Listing.",
            }
        )
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    provider2 = GroqProvider(api_key="k", model="m", http_client=httpx.Client(transport=httpx.MockTransport(_handler2)))
    dec2, attempts2 = provider2.decide_action_with_recovery("List playlists", max_attempts=2)
    assert attempts2 == 2
    assert dec2.selected_action == "list_playlists"


def test_mood_multi_iteration_and_unknown_track_id_filtering(tmp_path: Path, monkeypatch) -> None:
    client, headers, lib, _ = _setup_env(tmp_path)
    tracks = client.get("/api/library/tracks", headers=headers, params={"root_path": str(lib)}).json()["tracks"]
    real_id = tracks[-1]["track_id"]

    # Iteration 1: search_local_tracks with mood='relaxing' -> 0 literal matches -> fetches candidate batch
    # Iteration 2: select_ranked_tracks with 1 real track_id and 1 hallucinated track_id -> filters unknown!
    calls = {"n": 0}

    def _mood_handler(req: httpx.Request) -> httpx.Response:
        calls["n"] += 1
        if calls["n"] == 1:
            payload = {
                "user_intent": "Relaxing drive songs",
                "selected_action": "search_local_tracks",
                "parameters": {"mood": "relaxing", "language": "English"},
                "goal_description": "Find relaxing English songs",
                "target_count": 5,
                "explanation": "Searching.",
            }
        else:
            payload = {
                "user_intent": "Rank candidates",
                "selected_action": "select_ranked_tracks",
                "parameters": {
                    "track_ids": [real_id, "hallucinated_fake_id_999"],
                    "inferred_mood": "relaxing",
                },
                "goal_description": "Select relaxing tracks",
                "target_count": 5,
                "explanation": "Selected relaxing tracks.",
            }
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(payload)}}]})

    mock_http = httpx.Client(transport=httpx.MockTransport(_mood_handler))
    monkeypatch.setattr("app.main.create_provider", lambda **_kw: GroqProvider(api_key="k", model="m", http_client=mock_http))

    res = client.post("/api/agent/run", headers=headers, json={"command": "Find five relaxing English songs", "root_path": str(lib)}).json()
    assert res["activity"]["iterations"] == 2
    assert len(res["tracks"]) == 1
    assert res["tracks"][0]["track_id"] == real_id
    assert "inferred mood" in res["assistant_message"].lower()


def test_agent_cancellation(tmp_path: Path) -> None:
    _, _, lib, db_path = _setup_env(tmp_path)
    provider = GroqProvider(api_key="k", model="m")
    res = run_agent_command(
        db_path=db_path,
        provider=provider,
        command="Find songs",
        root_path=str(lib),
        cancelled=True,
    )
    assert res["activity"]["execution_status"] == "cancelled"
    assert res["activity"]["iterations"] == 0
