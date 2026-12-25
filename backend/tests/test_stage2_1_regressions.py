"""Stage 2.1 regression tests for strict action parameter schemas and provider config."""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.base import parse_structured_decision
from app.llm.groq_provider import GroqProvider
from app.llm.provider_factory import create_provider, get_llm_status
from app.llm.schemas import LLMConfigError, LLMResponseError
from app.main import create_app


@pytest.fixture(autouse=True)
def _isolate_from_local_dotenv(monkeypatch) -> None:
    """Keep mocked regression tests isolated from any developer .env file on disk."""
    monkeypatch.setattr("app.llm.provider_factory.load_local_dotenv", lambda *_a, **_kw: None)


@pytest.mark.parametrize(
    "payload",
    [
        # 1. list_playlists accepts no unexpected parameters
        {
            "user_intent": "List playlists",
            "selected_action": "list_playlists",
            "parameters": {"unexpected": "value"},
            "goal_description": "List saved playlists",
            "target_count": None,
            "explanation": "Listing playlists.",
        },
        # 2. search_local_tracks rejects integer artist
        {
            "user_intent": "Search tracks",
            "selected_action": "search_local_tracks",
            "parameters": {"artist": 123},
            "goal_description": "Search tracks",
            "target_count": 5,
            "explanation": "Searching.",
        },
        # 2b. search_local_tracks rejects nested object or whitespace-only string
        {
            "user_intent": "Search tracks",
            "selected_action": "search_local_tracks",
            "parameters": {"query": {"nested": "bad"}},
            "goal_description": "Search tracks",
            "target_count": 5,
            "explanation": "Searching.",
        },
        {
            "user_intent": "Search tracks",
            "selected_action": "search_local_tracks",
            "parameters": {"artist": "   "},
            "goal_description": "Search tracks",
            "target_count": 5,
            "explanation": "Searching.",
        },
        # 3. create_playlist rejects LLM-supplied allow_replace / approved / file_path
        {
            "user_intent": "Create playlist",
            "selected_action": "create_playlist",
            "parameters": {"playlist_name": "Night Drive", "allow_replace": True},
            "goal_description": "Create Night Drive",
            "target_count": 5,
            "explanation": "Creating.",
        },
        {
            "user_intent": "Create playlist",
            "selected_action": "create_playlist",
            "parameters": {"playlist_name": "Night Drive", "approved": True},
            "goal_description": "Create Night Drive",
            "target_count": 5,
            "explanation": "Creating.",
        },
        {
            "user_intent": "Create playlist",
            "selected_action": "create_playlist",
            "parameters": {"playlist_name": "Night Drive", "file_path": "C:/evil.m3u8"},
            "goal_description": "Create Night Drive",
            "target_count": 5,
            "explanation": "Creating.",
        },
        # 4. organize_library with strategy=[] must raise controlled LLMResponseError, not TypeError
        {
            "user_intent": "Organize library",
            "selected_action": "organize_library",
            "parameters": {"strategy": []},
            "goal_description": "Organize music",
            "target_count": None,
            "explanation": "Organizing.",
        },
        {
            "user_intent": "Organize library",
            "selected_action": "organize_library",
            "parameters": {"strategy": "arbitrary_strategy"},
            "goal_description": "Organize music",
            "target_count": None,
            "explanation": "Organizing.",
        },
        # 5. Numeric boundaries & non-strict types
        {
            "user_intent": "Search tracks",
            "selected_action": "search_local_tracks",
            "parameters": {"artist": "Rahman"},
            "goal_description": "Search tracks",
            "target_count": 501,
            "explanation": "Too many.",
        },
        {
            "user_intent": "Search tracks",
            "selected_action": "search_local_tracks",
            "parameters": {"artist": "Rahman", "target_count": "5"},
            "goal_description": "Search tracks",
            "target_count": 5,
            "explanation": "String target_count rejected.",
        },
        # 6. Other actions reject unexpected fields or wrong types
        {
            "user_intent": "Find online",
            "selected_action": "search_online_music",
            "parameters": {"artist": "Rahman", "extra": 1},
            "goal_description": "Search online",
            "target_count": None,
            "explanation": "Searching.",
        },
        {
            "user_intent": "Find similar",
            "selected_action": "find_similar_music",
            "parameters": {"artist": ["Rahman"]},
            "goal_description": "Find similar",
            "target_count": None,
            "explanation": "Searching.",
        },
        {
            "user_intent": "Clarify",
            "selected_action": "request_clarification",
            "parameters": {"question": 42},
            "goal_description": "Ask user",
            "target_count": None,
            "explanation": "Asking.",
        },
        {
            "user_intent": "Unsupported",
            "selected_action": "unsupported_request",
            "parameters": {"reason": "Not supported", "extra": True},
            "goal_description": "Reject",
            "target_count": None,
            "explanation": "Unsupported.",
        },
    ],
)
def test_strict_action_parameter_validation_rejects_invalid_outputs(payload: dict) -> None:
    raw = json.dumps(payload)
    with pytest.raises(LLMResponseError):
        parse_structured_decision(raw)


def test_valid_empty_and_strict_action_parameters_pass() -> None:
    valid_list = parse_structured_decision(
        json.dumps(
            {
                "user_intent": "Show playlists",
                "selected_action": "list_playlists",
                "parameters": {},
                "goal_description": "List saved playlists",
                "target_count": None,
                "explanation": "Listing your saved playlists.",
            }
        )
    )
    assert valid_list.parameters == {}

    valid_org = parse_structured_decision(
        json.dumps(
            {
                "user_intent": "Organize by artist",
                "selected_action": "organize_library",
                "parameters": {"strategy": "artist"},
                "goal_description": "Organize music by artist",
                "target_count": None,
                "explanation": "Library organization is planned for Stage 6.",
            }
        )
    )
    assert valid_org.parameters == {"strategy": "artist"}


def test_provider_configuration_consistency_rejects_invalid_provider(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    with pytest.raises(LLMConfigError, match="Unsupported LLM provider 'openai'"):
        get_llm_status()

    with pytest.raises(LLMConfigError, match="Unsupported LLM provider 'openai'"):
        create_provider()

    # Endpoint /api/llm/status must also return 400 rather than silently defaulting to groq
    app = create_app(
        Settings(
            host="127.0.0.1",
            port=0,
            auth_token="tok",
            db_path=tmp_path / "db.sqlite",
        )
    )
    client = TestClient(app)
    res = client.get("/api/llm/status", headers={"X-Auth-Token": "tok"})
    assert res.status_code == 400
    assert "Unsupported LLM provider" in res.json()["detail"]

    # Explicit override also rejected consistently
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    res2 = client.get(
        "/api/llm/status",
        headers={"X-Auth-Token": "tok"},
        params={"provider": "invalid_x"},
    )
    assert res2.status_code == 400


def test_provider_decide_action_returns_422_on_organize_library_list_strategy(
    tmp_path: Path, monkeypatch
) -> None:
    app = create_app(
        Settings(
            host="127.0.0.1",
            port=0,
            auth_token="tok",
            db_path=tmp_path / "db.sqlite",
        )
    )
    client = TestClient(app)
    bad_resp = httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {
                        "content": json.dumps(
                            {
                                "user_intent": "Organize",
                                "selected_action": "organize_library",
                                "parameters": {"strategy": []},
                                "goal_description": "Organize",
                                "target_count": None,
                                "explanation": "Organize",
                            }
                        )
                    }
                }
            ]
        },
    )
    mock_http = httpx.Client(transport=httpx.MockTransport(lambda _r: bad_resp))
    monkeypatch.setattr(
        "app.main.create_provider",
        lambda **_kw: GroqProvider(api_key="k", model="m", http_client=mock_http),
    )

    res = client.post(
        "/api/llm/command",
        headers={"X-Auth-Token": "tok"},
        json={"command": "Organize my music"},
    )
    assert res.status_code == 422
