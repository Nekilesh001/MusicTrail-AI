"""Read-only embedded audio metadata extraction for mood/activity hints."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import mutagen


def extract_extended_metadata(file_path: Path) -> dict[str, str]:
    """Safely extract genre, mood, grouping, comment, language, and year tags."""
    result = {
        "genre": "",
        "mood_tag": "",
        "grouping": "",
        "comment": "",
        "language": "",
        "year": "",
    }
    try:
        audio = mutagen.File(str(file_path), easy=True)
    except Exception:
        return result

    if audio is None or not getattr(audio, "tags", None):
        return result

    tags = audio.tags
    key_map = {
        "genre": ("genre", "TCON"),
        "mood_tag": ("mood", "TMOO"),
        "grouping": ("grouping", "TIT1"),
        "comment": ("comment", "COMM"),
        "language": ("language", "TLAN"),
        "year": ("date", "year", "TDRC"),
    }
    for field, keys in key_map.items():
        for k in keys:
            val: Any = tags.get(k)
            if val is None:
                continue
            if isinstance(val, (list, tuple)):
                joined = " ".join(str(v).strip() for v in val if str(v).strip())
            else:
                joined = str(val).strip()
            if joined:
                result[field] = joined[:200]
                break
    return result
