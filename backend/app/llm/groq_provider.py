"""Groq OpenAI-compatible LLM provider adapter."""

from __future__ import annotations

from typing import Any

from .base import LLMProvider


class GroqProvider(LLMProvider):
    """Adapter for Groq's OpenAI-compatible /openai/v1/chat/completions endpoint."""

    provider_name = "groq"
    base_url = "https://api.groq.com/openai/v1"

    def _build_request_body(
        self,
        messages: list[dict[str, str]],
        *,
        use_json_mode: bool = True,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": self.model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 512,
        }
        if use_json_mode:
            body["response_format"] = {"type": "json_object"}
        return body
