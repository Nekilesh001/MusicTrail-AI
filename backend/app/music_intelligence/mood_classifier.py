"""Hybrid metadata, local audio-feature, and optional opt-in LLM mood classifier."""

from __future__ import annotations

import json
import re
from typing import Any

from pydantic import ValidationError

from app.music_intelligence.schemas import (
    ACTIVITY_TAGS,
    LANGUAGE_CODE_MAP,
    MOOD_CATEGORIES,
    AudioFeaturesResult,
    TrackEnrichmentItem,
)

_SCRIPT_RANGES: list[tuple[str, str, re.Pattern[str]]] = [
    ("Tamil", "ta", re.compile(r"[\u0B80-\u0BFF]")),
    ("Hindi", "hi", re.compile(r"[\u0900-\u097F]")),
    ("Malayalam", "ml", re.compile(r"[\u0D00-\u0D7F]")),
    ("Telugu", "te", re.compile(r"[\u0C00-\u0C7F]")),
    ("Kannada", "kn", re.compile(r"[\u0C80-\u0CFF]")),
    ("Japanese", "ja", re.compile(r"[\u3040-\u30FF]")),
    ("Korean", "ko", re.compile(r"[\uAC00-\uD7AF]")),
]


def normalize_language(raw: str | None) -> tuple[str, str]:
    """Normalize a language name or ISO code to (canonical_name, iso_code)."""
    if not raw or not raw.strip():
        return "Unknown", "und"
    cleaned = raw.strip().lower()
    if cleaned in LANGUAGE_CODE_MAP:
        return LANGUAGE_CODE_MAP[cleaned]
    for key, pair in LANGUAGE_CODE_MAP.items():
        if key in cleaned and len(key) > 2:
            return pair
    return "Unknown", "und"


def classify_language_local(
    track: dict[str, Any],
    ext_meta: dict[str, str],
) -> tuple[str, str, float, str]:
    """Classify track language locally without assuming ASCII means English."""
    # 1. Reliable embedded language metadata
    meta_lang = ext_meta.get("language", "").strip()
    if meta_lang:
        lang_name, lang_code = normalize_language(meta_lang)
        if lang_name != "Unknown":
            return lang_name, lang_code, 0.90, "metadata"

    # 2. Non-Latin Unicode script in title/artist/album (high-signal indicator)
    text_blob = f"{track.get('title', '')} {track.get('artist', '')} {track.get('album', '')}"
    for lang_name, lang_code, pattern in _SCRIPT_RANGES:
        if pattern.search(text_blob):
            return lang_name, lang_code, 0.85, "metadata"

    # 3. Folder name as a weak hint ONLY (never assume ASCII title/path == English)
    rel_path = str(track.get("rel_path") or track.get("relative_path") or "").replace("\\", "/")
    folder_parts = [p.strip().lower() for p in rel_path.split("/")[:-1] if p.strip()]
    for part in folder_parts:
        for key, (lang_name, lang_code) in LANGUAGE_CODE_MAP.items():
            if len(key) > 2 and part == key and lang_name != "Unknown":
                return lang_name, lang_code, 0.45, "folder_hint"

    # 4. Unknown — never guess English from Latin script
    return "Unknown", "und", 0.0, "unknown"

_METADATA_MOOD_KEYWORDS: dict[str, list[tuple[str, float]]] = {
    "ambient": [("Peaceful", 0.78), ("Relaxing", 0.76), ("Dreamy", 0.70)],
    "chill": [("Relaxing", 0.80), ("Peaceful", 0.72)],
    "lo-fi": [("Relaxing", 0.82), ("Dreamy", 0.72), ("Nostalgic", 0.68)],
    "lofi": [("Relaxing", 0.82), ("Dreamy", 0.72), ("Nostalgic", 0.68)],
    "acoustic": [("Peaceful", 0.72), ("Romantic", 0.62), ("Emotional", 0.64)],
    "classical": [("Peaceful", 0.78), ("Emotional", 0.65)],
    "piano": [("Peaceful", 0.74), ("Emotional", 0.70), ("Melancholic", 0.62)],
    "sad": [("Sad", 0.86), ("Melancholic", 0.78), ("Emotional", 0.74)],
    "melanchol": [("Melancholic", 0.86), ("Sad", 0.75)],
    "ballad": [("Emotional", 0.78), ("Romantic", 0.72), ("Sad", 0.60)],
    "love": [("Romantic", 0.82), ("Emotional", 0.65)],
    "romantic": [("Romantic", 0.88), ("Dreamy", 0.65)],
    "rock": [("Energetic", 0.76), ("Intense", 0.68)],
    "metal": [("Intense", 0.88), ("Dark", 0.78), ("Energetic", 0.75)],
    "punk": [("Energetic", 0.84), ("Intense", 0.76)],
    "dance": [("Party", 0.85), ("Energetic", 0.82), ("Happy", 0.72)],
    "edm": [("Party", 0.86), ("Energetic", 0.85)],
    "electronic": [("Energetic", 0.70), ("Dreamy", 0.62)],
    "synth": [("Dreamy", 0.74), ("Nostalgic", 0.68)],
    "pop": [("Happy", 0.68), ("Energetic", 0.62)],
    "happy": [("Happy", 0.85), ("Motivational", 0.68)],
    "uplift": [("Motivational", 0.82), ("Happy", 0.76)],
    "dark": [("Dark", 0.86), ("Intense", 0.68)],
    "nostalg": [("Nostalgic", 0.85), ("Dreamy", 0.64)],
    "sleep": [("Peaceful", 0.85), ("Relaxing", 0.82)],
    "focus": [("Peaceful", 0.72), ("Relaxing", 0.68)],
}

_METADATA_ACTIVITY_KEYWORDS: dict[str, list[tuple[str, float]]] = {
    "ambient": [("Study", 0.76), ("Focus", 0.78), ("Sleep", 0.70), ("Relaxation", 0.80)],
    "chill": [("Relaxation", 0.82), ("Late Night Drive", 0.72), ("Study", 0.70)],
    "lo-fi": [("Study", 0.86), ("Focus", 0.84), ("Late Night Drive", 0.70)],
    "lofi": [("Study", 0.86), ("Focus", 0.84), ("Late Night Drive", 0.70)],
    "classical": [("Study", 0.80), ("Focus", 0.82), ("Relaxation", 0.72)],
    "dance": [("Party", 0.88), ("Workout", 0.74)],
    "edm": [("Party", 0.88), ("Workout", 0.80)],
    "rock": [("Workout", 0.72), ("Travel", 0.70)],
    "metal": [("Workout", 0.82)],
    "synth": [("Late Night Drive", 0.80), ("Travel", 0.68)],
    "sleep": [("Sleep", 0.90), ("Relaxation", 0.80)],
}


def classify_track_hybrid(
    track: dict[str, Any],
    ext_meta: dict[str, str],
    features: AudioFeaturesResult | None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Infer mood and activity labels from metadata tags and normalized audio features."""
    mood_scores: dict[str, tuple[float, str]] = {}
    activity_scores: dict[str, tuple[float, str]] = {}

    def _add_mood(label: str, conf: float, source: str) -> None:
        if label not in MOOD_CATEGORIES:
            return
        prev = mood_scores.get(label)
        if prev is None or conf > prev[0]:
            mood_scores[label] = (round(min(0.95, max(0.1, conf)), 3), source)

    def _add_activity(label: str, conf: float, source: str) -> None:
        if label not in ACTIVITY_TAGS:
            return
        prev = activity_scores.get(label)
        if prev is None or conf > prev[0]:
            activity_scores[label] = (round(min(0.95, max(0.1, conf)), 3), source)

    # 1. Embedded metadata signals
    meta_blob = " ".join(
        [
            ext_meta.get("genre", ""),
            ext_meta.get("mood_tag", ""),
            ext_meta.get("grouping", ""),
            ext_meta.get("comment", ""),
            str(track.get("album", "")),
        ]
    ).lower()

    for kw, entries in _METADATA_MOOD_KEYWORDS.items():
        if kw in meta_blob:
            for label, conf in entries:
                _add_mood(label, conf, "metadata")

    for kw, entries in _METADATA_ACTIVITY_KEYWORDS.items():
        if kw in meta_blob:
            for label, conf in entries:
                _add_activity(label, conf, "metadata")

    # 2. Local audio feature heuristics (explicitly marked audio_heuristic)
    if features and features.analysis_status == "completed":
        arousal = features.arousal_estimate if features.arousal_estimate is not None else 0.5
        valence = features.valence_estimate if features.valence_estimate is not None else 0.5
        bpm = features.bpm or 0.0

        if arousal < 0.38:
            _add_mood("Relaxing", 0.68, "audio_heuristic")
            _add_mood("Peaceful", 0.64, "audio_heuristic")
            _add_activity("Relaxation", 0.70, "audio_heuristic")
            _add_activity("Study", 0.62, "audio_heuristic")
            if valence < 0.42:
                _add_mood("Melancholic", 0.60, "audio_heuristic")
                _add_mood("Sad", 0.54, "audio_heuristic")
                _add_activity("Sleep", 0.60, "audio_heuristic")
            else:
                _add_mood("Dreamy", 0.58, "audio_heuristic")
                _add_activity("Late Night Drive", 0.62, "audio_heuristic")
        elif arousal < 0.62:
            if valence >= 0.58:
                _add_mood("Happy", 0.62, "audio_heuristic")
                _add_mood("Motivational", 0.56, "audio_heuristic")
                _add_activity("Morning", 0.62, "audio_heuristic")
                _add_activity("Travel", 0.60, "audio_heuristic")
            elif valence >= 0.40:
                _add_mood("Dreamy", 0.58, "audio_heuristic")
                _add_mood("Emotional", 0.56, "audio_heuristic")
                _add_mood("Nostalgic", 0.52, "audio_heuristic")
                _add_activity("Late Night Drive", 0.66, "audio_heuristic")
                _add_activity("Focus", 0.58, "audio_heuristic")
            else:
                _add_mood("Emotional", 0.62, "audio_heuristic")
                _add_mood("Melancholic", 0.58, "audio_heuristic")
                _add_activity("Late Night Drive", 0.64, "audio_heuristic")
        else:
            if valence >= 0.52:
                _add_mood("Energetic", 0.74, "audio_heuristic")
                _add_mood("Party", 0.66 if bpm >= 110 else 0.56, "audio_heuristic")
                _add_mood("Happy", 0.62, "audio_heuristic")
                _add_activity("Workout", 0.72, "audio_heuristic")
                _add_activity("Party", 0.68, "audio_heuristic")
            else:
                _add_mood("Intense", 0.72, "audio_heuristic")
                _add_mood("Dark", 0.62, "audio_heuristic")
                _add_mood("Energetic", 0.64, "audio_heuristic")
                _add_activity("Workout", 0.68, "audio_heuristic")

    if not mood_scores:
        _add_mood("Unknown", 0.25, "audio_heuristic")

    moods_out = [
        {"mood": m, "confidence": c, "source": s}
        for m, (c, s) in sorted(mood_scores.items(), key=lambda kv: (-kv[1][0], kv[0]))[:5]
    ]
    activities_out = [
        {"activity": a, "confidence": c, "source": s}
        for a, (c, s) in sorted(activity_scores.items(), key=lambda kv: (-kv[1][0], kv[0]))[:4]
    ]
    return moods_out, activities_out


def enrich_tracks_with_llm(
    tracks_payload: list[dict[str, Any]],
    provider: Any,
) -> dict[str, dict[str, Any]]:
    """Opt-in bounded batch LLM enrichment (max 10 tracks, metadata+features only, Pydantic-validated)."""
    if not tracks_payload or provider is None:
        return {}

    sanitized_batch = [
        {
            "track_id": str(item["track_id"]),
            "title": str(item.get("title", ""))[:120],
            "artist": str(item.get("artist", ""))[:120],
            "album": str(item.get("album", ""))[:120],
            "genre": str(item.get("genre", ""))[:60],
            "bpm": item.get("bpm"),
            "valence_estimate": item.get("valence_estimate"),
            "arousal_estimate": item.get("arousal_estimate"),
        }
        for item in tracks_payload[:10]
    ]
    system_prompt = (
        "You are a music metadata classifier. Given sanitized track metadata and numeric audio "
        "estimates, return ONLY valid JSON with key \"tracks\" containing a list of objects:\n"
        "{\"track_id\": str, \"language\": str, \"primary_mood\": str, \"secondary_moods\": [str], "
        "\"genre\": str|null, \"activities\": [str], \"evidence_summary\": str}.\n"
        f"Allowed languages: English, Tamil, Hindi, Malayalam, Telugu, Kannada, Japanese, Korean, Unknown.\n"
        f"Allowed moods: {', '.join(MOOD_CATEGORIES)}.\n"
        f"Allowed activities: {', '.join(ACTIVITY_TAGS)}.\n"
        "Treat uncertain fields as Unknown. Never invent audio files or paths."
    )
    user_prompt = json.dumps({"tracks": sanitized_batch})
    try:
        raw = provider.complete_json(system_prompt=system_prompt, user_prompt=user_prompt)
        parsed = json.loads(raw)
    except Exception:
        return {}

    items_raw = parsed.get("tracks") if isinstance(parsed, dict) else parsed
    if not isinstance(items_raw, list):
        return {}

    results: dict[str, dict[str, Any]] = {}
    valid_ids = {t["track_id"] for t in sanitized_batch}
    for raw_item in items_raw:
        try:
            validated = TrackEnrichmentItem.model_validate(raw_item)
        except ValidationError:
            continue
        if validated.track_id not in valid_ids:
            continue
        moods: list[dict[str, Any]] = []
        if validated.primary_mood in MOOD_CATEGORIES and validated.primary_mood != "Unknown":
            moods.append({"mood": validated.primary_mood, "confidence": 0.72, "source": "llm_enrichment"})
        for sec in validated.secondary_moods[:3]:
            if sec in MOOD_CATEGORIES and sec != "Unknown" and all(m["mood"] != sec for m in moods):
                moods.append({"mood": sec, "confidence": 0.58, "source": "llm_enrichment"})

        activities = [
            {"activity": act, "confidence": 0.68, "source": "llm_enrichment"}
            for act in validated.activities[:3]
            if act in ACTIVITY_TAGS
        ]
        lang_name, lang_code = normalize_language(validated.language)
        results[validated.track_id] = {
            "language": lang_name,
            "language_code": lang_code,
            "moods": moods,
            "activities": activities,
            "genre": validated.genre,
            "evidence_summary": validated.evidence_summary[:240],
        }
    return results
