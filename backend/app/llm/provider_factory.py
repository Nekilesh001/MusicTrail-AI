"""Provider factory and safe .env credential loader (never exposes secrets)."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx

from .base import LLMProvider
from .groq_provider import GroqProvider
from .nvidia_provider import NvidiaProvider
from .schemas import LLMConfigError, ProviderName

SUPPORTED_PROVIDERS: frozenset[str] = frozenset({"groq", "nvidia"})


def load_local_dotenv(env_path: Path | None = None) -> None:
    """Load key=value pairs from .env into os.environ if not already set."""
    target = env_path or (Path(__file__).resolve().parent.parent.parent.parent / ".env")
    if not target.exists() or not target.is_file():
        return
    try:
        lines = target.read_text(encoding="utf-8").splitlines()
    except OSError:
        return

    for raw_line in lines:
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def resolve_provider_name(provider_override: str | None = None) -> ProviderName:
    """Validate and resolve the configured LLM provider without silent fallback."""
    load_local_dotenv()
    if provider_override is not None and provider_override.strip():
        raw_provider = provider_override.strip().lower()
    else:
        env_provider = os.environ.get("LLM_PROVIDER", "").strip().lower()
        raw_provider = env_provider or "groq"

    if raw_provider not in SUPPORTED_PROVIDERS:
        raise LLMConfigError(
            f"Unsupported LLM provider '{raw_provider}'. Choose 'groq' or 'nvidia'."
        )
    return raw_provider  # type: ignore[return-value]


def get_llm_status(
    *,
    provider_override: str | None = None,
    model_override: str | None = None,
) -> dict[str, Any]:
    """Return safe, secret-free LLM configuration status for the UI."""
    active_provider = resolve_provider_name(provider_override)

    groq_key_configured = bool(os.environ.get("GROQ_API_KEY", "").strip())
    nvidia_key_configured = bool(os.environ.get("NVIDIA_API_KEY", "").strip())

    groq_model = os.environ.get("GROQ_MODEL", "").strip()
    nvidia_model = os.environ.get("NVIDIA_MODEL", "").strip()

    if model_override is not None and model_override.strip():
        active_model = model_override.strip()
    else:
        active_model = nvidia_model if active_provider == "nvidia" else groq_model

    active_key_configured = (
        nvidia_key_configured if active_provider == "nvidia" else groq_key_configured
    )

    return {
        "active_provider": active_provider,
        "active_model": active_model,
        "active_key_configured": active_key_configured,
        "providers": {
            "groq": {
                "key_configured": groq_key_configured,
                "default_model": groq_model,
            },
            "nvidia": {
                "key_configured": nvidia_key_configured,
                "default_model": nvidia_model,
            },
        },
    }


def create_provider(
    *,
    provider_override: str | None = None,
    model_override: str | None = None,
    timeout_sec: float = 20.0,
    http_client: httpx.Client | None = None,
) -> LLMProvider:
    """Instantiate the selected LLM provider without silently switching providers."""
    active_provider = resolve_provider_name(provider_override)

    if active_provider == "groq":
        api_key = os.environ.get("GROQ_API_KEY", "")
        model = model_override if model_override is not None else os.environ.get("GROQ_MODEL", "")
        provider: LLMProvider = GroqProvider(
            api_key=api_key,
            model=model,
            timeout_sec=timeout_sec,
            http_client=http_client,
        )
    else:
        api_key = os.environ.get("NVIDIA_API_KEY", "")
        model = model_override if model_override is not None else os.environ.get("NVIDIA_MODEL", "")
        provider = NvidiaProvider(
            api_key=api_key,
            model=model,
            timeout_sec=timeout_sec,
            http_client=http_client,
        )

    provider.validate_config()
    return provider


def create_provider_for_discovery(
    *,
    provider_override: str | None = None,
    timeout_sec: float = 15.0,
    http_client: httpx.Client | None = None,
) -> LLMProvider:
    """Instantiate the selected provider with only API key validation for /models discovery."""
    active_provider = resolve_provider_name(provider_override)
    if active_provider == "groq":
        provider: LLMProvider = GroqProvider(
            api_key=os.environ.get("GROQ_API_KEY", ""),
            model="",
            timeout_sec=timeout_sec,
            http_client=http_client,
        )
    else:
        provider = NvidiaProvider(
            api_key=os.environ.get("NVIDIA_API_KEY", ""),
            model="",
            timeout_sec=timeout_sec,
            http_client=http_client,
        )
    provider.validate_api_key()
    return provider
