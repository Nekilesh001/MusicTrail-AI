"""Pydantic schemas and error types for Stage 2 LLM structured decisions."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from ..playlists import validate_playlist_name

ProviderName = Literal["groq", "nvidia"]

ActionName = Literal[
    "search_local_tracks",
    "list_playlists",
    "create_playlist",
    "search_online_music",
    "find_similar_music",
    "organize_library",
    "request_clarification",
    "unsupported_request",
]

IMPLEMENTED_ACTIONS: frozenset[str] = frozenset(
    {
        "search_local_tracks",
        "list_playlists",
        "create_playlist",
        "request_clarification",
        "unsupported_request",
    }
)

PLANNED_ACTIONS: frozenset[str] = frozenset(
    {
        "search_online_music",
        "find_similar_music",
        "organize_library",
    }
)

FILE_CHANGING_ACTIONS: frozenset[str] = frozenset(
    {
        "create_playlist",
        "organize_library",
    }
)

FORBIDDEN_PARAM_KEYS: frozenset[str] = frozenset(
    {
        "code",
        "command",
        "shell",
        "sql",
        "script",
        "exec",
        "file_path",
        "raw_path",
    }
)


class LLMError(Exception):
    """Base error for LLM provider failures."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class LLMConfigError(LLMError):
    """Missing API key, invalid provider, or missing/invalid model configuration."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=400)


class LLMAuthError(LLMError):
    """Provider rejected API credentials."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=401)


class LLMRateLimitError(LLMError):
    """Provider returned HTTP 429 rate limit / quota exceeded."""

    def __init__(self, message: str, *, retry_after_sec: float | None = None) -> None:
        super().__init__(message, status_code=429)
        self.retry_after_sec = retry_after_sec


class LLMTimeoutError(LLMError):
    """Provider request timed out."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=504)


class LLMResponseError(LLMError):
    """Provider returned malformed JSON, unknown action, or invalid parameters."""

    def __init__(self, message: str) -> None:
        super().__init__(message, status_code=422)


class StructuredDecision(BaseModel):
    """Validated structured action output from the LLM."""

    model_config = ConfigDict(extra="forbid")

    user_intent: str = Field(..., min_length=1, max_length=300)
    selected_action: ActionName
    parameters: dict[str, Any] = Field(default_factory=dict)
    goal_description: str = Field(..., min_length=1, max_length=400)
    target_count: int | None = Field(default=None, ge=1, le=500)
    explanation: str = Field(..., min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_action_parameters(self) -> "StructuredDecision":
        for key in self.parameters:
            if key.lower() in FORBIDDEN_PARAM_KEYS:
                raise ValueError(f"Disallowed parameter key from LLM: '{key}'")

        action = self.selected_action
        params = self.parameters

        if action == "create_playlist":
            raw_name = params.get("playlist_name")
            if not isinstance(raw_name, str) or not raw_name.strip():
                raise ValueError("create_playlist requires a non-empty 'playlist_name' parameter.")
            params["playlist_name"] = validate_playlist_name(raw_name)

        elif action == "search_local_tracks":
            allowed = {"artist", "query", "mood", "language", "album", "target_count"}
            unknown = set(params.keys()) - allowed
            if unknown:
                raise ValueError(f"Unsupported parameters for search_local_tracks: {sorted(unknown)}")

        elif action == "organize_library":
            strategy = params.get("strategy")
            if strategy is not None and strategy not in {"artist", "language_artist", "playlist"}:
                raise ValueError("organize_library strategy must be 'artist', 'language_artist', or 'playlist'.")

        elif action == "request_clarification":
            question = params.get("question")
            if question is not None and (not isinstance(question, str) or not question.strip()):
                raise ValueError("request_clarification question must be a non-empty string.")

        return self


def compute_action_metadata(decision: StructuredDecision) -> dict[str, Any]:
    """Enrich a validated LLM decision with application-enforced permissions and status."""
    action = decision.selected_action
    requires_human_approval = action in FILE_CHANGING_ACTIONS

    if action in PLANNED_ACTIONS:
        action_status = "planned_not_implemented"
    elif action == "request_clarification":
        action_status = "clarification_needed"
    elif action == "unsupported_request":
        action_status = "unsupported"
    else:
        action_status = "ready_for_preview"

    return {
        "user_intent": decision.user_intent,
        "selected_action": action,
        "parameters": decision.parameters,
        "goal_description": decision.goal_description,
        "target_count": decision.target_count,
        "explanation": decision.explanation,
        "requires_human_approval": requires_human_approval,
        "action_status": action_status,
        "is_implemented": action in IMPLEMENTED_ACTIONS,
    }
