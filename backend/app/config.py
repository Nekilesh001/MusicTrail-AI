"""Configuration settings for the MusicTrail AI backend."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    """Runtime settings loaded from environment variables."""

    host: str
    port: int
    auth_token: str
    db_path: Path


def get_settings() -> Settings:
    """Load backend settings from environment variables."""
    host = os.environ.get("MUSICTRAIL_HOST", "127.0.0.1")
    port = int(os.environ.get("MUSICTRAIL_PORT", "0"))
    auth_token = os.environ.get("MUSICTRAIL_AUTH_TOKEN", "")
    default_db = Path(__file__).resolve().parent.parent.parent / "data" / "musictrail.db"
    db_path = Path(os.environ.get("MUSICTRAIL_DB_PATH", str(default_db)))
    return Settings(
        host=host,
        port=port,
        auth_token=auth_token,
        db_path=db_path,
    )
