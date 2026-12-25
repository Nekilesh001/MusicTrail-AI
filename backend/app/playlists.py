"""UTF-8 Extended M3U8 and physical playlist folder preview, creation, atomic replacement, and resolution."""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import uuid
from pathlib import Path
from typing import Any, Literal

from .scanner import SUPPORTED_EXTENSIONS

StorageMode = Literal["reference", "physical_folder"]

WINDOWS_RESERVED_NAMES = {
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}
INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


class InsufficientStorageError(OSError):
    """Raised when available disk space is insufficient for physical playlist copy."""


def validate_playlist_name(name: str) -> str:
    """Validate and normalize a playlist name for safe Windows file/folder creation."""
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


def _validate_playlists_dir(library_root: str | Path) -> tuple[Path, Path]:
    root_candidate = Path(library_root)
    if not root_candidate.exists() or not root_candidate.is_dir():
        raise FileNotFoundError(f"Authorized library root does not exist: {library_root}")

    resolved_root = root_candidate.resolve(strict=True)
    playlists_dir = resolved_root / "Playlists"

    if os.path.lexists(playlists_dir):
        if playlists_dir.is_symlink():
            resolved_playlists = playlists_dir.resolve(strict=True)
            if not resolved_playlists.is_relative_to(resolved_root):
                raise ValueError("Playlists directory symlink escapes authorized library root.")
        resolved_playlists = playlists_dir.resolve(strict=True)
        if not resolved_playlists.is_dir():
            raise ValueError("Playlists path exists and is not a directory.")
        if not resolved_playlists.is_relative_to(resolved_root):
            raise ValueError("Playlists directory escapes authorized library root.")
    else:
        resolved_playlists = playlists_dir

    return resolved_root, resolved_playlists


def resolve_safe_playlist_destination(
    library_root: str | Path,
    name: str,
    storage_mode: StorageMode = "reference",
) -> tuple[str, Path, Path, Path]:
    """Validate and resolve the Playlists directory and target .m3u8 or folder inside library_root."""
    safe_name = validate_playlist_name(name)
    resolved_root, resolved_playlists = _validate_playlists_dir(library_root)

    if storage_mode == "physical_folder":
        target_path = resolved_playlists / safe_name
        if os.path.lexists(target_path):
            if not target_path.is_dir():
                raise ValueError("Target playlist folder path exists and is not a directory.")
            resolved_target = target_path.resolve(strict=True)
            if not resolved_target.is_relative_to(resolved_root):
                raise ValueError("Target playlist folder escapes authorized library root.")
            if not resolved_target.is_relative_to(resolved_playlists):
                raise ValueError("Target playlist folder escapes Playlists directory.")
        return safe_name, resolved_root, resolved_playlists, target_path

    playlist_path = resolved_playlists / f"{safe_name}.m3u8"
    if os.path.lexists(playlist_path):
        if playlist_path.is_dir():
            raise ValueError("Target playlist path is a directory.")
        resolved_file = playlist_path.resolve(strict=True)
        if not resolved_file.is_relative_to(resolved_root):
            raise ValueError("Target playlist file escapes authorized library root.")
        if not resolved_file.is_relative_to(resolved_playlists):
            raise ValueError("Target playlist file escapes Playlists directory.")

    return safe_name, resolved_root, resolved_playlists, playlist_path


def compute_file_fingerprint(file_path: Path) -> str | None:
    """Return SHA-256 hex digest of an existing file, or None if it does not exist."""
    if not os.path.lexists(file_path):
        return None
    if file_path.is_dir():
        return compute_directory_fingerprint(file_path)
    return hashlib.sha256(file_path.read_bytes()).hexdigest()


def compute_directory_fingerprint(dir_path: Path) -> str | None:
    """Return a deterministic SHA-256 manifest fingerprint for a physical playlist folder."""
    if not os.path.lexists(dir_path) or not dir_path.is_dir():
        return None
    h = hashlib.sha256()
    for p in sorted(dir_path.iterdir()):
        if p.is_file():
            st = p.stat()
            h.update(f"{p.name}:{st.st_size}:{st.st_mtime_ns}\n".encode("utf-8"))
    return h.hexdigest()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            chunk = fh.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def build_copy_plan(
    resolved_root: Path,
    tracks: list[dict[str, Any]],
) -> tuple[list[dict[str, Any]], int]:
    """Build deterministic copy plan with conflict-safe filenames and byte total."""
    used_names: set[str] = set()
    plan: list[dict[str, Any]] = []
    total_bytes = 0

    for track in tracks:
        src_rel = str(track["rel_path"])
        src_path = (resolved_root / src_rel).resolve()
        orig_name = Path(src_rel).name
        stem = Path(orig_name).stem
        ext = Path(orig_name).suffix

        candidate = orig_name
        counter = 2
        while candidate.lower() in used_names:
            candidate = f"{stem} ({counter}){ext}"
            counter += 1
        used_names.add(candidate.lower())

        file_size = int(track.get("file_size") or (src_path.stat().st_size if src_path.is_file() else 0))
        total_bytes += file_size
        plan.append(
            {
                "track_id": str(track["track_id"]),
                "src_rel_path": src_rel,
                "dest_filename": candidate,
                "file_size": file_size,
            }
        )

    return plan, total_bytes


def build_playlist_preview(
    library_root: str | Path,
    name: str,
    tracks: list[dict[str, Any]],
    target_count: int,
    *,
    storage_mode: StorageMode = "reference",
    include_m3u8: bool = True,
) -> dict[str, Any]:
    """Build a non-destructive playlist preview, detecting conflicts, storage, and shortfalls."""
    safe_name, resolved_root, _playlists_dir, target_path = (
        resolve_safe_playlist_destination(library_root, name, storage_mode=storage_mode)
    )
    existing_playlist = os.path.lexists(target_path)
    existing_file_fingerprint = (
        compute_file_fingerprint(target_path) if existing_playlist else None
    )
    operation_type = "replace_playlist" if existing_playlist else "create_playlist"

    unique_tracks: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    for track in tracks:
        tid = str(track["track_id"])
        if tid not in seen_ids:
            seen_ids.add(tid)
            unique_tracks.append(track)

    copy_plan: list[dict[str, Any]] = []
    estimated_bytes = 0
    if storage_mode == "physical_folder":
        copy_plan, audio_bytes = build_copy_plan(resolved_root, unique_tracks)
        estimated_bytes = audio_bytes + (4096 if include_m3u8 else 0)
        target_rel_path = f"Playlists/{safe_name}/"
    else:
        target_rel_path = f"Playlists/{safe_name}.m3u8"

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
        "target_rel_path": target_rel_path,
        "storage_mode": storage_mode,
        "include_m3u8": include_m3u8 if storage_mode == "physical_folder" else True,
        "estimated_bytes": estimated_bytes,
        "copy_plan": copy_plan,
        "operation_type": operation_type,
        "existing_playlist": existing_playlist,
        "existing_file_fingerprint": existing_file_fingerprint,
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
    *,
    allow_replace: bool = False,
) -> Path:
    """Atomically write a UTF-8 extended M3U8 playlist under <root>/Playlists/."""
    safe_name, resolved_root, playlists_dir, playlist_path = (
        resolve_safe_playlist_destination(library_root, name, storage_mode="reference")
    )

    playlists_dir.mkdir(parents=True, exist_ok=True)
    resolved_playlists = playlists_dir.resolve(strict=True)
    if not resolved_playlists.is_relative_to(resolved_root):
        raise ValueError("Playlists directory escapes authorized library root.")

    playlist_path = resolved_playlists / f"{safe_name}.m3u8"
    if os.path.lexists(playlist_path) and not allow_replace:
        raise FileExistsError(
            f"Playlist '{safe_name}.m3u8' already exists. Explicit replacement confirmation is required."
        )

    lines: list[str] = ["#EXTM3U"]
    seen_ids: set[str] = set()
    for track in tracks:
        tid = str(track["track_id"])
        if tid in seen_ids:
            continue
        seen_ids.add(tid)

        track_abs = (resolved_root / str(track["rel_path"])).resolve(strict=True)
        if not track_abs.is_relative_to(resolved_root) or not track_abs.is_file():
            raise ValueError(f"Track path is unavailable or escapes library root: {track['rel_path']}")

        rel_from_playlist = os.path.relpath(track_abs, resolved_playlists).replace("\\", "/")
        duration_int = int(round(float(track.get("duration_sec", 0.0))))
        artist = str(track.get("artist", "Unknown Artist")).replace("\n", " ").strip()
        title = str(track.get("title", "Unknown Title")).replace("\n", " ").strip()

        lines.append(f"#EXTINF:{duration_int},{artist} - {title}")
        lines.append(rel_from_playlist)

    content = "\n".join(lines) + "\n"
    tmp_path = resolved_playlists / f".{safe_name}.{uuid.uuid4().hex}.tmp"
    try:
        with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
            fh.write(content)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp_path, playlist_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass

    return playlist_path


def write_physical_playlist_folder(
    library_root: str | Path,
    name: str,
    tracks: list[dict[str, Any]],
    *,
    include_m3u8: bool = True,
    allow_replace: bool = False,
) -> tuple[Path, list[dict[str, Any]]]:
    """Safely copy approved tracks into <root>/Playlists/<Name>/ with integrity checks and rollback."""
    safe_name, resolved_root, playlists_dir, target_dir = (
        resolve_safe_playlist_destination(library_root, name, storage_mode="physical_folder")
    )

    playlists_dir.mkdir(parents=True, exist_ok=True)
    resolved_playlists = playlists_dir.resolve(strict=True)
    if not resolved_playlists.is_relative_to(resolved_root):
        raise ValueError("Playlists directory escapes authorized library root.")

    target_dir = resolved_playlists / safe_name
    if os.path.lexists(target_dir) and not allow_replace:
        raise FileExistsError(
            f"Playlist folder '{safe_name}/' already exists. Explicit replacement confirmation is required."
        )

    copy_plan, total_bytes = build_copy_plan(resolved_root, tracks)
    required_bytes = total_bytes + (4096 if include_m3u8 else 0) + (1024 * 1024)
    free_bytes = shutil.disk_usage(resolved_playlists).free
    if free_bytes < required_bytes:
        raise InsufficientStorageError(
            f"Insufficient disk space: need {required_bytes} bytes, only {free_bytes} bytes available."
        )

    staging_dir = resolved_playlists / f".{safe_name}.{uuid.uuid4().hex}.staging"
    backup_dir = resolved_playlists / f".{safe_name}.{uuid.uuid4().hex}.backup"
    staging_dir.mkdir(parents=True, exist_ok=True)

    track_by_id = {str(t["track_id"]): t for t in tracks}
    m3u8_lines: list[str] = ["#EXTM3U"]
    swapped = False

    try:
        for item in copy_plan:
            src_abs = (resolved_root / item["src_rel_path"]).resolve(strict=True)
            if not src_abs.is_relative_to(resolved_root) or not src_abs.is_file():
                raise ValueError(f"Track file unavailable: {item['src_rel_path']}")

            dest_file = staging_dir / item["dest_filename"]
            src_hash = _sha256_file(src_abs)
            shutil.copy2(src_abs, dest_file)

            if dest_file.stat().st_size != src_abs.stat().st_size:
                raise OSError(f"Copied file size mismatch for {item['dest_filename']}")
            if _sha256_file(dest_file) != src_hash:
                raise OSError(f"Copied file integrity hash mismatch for {item['dest_filename']}")

            t = track_by_id[item["track_id"]]
            duration_int = int(round(float(t.get("duration_sec", 0.0))))
            artist = str(t.get("artist", "Unknown Artist")).replace("\n", " ").strip()
            title = str(t.get("title", "Unknown Title")).replace("\n", " ").strip()
            m3u8_lines.append(f"#EXTINF:{duration_int},{artist} - {title}")
            m3u8_lines.append(item["dest_filename"])

        if include_m3u8:
            m3u8_file = staging_dir / f"{safe_name}.m3u8"
            with m3u8_file.open("w", encoding="utf-8", newline="\n") as fh:
                fh.write("\n".join(m3u8_lines) + "\n")
                fh.flush()
                os.fsync(fh.fileno())

        if os.path.lexists(target_dir):
            os.replace(target_dir, backup_dir)
        try:
            os.replace(staging_dir, target_dir)
            swapped = True
        except Exception:
            if os.path.lexists(backup_dir) and not os.path.lexists(target_dir):
                os.replace(backup_dir, target_dir)
            raise

        if os.path.lexists(backup_dir):
            shutil.rmtree(backup_dir, ignore_errors=True)

    finally:
        if not swapped and staging_dir.exists():
            shutil.rmtree(staging_dir, ignore_errors=True)

    return target_dir, copy_plan


def read_m3u8_playlist(
    library_root: str | Path,
    playlist_name: str,
    db_tracks_by_rel: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Read and resolve either a flat .m3u8 playlist or a physical playlist folder."""
    safe_name = validate_playlist_name(playlist_name)
    resolved_root, resolved_playlists = _validate_playlists_dir(library_root)
    if not resolved_playlists.exists():
        raise FileNotFoundError(f"Playlist not found: {safe_name}")

    flat_m3u8 = resolved_playlists / f"{safe_name}.m3u8"
    folder_dir = resolved_playlists / safe_name

    if os.path.lexists(flat_m3u8) and flat_m3u8.is_file():
        _, _, _, playlist_path = resolve_safe_playlist_destination(
            library_root, safe_name, storage_mode="reference"
        )
        base_dir = resolved_playlists
        rel_path_label = f"Playlists/{safe_name}.m3u8"
        storage_mode: StorageMode = "reference"
    elif os.path.lexists(folder_dir) and folder_dir.is_dir():
        _, _, _, resolved_folder = resolve_safe_playlist_destination(
            library_root, safe_name, storage_mode="physical_folder"
        )
        folder_m3u8 = resolved_folder / f"{safe_name}.m3u8"
        storage_mode = "physical_folder"
        rel_path_label = f"Playlists/{safe_name}/"
        if folder_m3u8.is_file():
            playlist_path = folder_m3u8
            base_dir = resolved_folder
        else:
            # Physical folder created with include_m3u8=False: list audio files directly
            entries = []
            for audio_file in sorted(resolved_folder.iterdir()):
                if audio_file.is_file() and audio_file.suffix.lower() in SUPPORTED_EXTENSIONS:
                    rel_to_root = audio_file.resolve().relative_to(resolved_root).as_posix()
                    entries.append(
                        {
                            "entry_path": audio_file.name,
                            "rel_path": rel_to_root,
                            "exists": True,
                            "within_root": True,
                            "track_id": None,
                            "title": audio_file.stem,
                            "artist": "Copied Track",
                            "duration_sec": 0.0,
                        }
                    )
            return {
                "name": safe_name,
                "rel_path": rel_path_label,
                "storage_mode": storage_mode,
                "entries": entries,
                "total_entries": len(entries),
                "valid_entries": len(entries),
            }
    else:
        raise FileNotFoundError(f"Playlist not found: {safe_name}")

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

        candidate = base_dir / line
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
        "rel_path": rel_path_label,
        "storage_mode": storage_mode,
        "entries": entries,
        "total_entries": len(entries),
        "valid_entries": sum(1 for e in entries if e["exists"]),
    }


def discover_disk_playlists(library_root: str | Path) -> list[dict[str, str]]:
    """Discover both flat .m3u8 playlists and physical playlist folders under <root>/Playlists/."""
    resolved_root = Path(library_root).resolve(strict=True)
    playlists_dir = resolved_root / "Playlists"
    if not playlists_dir.exists() or not playlists_dir.is_dir():
        return []
    resolved_playlists = playlists_dir.resolve(strict=True)
    if not resolved_playlists.is_relative_to(resolved_root):
        return []

    found: dict[str, dict[str, str]] = {}
    for p in sorted(resolved_playlists.iterdir()):
        if p.name.startswith("."):
            continue
        if p.is_file() and p.suffix.lower() == ".m3u8" and p.resolve(strict=True).is_relative_to(resolved_root):
            found[p.stem] = {
                "name": p.stem,
                "rel_path": f"Playlists/{p.name}",
                "storage_mode": "reference",
            }
        elif p.is_dir() and p.resolve(strict=True).is_relative_to(resolved_root):
            found[p.name] = {
                "name": p.name,
                "rel_path": f"Playlists/{p.name}/",
                "storage_mode": "physical_folder",
            }
    return list(found.values())
