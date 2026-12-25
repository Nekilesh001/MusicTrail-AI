"""NVIDIA NIM OpenAI-compatible LLM provider adapter."""

from __future__ import annotations

from typing import Any

from .base import LLMProvider


class NvidiaProvider(LLMProvider):
    """Adapter for NVIDIA's OpenAI-compatible /v1/chat/completions endpoint."""

    provider_name = "nvidia"
    base_url = "https://integrate.api.nvidia.com/v1"

    def _build_request_body(
        self,
        messages: list[dict[str, str]],
        *,
        use_json_mode: bool = True,
    ) -> dict[str, Any]:
        return {
            "model": self.model,
            "messages": messages,
            "temperature": 0.0,
            "max_tokens": 512,
        }
