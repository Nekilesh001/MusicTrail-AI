"""Pydantic schemas and error types for Stage 2 LLM structured decisions."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    field_validator,
    model_validator,
)

from ..playlists import validate_playlist_name

ProviderName = Literal["groq", "nvidia"]

ActionName = Literal[
    "search_local_tracks",
    "search_by_mood",
    "list_playlists",
    "create_playlist",
    "play_track",
    "pause_playback",
    "resume_playback",
    "next_track",
    "previous_track",
    "get_current_track",
    "recall_memory",
    "get_search_history",
    "get_recently_played",
    "get_selection",
    "update_selection",
    "select_ranked_tracks",
    "get_track_intelligence",
    "explain_recommendation",
    "update_track_mood",
    "update_track_language",
    "find_similar_local_tracks",
    "refine_search",
    "relax_constraints",
    "get_artist_top_tracks",
    "add_to_playlist",
    "remember_preference",
    "get_preferences",
    "forget_preference",
    "import_music",
    "bulk_import_music",
    "search_online_music",
    "find_similar_music",
    "organize_library",
    "request_clarification",
    "unsupported_request",
]

IMPLEMENTED_ACTIONS: frozenset[str] = frozenset(
    {
        "search_local_tracks",
        "search_by_mood",
        "list_playlists",
        "create_playlist",
        "play_track",
        "pause_playback",
        "resume_playback",
        "next_track",
        "previous_track",
        "get_current_track",
        "recall_memory",
        "get_search_history",
        "get_recently_played",
        "get_selection",
        "update_selection",
        "select_ranked_tracks",
        "get_track_intelligence",
        "explain_recommendation",
        "update_track_mood",
        "update_track_language",
        "find_similar_local_tracks",
        "refine_search",
        "relax_constraints",
        "get_artist_top_tracks",
        "add_to_playlist",
        "remember_preference",
        "get_preferences",
        "forget_preference",
        "import_music",
        "bulk_import_music",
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
        "update_track_mood",
        "update_track_language",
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

    def __init__(
        self,
        message: str,
        *,
        error_kind: Literal["provider_json_failure", "malformed_json", "validation_failure"] = "validation_failure",
    ) -> None:
        super().__init__(message, status_code=422)
        self.error_kind = error_kind


def _strip_non_empty(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip()
    if not cleaned:
        raise ValueError("String parameter cannot be empty or whitespace.")
    return cleaned


class SearchLocalTracksParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artist: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    query: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    mood: StrictStr | None = Field(default=None, min_length=1, max_length=100)
    language: StrictStr | None = Field(default=None, min_length=1, max_length=100)
    album: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    target_count: StrictInt | None = Field(default=None, ge=1, le=500)

    @field_validator("artist", "query", "mood", "language", "album")
    @classmethod
    def check_non_empty(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class ListPlaylistsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CreatePlaylistParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    playlist_name: StrictStr = Field(..., min_length=1, max_length=120)
    artist: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    mood: StrictStr | None = Field(default=None, min_length=1, max_length=100)
    language: StrictStr | None = Field(default=None, min_length=1, max_length=100)
    target_count: StrictInt | None = Field(default=None, ge=1, le=500)
    storage_mode: Literal["reference", "physical_folder"] | None = Field(default=None)

    @field_validator("playlist_name")
    @classmethod
    def check_playlist_name(cls, v: str) -> str:
        return validate_playlist_name(v)

    @field_validator("artist", "mood", "language")
    @classmethod
    def check_optional_strings(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class SearchOnlineMusicParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    artist: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    target_count: StrictInt | None = Field(default=None, ge=1, le=500)

    @field_validator("query", "artist")
    @classmethod
    def check_non_empty(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class FindSimilarMusicParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seed_track: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    artist: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    target_count: StrictInt | None = Field(default=None, ge=1, le=500)

    @field_validator("seed_track", "artist")
    @classmethod
    def check_non_empty(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class OrganizeLibraryParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    strategy: Literal["artist", "language_artist", "playlist"] | None = None


class RequestClarificationParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: StrictStr | None = Field(default=None, min_length=1, max_length=300)

    @field_validator("question")
    @classmethod
    def check_non_empty(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class UnsupportedRequestParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: StrictStr | None = Field(default=None, min_length=1, max_length=300)

    @field_validator("reason")
    @classmethod
    def check_non_empty(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class PlayTrackParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    index: StrictInt | None = Field(default=None, ge=1, le=500)
    track_id: StrictStr | None = Field(default=None, min_length=8, max_length=64)
    query: StrictStr | None = Field(default=None, min_length=1, max_length=200)

    @field_validator("track_id", "query")
    @classmethod
    def check_non_empty(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class UpdateSelectionParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["add_all", "add_indices", "remove_indices", "clear"] = "add_all"
    indices: list[StrictInt] = Field(default_factory=list, max_length=100)


class EmptyParams(BaseModel):
    model_config = ConfigDict(extra="forbid")


class HistoryLimitParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: StrictInt | None = Field(default=None, ge=1, le=50)


class RecallMemoryParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Literal[
        "last_artist",
        "search_history",
        "current_track",
        "selection",
        "recently_played",
        "pending_goal",
        "all",
    ] = "all"


class SelectRankedTracksParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    track_ids: list[StrictStr] = Field(default_factory=list, max_length=50)
    inferred_mood: StrictStr | None = Field(default=None, min_length=1, max_length=100)

    @field_validator("inferred_mood")
    @classmethod
    def check_mood(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class SearchByMoodParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mood: StrictStr | None = Field(default=None, min_length=1, max_length=100)
    activity: StrictStr | None = Field(default=None, min_length=1, max_length=100)
    artist: StrictStr | None = Field(default=None, min_length=1, max_length=120)
    language: StrictStr | None = Field(default=None, min_length=1, max_length=60)
    excluded_artists: list[StrictStr] = Field(default_factory=list, max_length=20)
    preferred_genres: list[StrictStr] = Field(default_factory=list, max_length=20)
    limit: StrictInt | None = Field(default=None, ge=1, le=100)

    @field_validator("mood", "activity", "artist", "language")
    @classmethod
    def check_text_fields(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class TrackLookupParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    track_id: StrictStr | None = Field(default=None, min_length=1, max_length=64)
    index: StrictInt | None = Field(default=None, ge=1, le=100)
    limit: StrictInt | None = Field(default=None, ge=1, le=50)

    @field_validator("title", "track_id")
    @classmethod
    def check_lookup_str(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class UpdateTrackMoodParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    track_id: StrictStr | None = Field(default=None, min_length=1, max_length=64)
    index: StrictInt | None = Field(default=None, ge=1, le=100)
    moods: list[StrictStr] = Field(default_factory=list, max_length=10)
    excluded_moods: list[StrictStr] = Field(default_factory=list, max_length=10)

    @field_validator("title", "track_id")
    @classmethod
    def check_mood_str(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class UpdateTrackLanguageParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: StrictStr | None = Field(default=None, min_length=1, max_length=200)
    track_id: StrictStr | None = Field(default=None, min_length=1, max_length=64)
    index: StrictInt | None = Field(default=None, ge=1, le=100)
    language: StrictStr = Field(..., min_length=1, max_length=60)

    @field_validator("title", "track_id", "language")
    @classmethod
    def check_lang_str(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class RelaxConstraintsParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    relax_type: Literal[
        "include_related_moods",
        "include_unknown_language",
        "drop_artist",
        "drop_language",
    ] = "include_related_moods"


class PreferenceParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pref_type: Literal[
        "preferred_language",
        "preferred_artist",
        "excluded_artist",
        "preferred_genre",
        "preferred_mood",
        "preferred_activity",
        "preferred_storage_mode",
    ] = "preferred_mood"
    value: StrictStr | None = Field(default=None, min_length=1, max_length=150)

    @field_validator("value")
    @classmethod
    def check_pref_val(cls, v: str | None) -> str | None:
        return _strip_non_empty(v)


class ArtistTopTracksParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    artist: StrictStr = Field(..., min_length=1, max_length=200)

    @field_validator("artist")
    @classmethod
    def check_art(cls, v: str) -> str:
        res = _strip_non_empty(v)
        assert res is not None
        return res


class ImportMusicParams(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: StrictStr | None = Field(default=None, min_length=1, max_length=300)
    url: StrictStr | None = Field(default=None, min_length=10, max_length=500)


ACTION_PARAM_MODELS: dict[str, type[BaseModel]] = {
    "search_local_tracks": SearchLocalTracksParams,
    "search_by_mood": SearchByMoodParams,
    "get_track_intelligence": TrackLookupParams,
    "explain_recommendation": TrackLookupParams,
    "update_track_mood": UpdateTrackMoodParams,
    "update_track_language": UpdateTrackLanguageParams,
    "find_similar_local_tracks": TrackLookupParams,
    "refine_search": SearchByMoodParams,
    "relax_constraints": RelaxConstraintsParams,
    "get_artist_top_tracks": ArtistTopTracksParams,
    "add_to_playlist": CreatePlaylistParams,
    "remember_preference": PreferenceParams,
    "get_preferences": EmptyParams,
    "forget_preference": PreferenceParams,
    "import_music": ImportMusicParams,
    "bulk_import_music": ImportMusicParams,
    "list_playlists": ListPlaylistsParams,
    "create_playlist": CreatePlaylistParams,
    "play_track": PlayTrackParams,
    "pause_playback": EmptyParams,
    "resume_playback": EmptyParams,
    "next_track": EmptyParams,
    "previous_track": EmptyParams,
    "get_current_track": EmptyParams,
    "recall_memory": RecallMemoryParams,
    "get_search_history": HistoryLimitParams,
    "get_recently_played": HistoryLimitParams,
    "get_selection": EmptyParams,
    "update_selection": UpdateSelectionParams,
    "select_ranked_tracks": SelectRankedTracksParams,
    "search_online_music": SearchOnlineMusicParams,
    "find_similar_music": FindSimilarMusicParams,
    "organize_library": OrganizeLibraryParams,
    "request_clarification": RequestClarificationParams,
    "unsupported_request": UnsupportedRequestParams,
}


class StructuredDecision(BaseModel):
    """Validated structured action output from the LLM."""

    model_config = ConfigDict(extra="forbid")

    user_intent: StrictStr = Field(..., min_length=1, max_length=300)
    selected_action: ActionName
    parameters: dict[str, Any] = Field(default_factory=dict)
    goal_description: StrictStr = Field(..., min_length=1, max_length=400)
    target_count: StrictInt | None = Field(default=None, ge=1, le=500)
    explanation: StrictStr = Field(..., min_length=1, max_length=500)

    @model_validator(mode="after")
    def validate_action_parameters(self) -> "StructuredDecision":
        param_model = ACTION_PARAM_MODELS.get(self.selected_action)
        if param_model is None:
            raise ValueError(f"Unsupported action: '{self.selected_action}'")

        validated = param_model.model_validate(self.parameters)
        self.parameters = validated.model_dump(exclude_none=True)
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
