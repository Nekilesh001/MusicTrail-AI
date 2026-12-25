"""Unit tests for Stage 3A unified input normalization and shared state contracts."""

from __future__ import annotations

import json

import pytest

from app.input_contracts import (
    AgentConversationState,
    normalize_text_command,
)


def test_normalize_text_and_voice_commands() -> None:
    text_cmd = normalize_text_command(
        conversation_id="conv-1",
        thread_id="thread-1",
        text="Create a Night Drive playlist",
        input_type="text",
    )
    voice_cmd = normalize_text_command(
        conversation_id="conv-1",
        thread_id="thread-1",
        text="Add two more songs by A. R. Rahman",
        input_type="voice",
    )
    assert text_cmd.input_type == "text"
    assert voice_cmd.input_type == "voice"
    assert text_cmd.thread_id == voice_cmd.thread_id == "thread-1"


def test_normalize_bulk_song_input_parses_requests() -> None:
    bulk_cmd = normalize_text_command(
        conversation_id="conv-2",
        thread_id="thread-2",
        text="A. R. Rahman - Munbe Vaa\nYuvan Shankar Raja - Venmathiye\nIlaiyaraaja Song",
        input_type="bulk_text",
    )
    assert len(bulk_cmd.song_requests) == 3
    assert bulk_cmd.song_requests[0].artist == "A. R. Rahman"
    assert bulk_cmd.song_requests[0].title == "Munbe Vaa"
    assert bulk_cmd.song_requests[2].raw_text == "Ilaiyaraaja Song"


def test_empty_input_rejected_and_state_is_json_serializable() -> None:
    with pytest.raises(ValueError, match="cannot be empty"):
        normalize_text_command(conversation_id="c", thread_id="t", text="   ")

    state = AgentConversationState(
        conversation_id="conv-1",
        thread_id="thread-1",
        run_id="run-1",
        input_type="csv_import",
        current_goal="Build Night Drive playlist",
        playlist_name="Night Drive",
    )
    round_trip = AgentConversationState.model_validate_json(json.dumps(state.model_dump()))
    assert round_trip.input_type == "csv_import"
    assert round_trip.playlist_name == "Night Drive"
