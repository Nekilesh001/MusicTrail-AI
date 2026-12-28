"""Hybrid metadata, local audio-feature, and optional opt-in LLM mood classifier."""

from __future__ import annotations

import json
from typing import Any

from app.music_intelligence.schemas import (
    ACTIVITY_TAGS,
    MOOD_CATEGORIES,
    AudioFeaturesResult,
)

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
) -> dict[str, dict[str, list[dict[str, Any]]]]:
    """Opt-in bounded batch LLM mood/activity enrichment (max 10 tracks, metadata+features only)."""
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
        "estimates, return ONLY valid JSON mapping track_id to {\"moods\": [{\"mood\": str, "
        "\"confidence\": float}], \"activities\": [{\"activity\": str, \"confidence\": float}]}. "
        f"Allowed moods: {', '.join(MOOD_CATEGORIES)}. "
        f"Allowed activities: {', '.join(ACTIVITY_TAGS)}. Max 3 moods and 2 activities per track."
    )
    user_prompt = json.dumps({"tracks": sanitized_batch})
    try:
        raw = provider.complete_json(system_prompt=system_prompt, user_prompt=user_prompt)
        parsed = json.loads(raw)
    except Exception:
        return {}

    if not isinstance(parsed, dict):
        return {}

    results: dict[str, dict[str, list[dict[str, Any]]]] = {}
    valid_ids = {t["track_id"] for t in sanitized_batch}
    for tid, entry in parsed.items():
        if tid not in valid_ids or not isinstance(entry, dict):
            continue
        moods: list[dict[str, Any]] = []
        for m in entry.get("moods", [])[:3]:
            if isinstance(m, dict) and m.get("mood") in MOOD_CATEGORIES:
                conf = float(max(0.2, min(0.9, float(m.get("confidence", 0.6)))))
                moods.append({"mood": str(m["mood"]), "confidence": conf, "source": "llm_enrichment"})
        activities: list[dict[str, Any]] = []
        for a in entry.get("activities", [])[:2]:
            if isinstance(a, dict) and a.get("activity") in ACTIVITY_TAGS:
                conf = float(max(0.2, min(0.9, float(a.get("confidence", 0.6)))))
                activities.append({"activity": str(a["activity"]), "confidence": conf, "source": "llm_enrichment"})
        results[tid] = {"moods": moods, "activities": activities}
    return results
