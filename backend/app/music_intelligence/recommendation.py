"""Constraint-aware local music recommendation with synonym normalization and evidence separation."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.database import (
    get_feedback_summary,
    get_track_classifications,
    list_user_preferences,
    query_tracks,
)
from app.music_intelligence.mood_classifier import normalize_language
from app.music_intelligence.schemas import (
    ACTIVITY_SYNONYMS,
    ACTIVITY_TAGS,
    MOOD_CATEGORIES,
    MOOD_SYNONYMS,
    RELATED_MOODS,
)


def normalize_mood(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip().lower()
    if cleaned in MOOD_SYNONYMS:
        return MOOD_SYNONYMS[cleaned]
    for cat in MOOD_CATEGORIES:
        if cat.lower() == cleaned:
            return cat
    for syn, target in MOOD_SYNONYMS.items():
        if syn in cleaned:
            return target
    return raw.strip().title()


def normalize_activity(raw: str | None) -> str | None:
    if not raw or not raw.strip():
        return None
    cleaned = raw.strip().lower()
    if cleaned in ACTIVITY_SYNONYMS:
        return ACTIVITY_SYNONYMS[cleaned]
    for act in ACTIVITY_TAGS:
        if act.lower() == cleaned:
            return act
    for syn, target in ACTIVITY_SYNONYMS.items():
        if syn in cleaned:
            return target
    return raw.strip().title()


def recommend_tracks(
    conn: sqlite3.Connection,
    *,
    library_id: int,
    mood: str | None = None,
    activity: str | None = None,
    artist: str | None = None,
    language: str | None = None,
    excluded_artists: list[str] | None = None,
    preferred_genres: list[str] | None = None,
    rejected_track_ids: list[str] | None = None,
    include_related_moods: bool = False,
    include_unknown_language: bool = False,
    limit: int = 5,
) -> dict[str, Any]:
    """Score and filter tracks using persistent language, synonym normalization, and real evidence."""
    all_tracks = query_tracks(conn, library_id=library_id)
    classifications = get_track_classifications(conn, library_id)
    feedback_summary = get_feedback_summary(conn)
    prefs = list_user_preferences(conn)

    pref_artists = {p["value"].lower() for p in prefs if p["pref_type"] == "preferred_artist"}
    pref_excluded_artists = {p["value"].lower() for p in prefs if p["pref_type"] == "excluded_artist"}
    excluded_artist_terms = {a.strip().lower() for a in (excluded_artists or []) if a.strip()} | pref_excluded_artists
    rejected_set = set(rejected_track_ids or [])

    mood_canon = normalize_mood(mood)
    mood_norm = mood_canon.lower() if mood_canon else None
    activity_canon = normalize_activity(activity)
    activity_norm = activity_canon.lower() if activity_canon else None
    artist_norm = artist.strip().lower() if artist and artist.strip() else None

    lang_canon, lang_code_req = normalize_language(language) if language and language.strip() else (None, None)
    if language and language.strip() and lang_canon == "Unknown":
        lang_canon = language.strip().title()

    genre_terms = [g.strip().lower() for g in (preferred_genres or []) if g.strip()]

    context_rejected: set[str] = set()
    if mood_norm or activity_norm:
        rows = conn.execute(
            """
            SELECT track_id, context_mood, context_activity
            FROM recommendation_feedback
            WHERE feedback_type IN ('not_a_match', 'dislike', 'exclude_mood')
            """
        ).fetchall()
        for r in rows:
            cm = (r["context_mood"] or "").strip().lower()
            ca = (r["context_activity"] or "").strip().lower()
            if (mood_norm and cm == mood_norm) or (activity_norm and ca == activity_norm):
                context_rejected.add(str(r["track_id"]))

    related_map: dict[str, float] = {}
    if mood_canon and mood_canon in RELATED_MOODS:
        related_map = {rm.lower(): weight for rm, weight in RELATED_MOODS[mood_canon]}

    strong_matches: list[dict[str, Any]] = []
    related_suggestions: list[dict[str, Any]] = []
    insufficient_evidence: list[dict[str, Any]] = []
    unknown_language_count = 0

    for track in all_tracks:
        tid = str(track["track_id"])
        track_artist = str(track.get("artist") or "")
        track_artist_l = track_artist.lower()
        track_album_l = str(track.get("album") or "").lower()
        track_path_l = str(track.get("relative_path") or track.get("rel_path") or "").lower()

        if tid in rejected_set or tid in context_rejected:
            continue
        if artist_norm and artist_norm not in track_artist_l:
            continue
        if any(ex in track_artist_l for ex in excluded_artist_terms):
            continue

        cls = classifications.get(tid, {})
        track_lang = str(cls.get("language") or "Unknown")
        track_lang_code = str(cls.get("language_code") or "und")
        track_lang_conf = float(cls.get("language_confidence") or 0.0)
        track_lang_src = str(cls.get("language_source") or "unknown")

        is_unknown_lang_candidate = False
        if lang_canon:
            lang_matches = (
                track_lang.lower() == lang_canon.lower()
                or (lang_code_req and lang_code_req != "und" and track_lang_code.lower() == lang_code_req.lower())
            )
            if not lang_matches:
                if track_lang == "Unknown":
                    unknown_language_count += 1
                    if include_unknown_language:
                        is_unknown_lang_candidate = True
                    else:
                        continue
                else:
                    continue

        moods = cls.get("moods", [])
        excluded_moods = {m.lower() for m in cls.get("excluded_moods", [])}
        activities = cls.get("activities", [])

        if mood_norm and mood_norm in excluded_moods:
            continue

        score = 0.0
        classification_conf = 0.0
        reasons: list[str] = []
        is_exact_mood = False
        is_related_mood = False

        if mood_norm:
            matched_m = next((m for m in moods if m["mood"].lower() == mood_norm), None)
            if matched_m:
                is_exact_mood = True
                classification_conf = float(matched_m["confidence"])
                human_bonus = 0.30 if matched_m["source"] == "human" else 0.0
                score += 0.55 * classification_conf + human_bonus
                reasons.append(f"Mood '{matched_m['mood']}' ({matched_m['source']})")
            else:
                best_rel = None
                best_weight = 0.0
                for m in moods:
                    w = related_map.get(m["mood"].lower(), 0.0)
                    if w > best_weight:
                        best_weight = w
                        best_rel = m
                if best_rel is not None:
                    is_related_mood = True
                    classification_conf = float(best_rel["confidence"])
                    score += 0.35 * classification_conf * best_weight
                    reasons.append(f"Related mood '{best_rel['mood']}' (for {mood_canon})")
        elif moods:
            top_m = moods[0]
            if top_m["mood"] != "Unknown":
                classification_conf = float(top_m["confidence"])
                score += 0.15 * classification_conf

        if activity_norm:
            matched_a = next((a for a in activities if a["activity"].lower() == activity_norm), None)
            if matched_a:
                classification_conf = max(classification_conf, float(matched_a["confidence"]))
                score += 0.35 * float(matched_a["confidence"])
                reasons.append(f"Activity '{matched_a['activity']}' ({matched_a['source']})")

        if lang_canon:
            if is_unknown_lang_candidate:
                score *= 0.65
                reasons.append("Language unknown (included by option)")
            else:
                reasons.append(f"Language '{track_lang}' ({track_lang_src})")

        track_genre = str(cls.get("genre") or "").lower()
        if genre_terms and (
            any(g in track_genre or g in track_album_l or g in track_path_l for g in genre_terms)
        ):
            score += 0.12
            reasons.append("Matches preferred genre")

        if any(pa in track_artist_l for pa in pref_artists):
            score += 0.08
            reasons.append("Preferred artist")

        fb = feedback_summary.get(tid, {})
        likes = fb.get("good_match", 0) + fb.get("like", 0)
        dislikes = fb.get("not_a_match", 0) + fb.get("dislike", 0)
        if likes > 0:
            score += min(0.12, 0.06 * likes)
            reasons.append("Confirmed positive feedback")
        if dislikes > 0:
            score -= min(0.30, 0.15 * dislikes)

        if not mood_norm and not activity_norm and (artist_norm or lang_canon):
            score += 0.50
            if not reasons:
                reasons.append("Matches requested criteria")

        relevance = round(max(0.0, min(0.99, score)), 4)
        item = {
            "track_id": tid,
            "title": track["title"],
            "artist": track["artist"],
            "album": track["album"],
            "duration_sec": track["duration_sec"],
            "relative_path": track.get("relative_path") or track.get("rel_path") or "",
            "language": track_lang,
            "language_code": track_lang_code,
            "language_source": track_lang_src,
            "language_confidence": track_lang_conf,
            "moods": moods,
            "activities": activities,
            "score": relevance,
            "confidence": round(classification_conf, 3) if classification_conf > 0 else 0.0,
            "reason": "; ".join(reasons) if reasons else "No mood, activity, or metadata evidence available yet.",
            "low_confidence": relevance < 0.25,
            "analysis_status": cls.get("analysis_status", "pending"),
        }

        if relevance <= 0.0:
            insufficient_evidence.append(item)
        elif is_unknown_lang_candidate:
            if include_unknown_language:
                related_suggestions.append(item)
            else:
                insufficient_evidence.append(item)
        elif mood_norm and is_related_mood and not is_exact_mood:
            related_suggestions.append(item)
        elif relevance >= 0.25:
            strong_matches.append(item)
        else:
            insufficient_evidence.append(item)

    strong_matches.sort(key=lambda x: (-x["score"], x["artist"].lower(), x["title"].lower()))
    related_suggestions.sort(key=lambda x: (-x["score"], x["artist"].lower(), x["title"].lower()))
    insufficient_evidence.sort(key=lambda x: (-x["score"], x["artist"].lower(), x["title"].lower()))

    selected_strong = strong_matches[:limit]
    extra_pool = [
        item
        for item in related_suggestions
        if (include_related_moods or (include_unknown_language and item.get("language") == "Unknown"))
    ]
    if len(selected_strong) < limit and extra_pool:
        combined_matches = [*selected_strong, *extra_pool[: limit - len(selected_strong)]]
    else:
        combined_matches = selected_strong

    return {
        "matches": combined_matches,
        "strong_matches": selected_strong,
        "related_suggestions": related_suggestions[:limit],
        "insufficient_evidence": insufficient_evidence[:limit],
        "low_confidence_suggestions": (related_suggestions + insufficient_evidence)[: max(0, limit - len(combined_matches))],
        "unknown_language_count": unknown_language_count,
        "normalized_mood": mood_canon,
        "normalized_activity": activity_canon,
        "normalized_language": lang_canon,
        "total_confident": len(strong_matches),
        "requested_count": limit,
        "matched_count": len(combined_matches),
    }
