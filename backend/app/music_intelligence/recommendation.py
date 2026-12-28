"""Constraint-aware local music recommendation and mood scoring."""

from __future__ import annotations

import sqlite3
from typing import Any

from app.database import (
    get_feedback_summary,
    get_track_classifications,
    list_user_preferences,
    query_tracks,
)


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
    limit: int = 5,
) -> dict[str, Any]:
    """Score and filter tracks using hard constraints separately from soft preferences."""
    all_tracks = query_tracks(conn, library_id=library_id)
    classifications = get_track_classifications(conn, library_id)
    feedback_summary = get_feedback_summary(conn)
    prefs = list_user_preferences(conn)

    pref_artists = {p["value"].lower() for p in prefs if p["pref_type"] == "preferred_artist"}
    pref_excluded_artists = {p["value"].lower() for p in prefs if p["pref_type"] == "excluded_artist"}
    excluded_artist_terms = {a.strip().lower() for a in (excluded_artists or []) if a.strip()} | pref_excluded_artists
    rejected_set = set(rejected_track_ids or [])

    mood_norm = mood.strip().lower() if mood and mood.strip() else None
    activity_norm = activity.strip().lower() if activity and activity.strip() else None
    artist_norm = artist.strip().lower() if artist and artist.strip() else None
    lang_norm = language.strip().lower() if language and language.strip() else None
    genre_terms = [g.strip().lower() for g in (preferred_genres or []) if g.strip()]

    # Track-level context rejections from persistent feedback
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

    confident_matches: list[dict[str, Any]] = []
    low_confidence_matches: list[dict[str, Any]] = []

    for track in all_tracks:
        tid = str(track["track_id"])
        track_artist = str(track.get("artist") or "")
        track_artist_l = track_artist.lower()
        track_title_l = str(track.get("title") or "").lower()
        track_album_l = str(track.get("album") or "").lower()
        track_path_l = str(track.get("relative_path") or "").lower()

        # Hard constraints
        if tid in rejected_set or tid in context_rejected:
            continue
        if artist_norm and artist_norm not in track_artist_l:
            continue
        if any(ex in track_artist_l for ex in excluded_artist_terms):
            continue
        if lang_norm:
            haystack = f"{track_title_l} {track_album_l} {track_artist_l} {track_path_l}"
            if lang_norm not in haystack:
                continue

        cls = classifications.get(tid, {})
        moods = cls.get("moods", [])
        excluded_moods = {m.lower() for m in cls.get("excluded_moods", [])}
        activities = cls.get("activities", [])

        if mood_norm and mood_norm in excluded_moods:
            continue

        # Soft evidence scoring
        score = 0.0
        reasons: list[str] = []

        if mood_norm:
            matched_m = next((m for m in moods if m["mood"].lower() == mood_norm), None)
            if matched_m:
                human_bonus = 0.25 if matched_m["source"] == "human" else 0.0
                score += 0.45 * float(matched_m["confidence"]) + human_bonus
                reasons.append(f"Matches {matched_m['mood']} mood ({matched_m['source']})")
        elif moods:
            top_m = moods[0]
            if top_m["mood"] != "Unknown":
                score += 0.15 * float(top_m["confidence"])

        if activity_norm:
            matched_a = next((a for a in activities if a["activity"].lower() == activity_norm), None)
            if matched_a:
                score += 0.35 * float(matched_a["confidence"])
                reasons.append(f"Fits {matched_a['activity']} ({matched_a['source']})")

        if genre_terms and any(g in track_album_l or g in track_path_l for g in genre_terms):
            score += 0.12
            reasons.append("Matches preferred genre hint")

        if any(pa in track_artist_l for pa in pref_artists):
            score += 0.10
            reasons.append("Preferred artist")

        fb = feedback_summary.get(tid, {})
        likes = fb.get("good_match", 0) + fb.get("like", 0)
        dislikes = fb.get("not_a_match", 0) + fb.get("dislike", 0)
        if likes > 0:
            score += min(0.15, 0.07 * likes)
            reasons.append("Previously liked")
        if dislikes > 0:
            score -= min(0.30, 0.15 * dislikes)

        # If neither mood nor activity was specified (e.g. artist + preference query), base score is 0.5
        if not mood_norm and not activity_norm:
            score += 0.50
            if not reasons:
                reasons.append("Matches requested criteria")

        confidence = round(max(0.05, min(0.99, score)), 3)
        item = {
            "track_id": tid,
            "title": track["title"],
            "artist": track["artist"],
            "album": track["album"],
            "duration_sec": track["duration_sec"],
            "relative_path": track.get("relative_path", ""),
            "moods": moods,
            "activities": activities,
            "score": round(score, 4),
            "confidence": confidence,
            "reason": "; ".join(reasons) if reasons else "Low-confidence library candidate (limited metadata/analysis)",
            "low_confidence": score < 0.25,
            "analysis_status": cls.get("analysis_status", "pending"),
        }
        if score >= 0.25:
            confident_matches.append(item)
        else:
            low_confidence_matches.append(item)

    confident_matches.sort(key=lambda x: (-x["score"], x["artist"].lower(), x["title"].lower()))
    low_confidence_matches.sort(key=lambda x: (-x["score"], x["artist"].lower(), x["title"].lower()))

    selected = confident_matches[:limit]
    low_conf = low_confidence_matches[: max(0, limit - len(selected))] if len(selected) < limit else []

    return {
        "matches": selected,
        "low_confidence_suggestions": low_conf,
        "total_confident": len(confident_matches),
        "requested_count": limit,
        "matched_count": len(selected),
    }
