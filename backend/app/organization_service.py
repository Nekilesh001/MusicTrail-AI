"""Intelligent music organization proposals, approval execution, and undo."""

from __future__ import annotations

import json
import os
import shutil
import sqlite3
import uuid
from pathlib import Path
from typing import Any

from app.database import (
    get_library_by_id,
    list_user_preferences,
    utc_now_iso,
)
from app.music_intelligence.audio_features import extract_audio_features
from app.music_intelligence.metadata import extract_extended_metadata
from app.music_intelligence.mood_classifier import classify_track_hybrid
from app.playlists import validate_playlist_name


def _safe_folder_segment(name: str, fallback: str = "Unknown") -> str:
    cleaned = "".join(c for c in name.strip() if c not in '<>:"/\\|?*').strip(". ")
    return cleaned[:80] or fallback


def build_organization_proposal(
    conn: sqlite3.Connection,
    *,
    inbox_id: str,
    library_id: int,
    strategy: str = "artist",
    storage_mode: str = "reference",
    custom_playlist: str | None = None,
) -> dict[str, Any]:
    """Run the 12-step intelligence pipeline and create a pending organization proposal."""
    row = conn.execute("SELECT * FROM inbox_items WHERE inbox_id = ?", (inbox_id,)).fetchone()
    if not row:
        raise ValueError(f"Inbox item '{inbox_id}' not found.")
    lib = get_library_by_id(conn, library_id)
    if not lib:
        raise ValueError(f"Library {library_id} not found.")

    lib_root = Path(lib["root_path"]).resolve()
    src_path = Path(str(row["file_path"])).resolve()
    if not src_path.is_file():
        raise FileNotFoundError(f"Audio file is missing: {src_path}")

    # Steps 1-7: metadata, language hint, audio features, mood, preferences
    ext_meta = extract_extended_metadata(src_path)
    stat = src_path.stat()
    features = extract_audio_features(
        track_id=inbox_id,
        file_path=src_path,
        file_size=int(stat.st_size),
        mtime_ns=int(stat.st_mtime_ns),
    )
    track_dict = {
        "title": row["title"],
        "artist": row["artist"],
        "album": row["album"],
    }
    moods, activities = classify_track_hybrid(track_dict, ext_meta, features)
    prefs = list_user_preferences(conn)
    pref_artists = {p["value"].lower() for p in prefs if p["pref_type"] == "preferred_artist"}

    top_mood = moods[0]["mood"] if moods else "Unknown"
    top_conf = float(moods[0]["confidence"]) if moods else 0.25
    top_activity = activities[0]["activity"] if activities else "Relaxation"
    language = ext_meta.get("language") or "Unspecified"
    genre = ext_meta.get("genre") or "General"

    # Step 8: Determine folder/playlist assignments
    artist_seg = _safe_folder_segment(str(row["artist"]), "Unknown Artist")
    album_seg = _safe_folder_segment(str(row["album"]), "Unknown Album")
    lang_seg = _safe_folder_segment(language, "Unspecified")

    if strategy == "language":
        rel_folder = Path("Organized") / lang_seg / artist_seg
        playlist_name = validate_playlist_name(f"{lang_seg} Mix")
    elif strategy == "album":
        rel_folder = Path("Organized") / artist_seg / album_seg
        playlist_name = validate_playlist_name(album_seg)
    elif strategy == "genre":
        rel_folder = Path("Organized") / _safe_folder_segment(genre, "General")
        playlist_name = validate_playlist_name(genre)
    elif strategy == "mood":
        rel_folder = Path("Organized") / _safe_folder_segment(top_mood, "Unknown")
        playlist_name = validate_playlist_name(f"{top_mood} Mix")
    elif strategy == "activity":
        rel_folder = Path("Organized") / _safe_folder_segment(top_activity, "Relaxation")
        playlist_name = validate_playlist_name(top_activity)
    elif strategy == "custom_playlist" and custom_playlist:
        playlist_name = validate_playlist_name(custom_playlist)
        rel_folder = Path("Playlists") / playlist_name
    else:
        rel_folder = Path("Organized") / artist_seg / album_seg
        playlist_name = validate_playlist_name(artist_seg)

    proposed_path = (lib_root / rel_folder / src_path.name).resolve()
    if not proposed_path.is_relative_to(lib_root):
        raise ValueError("Proposed path escapes authorized library root.")

    playlist_assignments = [playlist_name]
    if top_mood != "Unknown" and f"{top_mood} Mix" not in playlist_assignments:
        playlist_assignments.append(f"{top_mood} Mix")

    estimated_additional_bytes = int(stat.st_size) if storage_mode == "physical_folder" else 0
    reason_parts = [f"Strategy: {strategy}", f"Mood: {top_mood} ({int(top_conf * 100)}%)"]
    if str(row["artist"]).lower() in pref_artists:
        reason_parts.append("Preferred artist")

    op_id = f"org-{uuid.uuid4().hex[:10]}"
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO organization_history (
            op_id, inbox_id, library_id, strategy, original_path, proposed_path,
            playlist_assignments_json, storage_mode, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
        """,
        (
            op_id,
            inbox_id,
            library_id,
            strategy,
            str(src_path),
            str(proposed_path),
            json.dumps(playlist_assignments),
            storage_mode,
            now,
        ),
    )
    conn.commit()

    return {
        "op_id": op_id,
        "inbox_id": inbox_id,
        "library_id": library_id,
        "strategy": strategy,
        "storage_mode": storage_mode,
        "original_path": str(src_path),
        "proposed_path": str(proposed_path),
        "playlist_assignments": playlist_assignments,
        "estimated_additional_bytes": estimated_additional_bytes,
        "duplicate_status": row["status"] == "duplicate",
        "classification_reason": "; ".join(reason_parts),
        "confidence": top_conf,
        "moods": moods,
        "activities": activities,
        "status": "pending",
    }


def apply_organization_proposal(
    conn: sqlite3.Connection,
    *,
    op_id: str,
    approved: bool,
) -> dict[str, Any]:
    """Execute or reject a pending organization proposal, preserving original files."""
    row = conn.execute("SELECT * FROM organization_history WHERE op_id = ?", (op_id,)).fetchone()
    if not row:
        raise ValueError(f"Organization operation '{op_id}' not found.")
    if row["status"] != "pending":
        raise ValueError(f"Operation '{op_id}' is not pending (status: {row['status']}).")

    if not approved:
        conn.execute("UPDATE organization_history SET status = 'rejected' WHERE op_id = ?", (op_id,))
        conn.commit()
        return {"op_id": op_id, "status": "rejected"}

    lib = get_library_by_id(conn, int(row["library_id"]))
    if not lib:
        raise ValueError("Target library not found.")
    lib_root = Path(lib["root_path"]).resolve()
    src_path = Path(str(row["original_path"])).resolve()
    dest_path = Path(str(row["proposed_path"])).resolve()
    if not dest_path.is_relative_to(lib_root):
        raise ValueError("Destination escapes authorized library root.")
    if not src_path.is_file():
        raise FileNotFoundError(f"Original audio file missing: {src_path}")

    playlists_dir = (lib_root / "Playlists").resolve()
    playlists_dir.mkdir(parents=True, exist_ok=True)
    assignments = json.loads(str(row["playlist_assignments_json"]))

    # Copy if physical_folder or if destination differs and user requested organized copy (preserve original!)
    if row["storage_mode"] == "physical_folder":
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        if not dest_path.exists() and src_path != dest_path:
            shutil.copy2(src_path, dest_path)
        ref_target = dest_path
    else:
        ref_target = src_path

    # Append reference entry to each assigned M3U8 playlist without overwriting existing entries
    for pl_name in assignments:
        safe_pl = validate_playlist_name(str(pl_name))
        m3u_path = (playlists_dir / f"{safe_pl}.m3u8").resolve()
        rel_entry = os.path.relpath(ref_target, start=playlists_dir).replace("\\", "/")
        existing_lines: list[str] = []
        if m3u_path.exists():
            existing_lines = m3u_path.read_text(encoding="utf-8").splitlines()
        else:
            existing_lines = ["#EXTM3U"]
        if rel_entry not in existing_lines:
            existing_lines.append(f"#EXTINF:-1,{src_path.stem}")
            existing_lines.append(rel_entry)
            m3u_path.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")

    conn.execute("UPDATE organization_history SET status = 'applied' WHERE op_id = ?", (op_id,))
    if row["inbox_id"]:
        conn.execute(
            "UPDATE inbox_items SET status = 'organized', assigned_playlists_json = ? WHERE inbox_id = ?",
            (json.dumps(assignments), row["inbox_id"]),
        )
    conn.commit()
    return {
        "op_id": op_id,
        "status": "applied",
        "playlist_assignments": assignments,
        "preserved_original": True,
    }


def undo_organization(conn: sqlite3.Connection, *, op_id: str) -> dict[str, Any]:
    """Undo an applied organization operation safely without touching original source files."""
    row = conn.execute("SELECT * FROM organization_history WHERE op_id = ?", (op_id,)).fetchone()
    if not row:
        raise ValueError(f"Operation '{op_id}' not found.")
    if row["status"] != "applied":
        raise ValueError("Only applied operations can be undone.")

    dest_path = Path(str(row["proposed_path"])).resolve()
    src_path = Path(str(row["original_path"])).resolve()
    if row["storage_mode"] == "physical_folder" and dest_path != src_path and dest_path.exists():
        dest_path.unlink()

    conn.execute("UPDATE organization_history SET status = 'undone' WHERE op_id = ?", (op_id,))
    if row["inbox_id"]:
        conn.execute(
            "UPDATE inbox_items SET status = 'unorganized', assigned_playlists_json = '[]' WHERE inbox_id = ?",
            (row["inbox_id"],),
        )
    conn.commit()
    return {"op_id": op_id, "status": "undone"}


def list_organization_history(conn: sqlite3.Connection, limit: int = 50) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM organization_history ORDER BY created_at DESC LIMIT ?",
        (limit,),
    ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["playlist_assignments"] = json.loads(d.pop("playlist_assignments_json"))
        out.append(d)
    return out
