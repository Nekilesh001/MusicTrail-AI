"""Extensible input normalization and shared agent state contracts (Stage 3A prep).

These contracts normalize interchangeable input methods (text, voice, bulk_text,
txt_import, csv_import) into a single JSON-serializable command and state shape
without implementing voice, external downloads, or folder routing yet.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

InputType = Literal[
    "text",
    "voice",
    "bulk_text",
    "txt_import",
    "csv_import",
]


class SongRequestItem(BaseModel):
    """Single song/artist request extracted from text, voice, or bulk input."""

    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=200)
    artist: str | None = Field(default=None, max_length=200)
    raw_text: str = Field(..., min_length=1, max_length=300)


class NormalizedCommand(BaseModel):
    """Common structured command format passed from any input adapter to the agent."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str = Field(..., min_length=1, max_length=100)
    thread_id: str = Field(..., min_length=1, max_length=100)
    input_type: InputType
    raw_text: str = Field(..., min_length=1, max_length=10000)
    song_requests: list[SongRequestItem] = Field(default_factory=list)
    metadata: dict[str, Any] = Field(default_factory=dict)


class AgentConversationState(BaseModel):
    """JSON-serializable shared working memory contract across input methods."""

    model_config = ConfigDict(extra="forbid")

    conversation_id: str
    thread_id: str
    run_id: str
    input_type: InputType = "text"
    command_history: list[dict[str, Any]] = Field(default_factory=list)
    current_goal: str = ""
    song_requests: list[SongRequestItem] = Field(default_factory=list)
    artist_preferences: list[str] = Field(default_factory=list)
    playlist_name: str | None = None
    pending_clarifications: list[str] = Field(default_factory=list)
    selected_tracks: list[str] = Field(default_factory=list)
    rejected_tracks: list[str] = Field(default_factory=list)
    user_feedback: list[dict[str, Any]] = Field(default_factory=list)
    download_queue_reference: str | None = None


def normalize_text_command(
    *,
    conversation_id: str,
    thread_id: str,
    text: str,
    input_type: InputType = "text",
) -> NormalizedCommand:
    """Normalize a text, voice transcript, or bulk text input into NormalizedCommand."""
    cleaned = text.strip()
    if not cleaned:
        raise ValueError("Input command text cannot be empty.")

    song_requests: list[SongRequestItem] = []
    if input_type in {"bulk_text", "txt_import", "csv_import"}:
        for line in cleaned.splitlines():
            item = line.strip()
            if not item:
                continue
            if " - " in item:
                artist_part, _, title_part = item.partition(" - ")
                song_requests.append(
                    SongRequestItem(
                        artist=artist_part.strip() or None,
                        title=title_part.strip() or None,
                        raw_text=item,
                    )
                )
            else:
                song_requests.append(SongRequestItem(raw_text=item))

    return NormalizedCommand(
        conversation_id=conversation_id,
        thread_id=thread_id,
        input_type=input_type,
        raw_text=cleaned,
        song_requests=song_requests,
    )
