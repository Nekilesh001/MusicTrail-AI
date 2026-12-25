"""Common provider interface and OpenAI-compatible HTTP client for Stage 2."""

from __future__ import annotations

import json
import re
from abc import ABC, abstractmethod
from typing import Any

import httpx
from pydantic import ValidationError

from .prompts import build_connection_test_messages, build_decision_messages
from .schemas import (
    LLMAuthError,
    LLMConfigError,
    LLMError,
    LLMRateLimitError,
    LLMResponseError,
    LLMTimeoutError,
    ProviderName,
    StructuredDecision,
)

CODE_FENCE_RE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE | re.MULTILINE)


def parse_structured_decision(raw_text: str) -> StructuredDecision:
    """Parse and strictly validate LLM output against StructuredDecision."""
    cleaned = raw_text.strip()
    if not cleaned:
        raise LLMResponseError("LLM returned an empty response.", error_kind="malformed_json")

    if cleaned.startswith("```"):
        cleaned = CODE_FENCE_RE.sub("", cleaned).strip()

    try:
        parsed = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMResponseError(
            f"LLM returned malformed JSON: {exc.msg}",
            error_kind="malformed_json",
        ) from exc

    if not isinstance(parsed, dict):
        raise LLMResponseError(
            "LLM output must be a JSON object.",
            error_kind="malformed_json",
        )

    try:
        return StructuredDecision.model_validate(parsed)
    except ValidationError as exc:
        first_err = exc.errors()[0] if exc.errors() else {"msg": str(exc)}
        loc = ".".join(str(p) for p in first_err.get("loc", []))
        msg = first_err.get("msg", "Invalid structured decision")
        raise LLMResponseError(
            f"Invalid LLM structured output ({loc or 'schema'}): {msg}",
            error_kind="validation_failure",
        ) from exc


def _parse_retry_after(headers: httpx.Headers) -> float | None:
    raw = headers.get("retry-after")
    if not raw:
        return None
    try:
        val = float(raw.strip())
        return max(0.0, val)
    except ValueError:
        return None


class LLMProvider(ABC):
    """Abstract provider interface implemented by Groq and NVIDIA adapters."""

    provider_name: ProviderName
    base_url: str

    def __init__(
        self,
        *,
        api_key: str,
        model: str,
        timeout_sec: float = 20.0,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key.strip()
        self.model = model.strip()
        self.timeout_sec = timeout_sec
        self._http_client = http_client

    def validate_config(self) -> None:
        self.validate_api_key()
        if not self.model:
            raise LLMConfigError(
                f"{self.provider_name.upper()} model ID is not configured."
            )

    def validate_api_key(self) -> None:
        if not self.api_key:
            raise LLMConfigError(
                f"{self.provider_name.upper()} API key is not configured. Set it in .env or environment variables."
            )

    def list_models(self) -> list[dict[str, Any]]:
        """Discover available models from the provider's OpenAI-compatible /models endpoint."""
        self.validate_api_key()
        url = f"{self.base_url.rstrip('/')}/models"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        try:
            if self._http_client is not None:
                resp = self._http_client.get(url, headers=headers, timeout=self.timeout_sec)
            else:
                with httpx.Client(timeout=self.timeout_sec) as client:
                    resp = client.get(url, headers=headers)
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"{self.provider_name.upper()} model discovery timed out after {self.timeout_sec:.0f}s."
            ) from exc
        except httpx.RequestError as exc:
            raise LLMError(
                f"Network error discovering models from {self.provider_name.upper()}: {type(exc).__name__}"
            ) from exc

        if resp.status_code in {401, 403}:
            raise LLMAuthError(
                f"{self.provider_name.upper()} rejected the API credentials (HTTP {resp.status_code})."
            )
        if resp.status_code == 429:
            retry_after = _parse_retry_after(resp.headers)
            hint = f" Retry after {retry_after:.0f}s." if retry_after is not None else ""
            raise LLMRateLimitError(
                f"{self.provider_name.upper()} rate limit exceeded during model discovery (HTTP 429).{hint}",
                retry_after_sec=retry_after,
            )
        if resp.status_code >= 400:
            raise LLMError(
                f"{self.provider_name.upper()} model discovery returned HTTP {resp.status_code}.",
                status_code=502,
            )

        try:
            payload = resp.json()
            raw_models = payload.get("data", [])
        except (ValueError, AttributeError) as exc:
            raise LLMResponseError(
                f"{self.provider_name.upper()} returned an unexpected /models response."
            ) from exc

        non_chat_markers = ("whisper", "tts", "guard", "embed", "moderation", "rerank")
        models: list[dict[str, Any]] = []
        for item in raw_models:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            model_id = str(item["id"]).strip()
            lower_id = model_id.lower()
            is_chat = not any(marker in lower_id for marker in non_chat_markers)
            models.append(
                {
                    "id": model_id,
                    "owned_by": str(item.get("owned_by", "")),
                    "is_chat_candidate": is_chat,
                }
            )
        models.sort(key=lambda m: (not m["is_chat_candidate"], m["id"].lower()))
        return models

    @abstractmethod
    def _build_request_body(
        self,
        messages: list[dict[str, str]],
        *,
        use_json_mode: bool = True,
    ) -> dict[str, Any]:
        """Construct provider-specific chat completions payload."""

    def _chat_completion(
        self,
        messages: list[dict[str, str]],
        *,
        use_json_mode: bool = True,
    ) -> str:
        self.validate_config()
        url = f"{self.base_url.rstrip('/')}/chat/completions"
        headers = {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }
        payload = self._build_request_body(messages, use_json_mode=use_json_mode)

        try:
            if self._http_client is not None:
                resp = self._http_client.post(
                    url,
                    headers=headers,
                    json=payload,
                    timeout=self.timeout_sec,
                )
            else:
                with httpx.Client(timeout=self.timeout_sec) as client:
                    resp = client.post(url, headers=headers, json=payload)
        except httpx.TimeoutException as exc:
            raise LLMTimeoutError(
                f"{self.provider_name.upper()} request timed out after {self.timeout_sec:.0f}s."
            ) from exc
        except httpx.RequestError as exc:
            raise LLMError(
                f"Network error contacting {self.provider_name.upper()}: {type(exc).__name__}"
            ) from exc

        if resp.status_code in {401, 403}:
            raise LLMAuthError(
                f"{self.provider_name.upper()} rejected the API credentials (HTTP {resp.status_code})."
            )
        if resp.status_code == 429:
            retry_after = _parse_retry_after(resp.headers)
            hint = f" Retry after {retry_after:.0f}s." if retry_after is not None else ""
            raise LLMRateLimitError(
                f"{self.provider_name.upper()} rate limit or quota exceeded (HTTP 429).{hint}",
                retry_after_sec=retry_after,
            )
        if resp.status_code in {400, 404}:
            detail = ""
            err_code = ""
            try:
                err_obj = resp.json().get("error", {})
                detail = str(err_obj.get("message", "")).strip()
                err_code = str(err_obj.get("code", "")).strip().lower()
            except Exception:
                detail = ""
            detail_lower = detail.lower()
            if resp.status_code == 400 and (
                "json" in err_code
                or "failed to validate json" in detail_lower
                or "response_format" in detail_lower
            ):
                raise LLMResponseError(
                    f"{self.provider_name.upper()} JSON generation failed: {detail or 'invalid JSON'}",
                    error_kind="provider_json_failure",
                )
            raise LLMConfigError(
                f"{self.provider_name.upper()} rejected the request or model '{self.model}' (HTTP {resp.status_code})"
                + (f": {detail}" if detail else ".")
            )
        if resp.status_code >= 400:
            raise LLMError(
                f"{self.provider_name.upper()} returned HTTP {resp.status_code}.",
                status_code=502,
            )

        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise LLMResponseError(
                f"{self.provider_name.upper()} returned an unexpected response envelope.",
                error_kind="malformed_json",
            ) from exc

        if not isinstance(content, str):
            raise LLMResponseError(
                f"{self.provider_name.upper()} response content was not text.",
                error_kind="malformed_json",
            )
        return content

    def decide_action(
        self,
        command: str,
        context: dict[str, Any] | None = None,
    ) -> StructuredDecision:
        """Convert a natural-language command into a validated StructuredDecision."""
        decision, _attempts = self.decide_action_with_recovery(
            command, context=context, max_attempts=1
        )
        return decision

    def decide_action_with_recovery(
        self,
        command: str,
        context: dict[str, Any] | None = None,
        *,
        max_attempts: int = 2,
    ) -> tuple[StructuredDecision, int]:
        """Convert command to StructuredDecision, retrying once on JSON/schema failure."""
        base_messages = build_decision_messages(command, context=context)
        attempts = 0
        use_json_mode = True
        messages = list(base_messages)

        while attempts < max_attempts:
            attempts += 1
            try:
                raw_content = self._chat_completion(messages, use_json_mode=use_json_mode)
                return parse_structured_decision(raw_content), attempts
            except LLMResponseError as exc:
                if attempts >= max_attempts:
                    raise
                if exc.error_kind == "provider_json_failure":
                    use_json_mode = False
                messages = [
                    *base_messages,
                    {
                        "role": "user",
                        "content": (
                            f"Your previous output could not be validated ({exc.message}). "
                            "Respond ONLY with a single raw JSON object matching the exact schema."
                        ),
                    },
                ]

        raise LLMResponseError("LLM failed to produce a valid structured decision.")

    def test_connection(self) -> StructuredDecision:
        """Run a small structured action request to verify provider connectivity."""
        messages = build_connection_test_messages()
        raw_content = self._chat_completion(messages)
        return parse_structured_decision(raw_content)
