"""Multi-feature local track similarity ranking with tempo half/double-time handling."""

from __future__ import annotations

import math
import sqlite3
from typing import Any

from app.database import (
    get_feedback_summary,
    get_track_audio_features,
    get_track_classifications,
    list_user_preferences,
    query_tracks,
)

DEFAULT_SIMILARITY_WEIGHTS: dict[str, float] = {
    "audio_features": 0.35,
    "mood": 0.25,
    "energy_valence": 0.15,
    "tempo": 0.10,
    "genre": 0.10,
    "user_preference": 0.05,
}


def _cosine_sim(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return max(0.0, min(1.0, dot / (na * nb)))


def _tempo_similarity(bpm1: float | None, bpm2: float | None) -> float | None:
    if not bpm1 or not bpm2 or bpm1 <= 0 or bpm2 <= 0:
        return None
    diffs = [
        abs(bpm1 - bpm2) / max(bpm1, bpm2),
        abs(bpm1 - bpm2 * 2.0) / max(bpm1, bpm2 * 2.0),
        abs(bpm1 * 2.0 - bpm2) / max(bpm1 * 2.0, bpm2),
    ]
    best = min(diffs)
    return max(0.0, min(1.0, 1.0 - best * 1.5))


def _audio_vector(feat: dict[str, Any] | None) -> list[float] | None:
    if not feat or feat.get("analysis_status") != "completed":
        return None
    rms = float(feat.get("rms_energy") or 0.0) / 0.2
    cent = float(feat.get("spectral_centroid") or 0.0) / 5000.0
    roll = float(feat.get("spectral_rolloff") or 0.0) / 10000.0
    onset = float(feat.get("onset_strength") or 0.0) / 4.0
    rhythm = float(feat.get("rhythmic_activity") or 0.0) / 3.0
    dyn = float(feat.get("dynamic_range") or 0.0) / 0.25
    vec = [rms, cent, roll, onset, rhythm, dyn]
    if all(v == 0.0 for v in vec):
        return None
    return vec


def find_similar_tracks(
    conn: sqlite3.Connection,
    *,
    library_id: int,
    seed_track_id: str,
    limit: int = 5,
    weights: dict[str, float] | None = None,
    rejected_track_ids: list[str] | None = None,
    excluded_artists: list[str] | None = None,
    diverse: bool = True,
    more_emotional: bool = False,
    less_energetic: bool = False,
) -> dict[str, Any]:
    """Rank similar local tracks using renormalized multi-feature similarity weights."""
    w = {**DEFAULT_SIMILARITY_WEIGHTS, **(weights or {})}
    all_tracks = query_tracks(conn, library_id=library_id)
    cls_map = get_track_classifications(conn, library_id)
    fb_map = get_feedback_summary(conn)
    prefs = list_user_preferences(conn)
    pref_artists = {p["value"].lower() for p in prefs if p["pref_type"] == "preferred_artist"}
    excluded_set = {a.strip().lower() for a in (excluded_artists or []) if a.strip()}
    excluded_set |= {p["value"].lower() for p in prefs if p["pref_type"] == "excluded_artist"}
    rejected_set = set(rejected_track_ids or []) | {seed_track_id}

    seed_track = next((t for t in all_tracks if str(t["track_id"]) == seed_track_id), None)
    if not seed_track:
        return {"matches": [], "requested_count": limit, "matched_count": 0, "remaining_count": limit}

    seed_cls = cls_map.get(seed_track_id, {})
    seed_feat = get_track_audio_features(conn, seed_track_id)
    seed_vec = _audio_vector(seed_feat)
    seed_moods = {
        m["mood"].lower(): float(m["confidence"])
        for m in seed_cls.get("moods", [])
        if m.get("mood") != "Unknown"
    }
    seed_acts = {a["activity"].lower() for a in seed_cls.get("activities", [])}
    seed_genre = str(seed_cls.get("genre") or "").strip().lower()
    seed_bpm = float(seed_feat["bpm"]) if seed_feat and seed_feat.get("bpm") else None
    seed_val = seed_cls.get("valence_estimate")
    seed_aro = seed_cls.get("arousal_estimate")
    seed_sig = (str(seed_track.get("title", "")).lower(), str(seed_track.get("artist", "")).lower())

    candidates: list[dict[str, Any]] = []
    for tr in all_tracks:
        tid = str(tr["track_id"])
        if tid in rejected_set:
            continue
        artist_l = str(tr.get("artist") or "").lower()
        if any(ex in artist_l for ex in excluded_set):
            continue
        # Exclude duplicate recordings of the seed track
        if (str(tr.get("title", "")).lower(), artist_l) == seed_sig:
            continue

        c_cls = cls_map.get(tid, {})
        c_feat = get_track_audio_features(conn, tid)
        c_vec = _audio_vector(c_feat)

        active_scores: dict[str, float] = {}
        reasons: list[str] = []

        # 1. Audio feature similarity (35%)
        if seed_vec is not None and c_vec is not None:
            sim_audio = _cosine_sim(seed_vec, c_vec)
            active_scores["audio_features"] = sim_audio
            if sim_audio >= 0.7:
                reasons.append(f"Audio profile similarity ({sim_audio:.2f})")

        # 2. Multi-mood & activity similarity (25%)
        c_moods = {
            m["mood"].lower(): float(m["confidence"])
            for m in c_cls.get("moods", [])
            if m.get("mood") != "Unknown"
        }
        c_acts = {a["activity"].lower() for a in c_cls.get("activities", [])}
        if seed_moods and c_moods:
            union_m = set(seed_moods) | set(c_moods)
            inter_m = set(seed_moods) & set(c_moods)
            mood_sim = len(inter_m) / len(union_m) if union_m else 0.0
            if seed_acts and c_acts:
                act_sim = len(seed_acts & c_acts) / len(seed_acts | c_acts)
                mood_sim = 0.75 * mood_sim + 0.25 * act_sim
            active_scores["mood"] = mood_sim
            if inter_m:
                reasons.append(f"Shared moods: {', '.join(sorted(inter_m))}")

        # 3. Energy & valence similarity (15%)
        c_val = c_cls.get("valence_estimate")
        c_aro = c_cls.get("arousal_estimate")
        if seed_val is not None and seed_aro is not None and c_val is not None and c_aro is not None:
            ev_sim = max(0.0, 1.0 - (abs(float(seed_val) - float(c_val)) + abs(float(seed_aro) - float(c_aro))) / 2.0)
            active_scores["energy_valence"] = ev_sim

        # 4. Tempo similarity with half/double-time handling (10%)
        c_bpm = float(c_feat["bpm"]) if c_feat and c_feat.get("bpm") else None
        t_sim = _tempo_similarity(seed_bpm, c_bpm)
        if t_sim is not None:
            active_scores["tempo"] = t_sim
            if t_sim >= 0.8:
                reasons.append(f"Compatible tempo ({c_bpm:.0f} BPM)")

        # 5. Genre similarity (10%)
        c_genre = str(c_cls.get("genre") or "").strip().lower()
        if seed_genre and c_genre:
            g_sim = 1.0 if seed_genre == c_genre or seed_genre in c_genre or c_genre in seed_genre else 0.0
            active_scores["genre"] = g_sim
            if g_sim > 0:
                reasons.append(f"Genre: {c_cls.get('genre')}")

        # 6. User preferences & feedback (5%)
        pref_score = 0.0
        if any(pa in artist_l for pa in pref_artists):
            pref_score += 0.6
        fb = fb_map.get(tid, {})
        if fb.get("good_match", 0) + fb.get("like", 0) > 0:
            pref_score += 0.4
        if fb.get("not_a_match", 0) + fb.get("dislike", 0) > 0:
            pref_score -= 0.5
        if pref_score != 0.0:
            active_scores["user_preference"] = max(0.0, min(1.0, pref_score))

        if not active_scores:
            continue

        total_w = sum(w[k] for k in active_scores)
        score = sum(w[k] * v for k, v in active_scores.items()) / total_w if total_w > 0 else 0.0

        # Modifier nudges ("more emotional", "less energetic")
        if more_emotional and ("emotional" in c_moods or "sad" in c_moods or "melancholic" in c_moods):
            score = min(0.99, score + 0.12)
            reasons.append("Boosted for emotional mood")
        if less_energetic and c_aro is not None and float(c_aro) < 0.45:
            score = min(0.99, score + 0.10)
            reasons.append("Lower arousal/energy")

        if score < 0.20:
            continue

        candidates.append(
            {
                "track_id": tid,
                "title": tr["title"],
                "artist": tr["artist"],
                "album": tr["album"],
                "duration_sec": tr["duration_sec"],
                "relative_path": tr.get("rel_path") or "",
                "language": c_cls.get("language", "Unknown"),
                "moods": c_cls.get("moods", []),
                "activities": c_cls.get("activities", []),
                "score": round(score, 4),
                "confidence": round(max((m["confidence"] for m in c_cls.get("moods", [])), default=0.0), 3),
                "reason": "; ".join(reasons) if reasons else "Multi-feature similarity match",
                "low_confidence": score < 0.35,
            }
        )

    candidates.sort(key=lambda x: (-x["score"], x["artist"].lower(), x["title"].lower()))

    if diverse and len(candidates) > limit:
        # Promote artist diversity first, then fill remaining slots
        selected: list[dict[str, Any]] = []
        seen_artists: set[str] = set()
        remainder: list[dict[str, Any]] = []
        for cand in candidates:
            art = str(cand["artist"]).lower()
            if art not in seen_artists and len(selected) < limit:
                selected.append(cand)
                seen_artists.add(art)
            else:
                remainder.append(cand)
        if len(selected) < limit:
            selected.extend(remainder[: limit - len(selected)])
    else:
        selected = candidates[:limit]

    return {
        "matches": selected,
        "requested_count": limit,
        "matched_count": len(selected),
        "remaining_count": max(0, limit - len(selected)),
        "total_candidates": len(candidates),
    }
