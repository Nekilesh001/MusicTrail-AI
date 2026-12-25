"""Read-only recursive local music library scanner."""

from __future__ import annotations

import hashlib
import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import mutagen

SUPPORTED_EXTENSIONS = {".mp3", ".flac", ".wav", ".ogg", ".opus"}
UNSUPPORTED_AUDIO_EXTENSIONS = {
    ".aac",
    ".m4a",
    ".wma",
    ".aiff",
    ".aif",
    ".alac",
    ".ape",
    ".mpc",
    ".wv",
}
TEMP_DOWNLOAD_EXTENSIONS = {".part", ".crdownload", ".tmp", ".download"}
EXCLUDED_DIR_NAMES = {
    "$recycle.bin",
    "system volume information",
    "program files",
    "program files (x86)",
    "windows",
    "appdata",
    "node_modules",
    ".git",
    "__pycache__",
    ".venv",
    "venv",
}


@dataclass
class ScanReport:
    """Summary of a read-only library scan."""

    root_path: str
    total_files_discovered: int = 0
    audio_files_discovered: int = 0
    tracks: list[dict[str, Any]] = field(default_factory=list)
    unsupported_files: list[dict[str, str]] = field(default_factory=list)
    corrupt_files: list[dict[str, str]] = field(default_factory=list)
    permission_errors: list[dict[str, str]] = field(default_factory=list)
    skipped_items: list[dict[str, str]] = field(default_factory=list)
    duration_ms: int = 0


def compute_track_id(resolved_root: Path, rel_posix_path: str) -> str:
    """Compute a deterministic, stable track ID from root and relative path."""
    payload = f"{resolved_root.as_posix().lower()}:{rel_posix_path}".encode("utf-8")
    return hashlib.sha256(payload).hexdigest()[:24]


def _is_within_root(candidate: Path, resolved_root: Path) -> bool:
    """Return True if candidate resolves inside resolved_root."""
    try:
        resolved_candidate = candidate.resolve(strict=True)
        return resolved_candidate.is_relative_to(resolved_root)
    except OSError:
        return False


def _first_tag(tags: Any, keys: tuple[str, ...], default: str) -> str:
    """Extract the first non-empty string tag from mutagen tags."""
    if not tags:
        return default
    for key in keys:
        val = tags.get(key)
        if val is None:
            continue
        if isinstance(val, (list, tuple)):
            for item in val:
                text = str(item).strip()
                if text:
                    return text
        else:
            text = str(val).strip()
            if text:
                return text
    return default


def _extract_metadata(file_path: Path) -> tuple[str, str, str, float]:
    """Read audio metadata safely using mutagen without modifying the file."""
    audio = None
    try:
        audio = mutagen.File(str(file_path), easy=True)
    except Exception:
        audio = None

    if audio is None:
        audio = mutagen.File(str(file_path), easy=False)
    if audio is None:
        raise ValueError("Unrecognized or corrupt audio stream")

    duration = 0.0
    if getattr(audio, "info", None) is not None:
        duration = float(getattr(audio.info, "length", 0.0) or 0.0)

    tags = getattr(audio, "tags", None)
    fallback_title = file_path.stem
    title = _first_tag(tags, ("title", "TIT2"), fallback_title)
    artist = _first_tag(tags, ("artist", "TPE1", "albumartist", "TPE2"), "Unknown Artist")
    album = _first_tag(tags, ("album", "TALB"), "Unknown Album")
    return title, artist, album, round(duration, 3)


def scan_directory(root_dir: str | Path) -> ScanReport:
    """Perform a read-only recursive scan of root_dir for supported audio files."""
    start_ns = time.perf_counter_ns()
    root_path = Path(root_dir)
    if not root_path.exists() or not root_path.is_dir():
        raise FileNotFoundError(f"Library root does not exist or is not a directory: {root_dir}")

    resolved_root = root_path.resolve(strict=True)
    report = ScanReport(root_path=str(resolved_root))
    visited_dirs: set[Path] = set()

    def _walk(current_dir: Path) -> None:
        try:
            resolved_dir = current_dir.resolve(strict=True)
        except OSError as exc:
            report.skipped_items.append({"path": str(current_dir), "reason": f"resolve_error: {exc}"})
            return

        if not resolved_dir.is_relative_to(resolved_root):
            report.skipped_items.append({"path": str(current_dir), "reason": "outside_allowed_root"})
            return

        if resolved_dir in visited_dirs:
            return
        visited_dirs.add(resolved_dir)

        try:
            entries = list(os.scandir(resolved_dir))
        except PermissionError as exc:
            report.permission_errors.append({"path": str(resolved_dir), "reason": f"permission_error: {exc}"})
            return
        except OSError as exc:
            report.skipped_items.append({"path": str(resolved_dir), "reason": f"io_error: {exc}"})
            return

        for entry in entries:
            entry_path = Path(entry.path)
            name_lower = entry.name.lower()

            try:
                is_symlink = entry.is_symlink()
            except OSError:
                is_symlink = False

            if is_symlink and not _is_within_root(entry_path, resolved_root):
                report.skipped_items.append(
                    {"path": entry.path, "reason": "symlink_outside_allowed_root"}
                )
                continue

            try:
                is_dir = entry.is_dir(follow_symlinks=True)
            except OSError as exc:
                report.skipped_items.append({"path": entry.path, "reason": f"stat_error: {exc}"})
                continue

            if is_dir:
                if name_lower in EXCLUDED_DIR_NAMES:
                    report.skipped_items.append({"path": entry.path, "reason": "excluded_directory"})
                    continue
                if resolved_dir == resolved_root and name_lower == "playlists":
                    report.skipped_items.append({"path": entry.path, "reason": "managed_playlists_directory"})
                    continue
                if not _is_within_root(entry_path, resolved_root):
                    report.skipped_items.append(
                        {"path": entry.path, "reason": "junction_outside_allowed_root"}
                    )
                    continue
                _walk(entry_path)
                continue

            # Regular file checks
            report.total_files_discovered += 1
            if not _is_within_root(entry_path, resolved_root):
                report.skipped_items.append({"path": entry.path, "reason": "outside_allowed_root"})
                continue

            ext = entry_path.suffix.lower()
            if ext in TEMP_DOWNLOAD_EXTENSIONS:
                report.skipped_items.append({"path": entry.path, "reason": "temporary_download"})
                continue

            try:
                rel_posix = entry_path.resolve(strict=True).relative_to(resolved_root).as_posix()
            except (OSError, ValueError) as exc:
                report.skipped_items.append({"path": entry.path, "reason": f"relpath_error: {exc}"})
                continue

            if ext in UNSUPPORTED_AUDIO_EXTENSIONS:
                report.audio_files_discovered += 1
                report.unsupported_files.append({"rel_path": rel_posix, "ext": ext})
                continue

            if ext not in SUPPORTED_EXTENSIONS:
                continue

            report.audio_files_discovered += 1
            try:
                stat = entry.stat(follow_symlinks=True)
                title, artist, album, duration = _extract_metadata(entry_path)
            except PermissionError as exc:
                report.permission_errors.append({"path": rel_posix, "reason": f"permission_error: {exc}"})
                continue
            except Exception as exc:
                report.corrupt_files.append({"rel_path": rel_posix, "error": str(exc)})
                continue

            report.tracks.append(
                {
                    "track_id": compute_track_id(resolved_root, rel_posix),
                    "rel_path": rel_posix,
                    "title": title,
                    "artist": artist,
                    "album": album,
                    "duration_sec": duration,
                    "fmt": ext.lstrip("."),
                    "file_size": int(stat.st_size),
                    "mtime_ns": int(stat.st_mtime_ns),
                }
            )

    _walk(resolved_root)
    report.duration_ms = int((time.perf_counter_ns() - start_ns) / 1_000_000)
    return report
