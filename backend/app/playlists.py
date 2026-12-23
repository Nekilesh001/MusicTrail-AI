"""UTF-8 Extended M3U8 playlist preview, creation, and resolution."""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def validate_playlist_name(name: str) -> str:
    """Validate and normalize a playlist name for safe Windows file creation."""
    cleaned = name.strip()
    if not cleaned:
        raise ValueError("Playlist name cannot be empty.")
    if cleaned in {".", ".."} or ".." in cleaned:
        raise ValueError("Playlist name cannot contain path traversal.")
    if INVALID_FILENAME_CHARS.search(cleaned):
        raise ValueError("Playlist name contains invalid filename characters.")
    if cleaned.rstrip(" .").upper() in WINDOWS_RESERVED_NAMES:
        raise ValueError("Playlist name is a reserved Windows device name.")
    if cleaned.endswith(".") or cleaned.endswith(" "):
        cleaned = cleaned.rstrip(" .")
    if not cleaned:
        raise ValueError("Playlist name cannot be empty.")
    return cleaned


def build_playlist_preview(
    name: str,
    tracks: list[dict[str, Any]],
    target_count: int,
) -> dict[str, Any]:
    """Build a non-destructive playlist preview and detect any shortfall."""
    safe_name = validate_playlist_name(name)
    unique_tracks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for track in tracks:
        tid = str(track["track_id"])
        if tid not in seen_ids:
            seen_ids.add(tid)
            unique_tracks.append(track)

    matched_count = len(unique_tracks)
    shortfall = max(0, target_count - matched_count)
    options: list[str] = []
    if shortfall > 0:
        options = [
            f"Create playlist with {matched_count} available track(s)",
            "Adjust filter or select additional tracks",
            "Cancel",
        ]

    return {
        "name": safe_name,
        "target_rel_path": f"Playlists/{safe_name}.m3u8",
        "requested_count": target_count,
        "matched_count": matched_count,
        "shortfall": shortfall,
        "options": options,
        "tracks": unique_tracks,
    }


def write_m3u8_playlist(
    library_root: str | Path,
    name: str,
    tracks: list[dict[str, Any]],
) -> Path:
    """Write a UTF-8 extended M3U8 playlist with relative paths under <root>/Playlists/."""
    safe_name = validate_playlist_name(name)
    resolved_root = Path(library_root).resolve(strict=True)
    playlists_dir = resolved_root / "Playlists"
    playlists_dir.mkdir(parents=True, exist_ok=True)

    playlist_path = (playlists_dir / f"{safe_name}.m3u8").resolve()
    if not playlist_path.is_relative_to(playlists_dir.resolve()):
        raise ValueError("Resolved playlist path escaped Playlists directory.")

    lines: list[str] = ["#EXTM3U"]
    seen_ids: set[str] = set()
    for track in tracks:
        tid = str(track["track_id"])
        if tid in seen_ids:
            continue
        seen_ids.add(tid)

        track_abs = (resolved_root / str(track["rel_path"])).resolve(strict=True)
        if not track_abs.is_relative_to(resolved_root):
            raise ValueError(f"Track path escapes library root: {track['rel_path']}")

        rel_from_playlist = os.path.relpath(track_abs, playlists_dir).replace("\\", "/")
        duration_int = int(round(float(track.get("duration_sec", 0.0))))
        artist = str(track.get("artist", "Unknown Artist")).replace("\n", " ").strip()
        title = str(track.get("title", "Unknown Title")).replace("\n", " ").strip()

        lines.append(f"#EXTINF:{duration_int},{artist} - {title}")
        lines.append(rel_from_playlist)

    content = "\n".join(lines) + "\n"
    playlist_path.write_text(content, encoding="utf-8")
    return playlist_path


def read_m3u8_playlist(
    library_root: str | Path,
    playlist_name: str,
    db_tracks_by_rel: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read and resolve a UTF-8 M3U8 playlist under <root>/Playlists/."""
    safe_name = validate_playlist_name(playlist_name)
    resolved_root = Path(library_root).resolve(strict=True)
    playlists_dir = (resolved_root / "Playlists").resolve()
    playlist_path = (playlists_dir / f"{safe_name}.m3u8").resolve()

    if not playlist_path.is_relative_to(playlists_dir):
        raise ValueError("Invalid playlist path.")
    if not playlist_path.exists():
        raise FileNotFoundError(f"Playlist not found: {safe_name}.m3u8")

    raw_lines = playlist_path.read_text(encoding="utf-8").splitlines()
    entries: list[dict[str, Any]] = []
    pending_meta: dict[str, Any] | None = None

    for raw_line in raw_lines:
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("#EXTM3U"):
            continue
        if line.startswith("#EXTINF:"):
            meta_body = line[len("#EXTINF:") :]
            duration_str, _, display = meta_body.partition(",")
            try:
                duration_sec = float(duration_str.strip())
            except ValueError:
                duration_sec = 0.0
            artist, _, title = display.partition(" - ")
            pending_meta = {
                "duration_sec": duration_sec,
                "artist": artist.strip() if title else "Unknown Artist",
                "title": title.strip() if title else display.strip(),
            }
            continue
        if line.startswith("#"):
            continue

        candidate = (playlists_dir / line)
        exists = False
        within_root = False
        rel_to_root = ""
        try:
            resolved_entry = candidate.resolve(strict=True)
            within_root = resolved_entry.is_relative_to(resolved_root)
            if within_root:
                exists = resolved_entry.is_file()
                rel_to_root = resolved_entry.relative_to(resolved_root).as_posix()
        except OSError:
            exists = False

        matched_db = (db_tracks_by_rel or {}).get(rel_to_root) if within_root else None
        meta = pending_meta or {}
        pending_meta = None

        entries.append(
            {
                "entry_path": line,
                "rel_path": rel_to_root or line,
                "exists": exists and within_root,
                "within_root": within_root,
                "track_id": matched_db["track_id"] if matched_db else None,
                "title": matched_db["title"] if matched_db else meta.get("title", Path(line).stem),
                "artist": matched_db["artist"] if matched_db else meta.get("artist", "Unknown Artist"),
                "duration_sec": matched_db["duration_sec"] if matched_db else meta.get("duration_sec", 0.0),
            }
        )

    return {
        "name": safe_name,
        "rel_path": f"Playlists/{safe_name}.m3u8",
        "entries": entries,
        "total_entries": len(entries),
        "valid_entries": sum(1 for e in entries if e["exists"]),
    }


def discover_disk_playlists(library_root: str | Path) -> list[dict[str, str]]:
    """Discover existing .m3u8 files under <root>/Playlists/."""
    resolved_root = Path(library_root).resolve(strict=True)
    playlists_dir = resolved_root / "Playlists"
    if not playlists_dir.exists() or not playlists_dir.is_dir():
        return []
    found: list[dict[str, str]] = []
    for p in sorted(playlists_dir.glob("*.m3u8")):
        if p.is_file():
            found.append(
                {
                    "name": p.stem,
                    "rel_path": f"Playlists/{p.name}",
                }
            )
    return found
