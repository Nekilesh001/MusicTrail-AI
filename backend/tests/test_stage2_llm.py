"""Stage 2 unit and integration tests for LLM providers and structured decision engine.

All provider HTTP calls are mocked strictly within this test file using httpx.MockTransport.
"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.llm.groq_provider import GroqProvider
from app.llm.nvidia_provider import NvidiaProvider
from app.llm.provider_factory import create_provider, get_llm_status
from app.llm.schemas import (
    LLMAuthError,
    LLMConfigError,
    LLMRateLimitError,
    LLMResponseError,
    LLMTimeoutError,
)
from app.main import create_app


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def _ok_envelope(content: str) -> httpx.Response:
    return httpx.Response(
        200,
        json={"choices": [{"message": {"content": content}}]},
    )


@pytest.fixture(autouse=True)
def _isolate_from_local_dotenv(monkeypatch) -> None:
    """Keep mocked unit tests isolated from any developer .env file on disk."""
    monkeypatch.setattr("app.llm.provider_factory.load_local_dotenv", lambda *_a, **_kw: None)


def test_provider_selection_and_no_silent_fallback(monkeypatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "groq")
    monkeypatch.setenv("GROQ_API_KEY", "gsk_test_secret")
    monkeypatch.setenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    monkeypatch.delenv("NVIDIA_MODEL", raising=False)

    groq = create_provider()
    assert isinstance(groq, GroqProvider)
    assert groq.model == "llama-3.3-70b-versatile"

    # Switching to nvidia when unconfigured must fail rather than silently falling back to groq
    with pytest.raises(LLMConfigError, match="NVIDIA API key is not configured"):
        create_provider(provider_override="nvidia")

    # Unsupported provider name rejected
    with pytest.raises(LLMConfigError, match="Unsupported LLM provider"):
        create_provider(provider_override="unknown_provider")

    # Status endpoint data never exposes raw secrets
    status = get_llm_status()
    serialized = json.dumps(status)
    assert "gsk_test_secret" not in serialized
    assert status["active_provider"] == "groq"
    assert status["active_key_configured"] is True
    assert status["providers"]["nvidia"]["key_configured"] is False


def test_nvidia_provider_selection(monkeypatch) -> None:
    monkeypatch.setenv("LLM_PROVIDER", "nvidia")
    monkeypatch.setenv("NVIDIA_API_KEY", "nvapi_test_secret")
    monkeypatch.setenv("NVIDIA_MODEL", "nvidia/llama-3.1-70b-instruct")

    provider = create_provider()
    assert isinstance(provider, NvidiaProvider)
    assert provider.model == "nvidia/llama-3.1-70b-instruct"


def test_missing_credentials_and_invalid_model_config(monkeypatch) -> None:
    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.setenv("GROQ_MODEL", "some-model")
    with pytest.raises(LLMConfigError, match="API key"):
        create_provider(provider_override="groq")

    monkeypatch.setenv("GROQ_API_KEY", "gsk_test")
    monkeypatch.delenv("GROQ_MODEL", raising=False)
    with pytest.raises(LLMConfigError, match="model ID"):
        create_provider(provider_override="groq")

    # Provider returns 404 for unknown model
    client = _mock_client(
        lambda _req: httpx.Response(
            404,
            json={"error": {"message": "Model not found"}},
        )
    )
    provider = GroqProvider(api_key="gsk_test", model="bad-model", http_client=client)
    with pytest.raises(LLMConfigError, match="bad-model"):
        provider.decide_action("Find songs")


def test_invalid_credentials_timeout_and_rate_limit() -> None:
    auth_client = _mock_client(lambda _req: httpx.Response(401, json={"error": {"message": "Invalid key"}}))
    p_auth = GroqProvider(api_key="bad", model="m", http_client=auth_client)
    with pytest.raises(LLMAuthError):
        p_auth.test_connection()

    def _timeout(_req):
        raise httpx.ReadTimeout("timed out")

    p_timeout = NvidiaProvider(api_key="k", model="m", http_client=_mock_client(_timeout))
    with pytest.raises(LLMTimeoutError):
        p_timeout.decide_action("Find songs")

    rl_client = _mock_client(
        lambda _req: httpx.Response(429, headers={"Retry-After": "15"}, json={"error": {"message": "Rate limit"}})
    )
    p_rl = GroqProvider(api_key="k", model="m", http_client=rl_client)
    with pytest.raises(LLMRateLimitError) as exc_info:
        p_rl.decide_action("Find songs")
    assert exc_info.value.retry_after_sec == 15.0


@pytest.mark.parametrize(
    "bad_output",
    [
        "",
        "not json at all",
        '{"user_intent": "x"}',  # missing required fields
        json.dumps(
            {
                "user_intent": "delete files",
                "selected_action": "delete_all_files",
                "parameters": {},
                "goal_description": "delete",
                "target_count": None,
                "explanation": "no",
            }
        ),
        json.dumps(
            {
                "user_intent": "run shell",
                "selected_action": "search_local_tracks",
                "parameters": {"shell": "rm -rf /"},
                "goal_description": "hack",
                "target_count": None,
                "explanation": "no",
            }
        ),
        json.dumps(
            {
                "user_intent": "escape path",
                "selected_action": "create_playlist",
                "parameters": {"playlist_name": "../escape"},
                "goal_description": "escape",
                "target_count": 5,
                "explanation": "no",
            }
        ),
        json.dumps(
            {
                "user_intent": "bad search param",
                "selected_action": "search_local_tracks",
                "parameters": {"arbitrary_key": "value"},
                "goal_description": "search",
                "target_count": 5,
                "explanation": "no",
            }
        ),
    ],
)
def test_malformed_unknown_tool_and_invalid_parameters(bad_output: str) -> None:
    client = _mock_client(lambda _req: _ok_envelope(bad_output))
    provider = GroqProvider(api_key="k", model="m", http_client=client)
    with pytest.raises(LLMResponseError):
        provider.decide_action("test command")


def test_structured_response_parsing_and_code_fence_stripping() -> None:
    valid_json = json.dumps(
        {
            "user_intent": "Find five songs by A. R. Rahman",
            "selected_action": "search_local_tracks",
            "parameters": {"artist": "A. R. Rahman"},
            "goal_description": "Search local library for 5 A. R. Rahman tracks",
            "target_count": 5,
            "explanation": "I will search your local library for 5 tracks by A. R. Rahman.",
        }
    )
    fenced = f"```json\n{valid_json}\n```"
    client = _mock_client(lambda _req: _ok_envelope(fenced))
    provider = NvidiaProvider(api_key="k", model="m", http_client=client)
    decision = provider.decide_action("Find five songs by A. R. Rahman.")
    assert decision.selected_action == "search_local_tracks"
    assert decision.target_count == 5
    assert decision.parameters["artist"] == "A. R. Rahman"


def test_api_command_center_does_not_auto_execute_file_actions(tmp_path: Path, monkeypatch) -> None:
    lib = tmp_path / "MusicLib"
    lib.mkdir()
    db_path = tmp_path / "state.db"
    token = "stage2-token"
    app = create_app(Settings(host="127.0.0.1", port=0, auth_token=token, db_path=db_path))
    client = TestClient(app)
    headers = {"X-Auth-Token": token}

    # Mock create_provider inside app.main
    create_json = json.dumps(
        {
            "user_intent": "Create Night Drive playlist",
            "selected_action": "create_playlist",
            "parameters": {"playlist_name": "Night Drive"},
            "goal_description": "Create a playlist named Night Drive",
            "target_count": 5,
            "explanation": "Prepared a preview to create Night Drive.",
        }
    )
    mock_http = _mock_client(lambda _req: _ok_envelope(create_json))
    monkeypatch.setattr(
        "app.main.create_provider",
        lambda **_kw: GroqProvider(api_key="k", model="m", http_client=mock_http),
    )

    res = client.post(
        "/api/llm/command",
        headers=headers,
        json={"command": "Create a playlist named Night Drive.", "root_path": str(lib)},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["selected_action"] == "create_playlist"
    assert data["requires_human_approval"] is True
    assert data["action_status"] == "ready_for_preview"
    # Stage 2 must NOT auto-write any playlist file
    assert not (lib / "Playlists" / "Night Drive.m3u8").exists()


def test_planned_action_marked_not_implemented(tmp_path: Path, monkeypatch) -> None:
    db_path = tmp_path / "state.db"
    token = "stage2-token"
    app = create_app(Settings(host="127.0.0.1", port=0, auth_token=token, db_path=db_path))
    client = TestClient(app)
    headers = {"X-Auth-Token": token}

    planned_json = json.dumps(
        {
            "user_intent": "Find songs similar to Munbe Vaa",
            "selected_action": "find_similar_music",
            "parameters": {"seed_track": "Munbe Vaa"},
            "goal_description": "Find similar tracks to Munbe Vaa",
            "target_count": None,
            "explanation": "Online similarity discovery is planned for Stage 4.",
        }
    )
    mock_http = _mock_client(lambda _req: _ok_envelope(planned_json))
    monkeypatch.setattr(
        "app.main.create_provider",
        lambda **_kw: GroqProvider(api_key="k", model="m", http_client=mock_http),
    )

    res = client.post(
        "/api/llm/command",
        headers=headers,
        json={"command": "Find songs similar to Munbe Vaa."},
    )
    assert res.status_code == 200
    data = res.json()
    assert data["selected_action"] == "find_similar_music"
    assert data["is_implemented"] is False
    assert data["action_status"] == "planned_not_implemented"
