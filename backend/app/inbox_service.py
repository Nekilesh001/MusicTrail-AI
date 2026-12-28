"""Intelligent Music Inbox, duplicate detection, and watchdog folder monitoring."""

from __future__ import annotations

import hashlib
import os
import shutil
import threading
import time
import uuid
from pathlib import Path
from typing import Any

import mutagen
from watchdog.events import FileSystemEventHandler
from watchdog.observers import Observer

from app.database import get_connection, list_inbox_items, upsert_inbox_item
from app.scanner import SUPPORTED_EXTENSIONS, TEMP_DOWNLOAD_EXTENSIONS


def _compute_sha256(file_path: Path) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _wait_for_write_completion(file_path: Path, *, checks: int = 3, delay_sec: float = 0.15) -> bool:
    """Wait until file size stabilizes to avoid importing incomplete downloads/copies."""
    prev_size = -1
    for _ in range(checks):
        try:
            if not file_path.exists() or not file_path.is_file():
                return False
            size = file_path.stat().st_size
            if size > 0 and size == prev_size:
                return True
            prev_size = size
        except OSError:
            return False
        time.sleep(delay_sec)
    return prev_size > 0


def _extract_audio_info(file_path: Path) -> tuple[str, str, str, float]:
    audio = mutagen.File(str(file_path), easy=True)
    if audio is None or getattr(audio, "info", None) is None:
        raise ValueError("Unreadable or unsupported audio file.")
    tags = getattr(audio, "tags", None) or {}

    def _first(keys: tuple[str, ...], default: str) -> str:
        for k in keys:
            v = tags.get(k)
            if isinstance(v, (list, tuple)) and v:
                s = str(v[0]).strip()
                if s:
                    return s
            elif v and str(v).strip():
                return str(v).strip()
        return default

    title = _first(("title",), file_path.stem)
    artist = _first(("artist", "albumartist"), "Unknown Artist")
    album = _first(("album",), "Unknown Album")
    duration = float(getattr(audio.info, "length", 0.0) or 0.0)
    return title, artist, album, round(duration, 2)


class _InboxEventHandler(FileSystemEventHandler):
    def __init__(self, service: "MusicInboxService", watch_root: Path) -> None:
        self._service = service
        self._watch_root = watch_root

    def on_created(self, event: Any) -> None:
        if not event.is_directory:
            self._service.handle_detected_file(Path(event.src_path), source_type="watch_folder")

    def on_moved(self, event: Any) -> None:
        if not event.is_directory:
            self._service.handle_detected_file(Path(event.dest_path), source_type="watch_folder")


_BLOCKED_STREAMING_DOMAINS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "youtu.be",
    "spotify.com",
    "open.spotify.com",
    "music.apple.com",
    "soundcloud.com",
    "tidal.com",
    "deezer.com",
    "pandora.com",
}


def _validate_authorized_url(url: str) -> str:
    from urllib.parse import urlparse

    cleaned = url.strip()
    if not cleaned.startswith("https://"):
        raise ValueError("Only HTTPS authorized audio URLs are permitted.")
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    if not host:
        raise ValueError("Invalid download URL hostname.")
    if host in _BLOCKED_STREAMING_DOMAINS or any(host.endswith(f".{d}") for d in _BLOCKED_STREAMING_DOMAINS):
        raise ValueError(
            f"Protected streaming domain '{host}' is not permitted for direct audio extraction."
        )
    return cleaned


class MusicInboxService:
    """Manages authorized audio imports, duplicate detection, and explicit watchdog monitoring."""

    def __init__(self, db_path: Path, analysis_service: Any = None) -> None:
        self._db_path = db_path
        self._analysis_service = analysis_service
        self._lock = threading.Lock()
        self._observer: Any = None
        self._watched_folder: Path | None = None
        self._in_progress_paths: set[str] = set()
        self._active_downloads: dict[str, dict[str, Any]] = {}

    def get_watch_status(self) -> dict[str, Any]:
        with self._lock:
            return {
                "watching": self._observer is not None and self._observer.is_alive(),
                "watched_folder": str(self._watched_folder) if self._watched_folder else None,
            }

    def start_watching(self, folder_path: str) -> dict[str, Any]:
        resolved = Path(folder_path).resolve(strict=True)
        if not resolved.is_dir():
            raise ValueError("Selected watch path is not a directory.")

        self.stop_watching()
        observer = Observer()
        handler = _InboxEventHandler(self, resolved)
        observer.schedule(handler, str(resolved), recursive=False)
        observer.daemon = True
        observer.start()
        with self._lock:
            self._observer = observer
            self._watched_folder = resolved
        return self.get_watch_status()

    def stop_watching(self) -> dict[str, Any]:
        with self._lock:
            obs = self._observer
            self._observer = None
            self._watched_folder = None
        if obs is not None:
            obs.stop()
            obs.join(timeout=2.0)
        return self.get_watch_status()

    def handle_detected_file(
        self,
        file_path: Path,
        *,
        library_id: int | None = None,
        source_type: str = "watch_folder",
    ) -> dict[str, Any] | None:
        ext = file_path.suffix.lower()
        if ext in TEMP_DOWNLOAD_EXTENSIONS or ext not in SUPPORTED_EXTENSIONS:
            return None

        resolved_str = str(file_path.resolve())
        with self._lock:
            if resolved_str in self._in_progress_paths:
                return None
            self._in_progress_paths.add(resolved_str)

        try:
            if not _wait_for_write_completion(file_path):
                return None
            return self.import_file(
                file_path=file_path,
                library_id=library_id,
                source_type=source_type,
            )
        finally:
            with self._lock:
                self._in_progress_paths.discard(resolved_str)

    def import_file(
        self,
        *,
        file_path: Path,
        library_id: int | None = None,
        source_type: str = "local_drop",
    ) -> dict[str, Any]:
        """Validate audio, detect duplicates by SHA-256, and persist in inbox_items."""
        resolved = file_path.resolve(strict=True)
        ext = resolved.suffix.lower()
        if ext not in SUPPORTED_EXTENSIONS:
            raise ValueError(f"Unsupported audio format '{ext}'.")

        title, artist, album, duration = _extract_audio_info(resolved)
        file_hash = _compute_sha256(resolved)

        with get_connection(self._db_path) as conn:
            existing_items = list_inbox_items(conn, limit=500)
            is_dup = any(
                it.get("file_hash") == file_hash and it.get("file_path") != str(resolved)
                for it in existing_items
            )
            item = upsert_inbox_item(
                conn,
                {
                    "inbox_id": f"inb-{uuid.uuid4().hex[:10]}",
                    "library_id": library_id,
                    "file_path": str(resolved),
                    "file_hash": file_hash,
                    "title": title,
                    "artist": artist,
                    "album": album,
                    "fmt": ext.lstrip("."),
                    "duration_sec": duration,
                    "status": "duplicate" if is_dup else "unorganized",
                    "source_type": source_type,
                    "assigned_playlists": [],
                },
            )
        return item

    def import_into_inbox_dir(
        self,
        *,
        source_paths: list[str],
        inbox_dir: Path,
        library_id: int | None = None,
        source_type: str = "local_drop",
    ) -> list[dict[str, Any]]:
        """Copy user-provided audio files safely into the managed Inbox directory."""
        inbox_dir.mkdir(parents=True, exist_ok=True)
        imported: list[dict[str, Any]] = []
        for raw in source_paths:
            src = Path(raw).resolve(strict=True)
            if src.suffix.lower() not in SUPPORTED_EXTENSIONS:
                continue
            dest = (inbox_dir / src.name).resolve()
            if dest.exists():
                stem, suf = src.stem, src.suffix
                counter = 2
                while dest.exists():
                    dest = (inbox_dir / f"{stem} ({counter}){suf}").resolve()
                    counter += 1
            if src != dest:
                shutil.copy2(src, dest)
            imported.append(
                self.import_file(
                    file_path=dest,
                    library_id=library_id,
                    source_type=source_type,
                )
            )
        return imported

    def register_external_audio_link(self, *, url: str, title: str | None = None) -> dict[str, Any]:
        """Validate a documented Audio.com URL as an online reference without scraping."""
        cleaned = url.strip()
        if not cleaned.startswith("https://audio.com/"):
            raise ValueError("Only documented https://audio.com/ links are accepted.")
        return {
            "url": cleaned,
            "title": (title or cleaned.rstrip("/").split("/")[-1])[:120],
            "provider": "Audio.com",
            "availability_status": "online_metadata",
        }

    def cancel_download(self, download_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self._active_downloads.get(download_id)
            if not entry:
                return {"download_id": download_id, "status": "not_found", "cancelled": False}
            entry["cancelled"] = True
            entry["status"] = "cancelled"
            return dict(entry)

    def get_download_status(self, download_id: str) -> dict[str, Any]:
        with self._lock:
            entry = self._active_downloads.get(download_id)
            if not entry:
                return {"download_id": download_id, "status": "unknown"}
            return dict(entry)

    def download_authorized_audio(
        self,
        *,
        url: str,
        inbox_dir: Path,
        filename: str,
        library_id: int | None = None,
        download_id: str | None = None,
        source_name: str | None = None,
        authorization_note: str | None = None,
    ) -> dict[str, Any]:
        """Safely download a creator-authorized/public-domain audio URL via .part temp file + atomic rename."""
        import httpx

        cleaned = _validate_authorized_url(url)
        safe_name = "".join(c for c in Path(filename).name if c not in '<>:"/\\|?*').strip()
        if not safe_name or Path(safe_name).suffix.lower() not in SUPPORTED_EXTENSIONS:
            raise ValueError("Filename must have a supported audio extension (.mp3, .flac, .wav, .ogg, .opus).")

        dl_id = download_id or f"dl-{uuid.uuid4().hex[:10]}"
        with self._lock:
            self._active_downloads[dl_id] = {
                "download_id": dl_id,
                "filename": safe_name,
                "source_name": source_name or "Authorized HTTPS",
                "authorization_note": authorization_note or "",
                "status": "downloading",
                "bytes_downloaded": 0,
                "total_bytes": 0,
                "cancelled": False,
                "error": None,
            }

        inbox_dir.mkdir(parents=True, exist_ok=True)
        dest = (inbox_dir / safe_name).resolve()
        if dest.exists():
            stem, suf = dest.stem, dest.suffix
            idx = 2
            while dest.exists():
                dest = (inbox_dir / f"{stem} ({idx}){suf}").resolve()
                idx += 1
        part_path = dest.with_suffix(dest.suffix + ".part")

        try:
            with httpx.Client(timeout=20.0, follow_redirects=True) as client:
                with client.stream("GET", cleaned) as resp:
                    resp.raise_for_status()
                    ctype = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
                    if ctype and not (
                        ctype.startswith("audio/")
                        or ctype in {"application/octet-stream", "binary/octet-stream", "application/ogg"}
                    ):
                        raise ValueError(
                            f"Rejected response Content-Type '{ctype}'. Expected an audio file stream."
                        )
                    content_len = int(resp.headers.get("content-length") or 0)
                    with self._lock:
                        self._active_downloads[dl_id]["total_bytes"] = content_len
                    free_bytes = shutil.disk_usage(inbox_dir).free
                    if content_len > 0 and content_len + 1024 * 1024 > free_bytes:
                        raise OSError("Insufficient disk space for authorized audio import.")
                    downloaded = 0
                    with part_path.open("wb") as fh:
                        for chunk in resp.iter_bytes(65536):
                            with self._lock:
                                if self._active_downloads.get(dl_id, {}).get("cancelled"):
                                    raise RuntimeError("Download cancelled by user.")
                            fh.write(chunk)
                            downloaded += len(chunk)
                            with self._lock:
                                if dl_id in self._active_downloads:
                                    self._active_downloads[dl_id]["bytes_downloaded"] = downloaded
            _extract_audio_info(part_path)
            os.replace(part_path, dest)
            item = self.import_file(file_path=dest, library_id=library_id, source_type="authorized_download")
            with self._lock:
                if dl_id in self._active_downloads:
                    self._active_downloads[dl_id]["status"] = "completed"
            return {
                **item,
                "download_id": dl_id,
                "source_name": source_name or "Authorized HTTPS",
                "authorization_note": authorization_note or "",
            }
        except Exception as exc:
            with self._lock:
                if dl_id in self._active_downloads:
                    if not self._active_downloads[dl_id].get("cancelled"):
                        self._active_downloads[dl_id]["status"] = "failed"
                    self._active_downloads[dl_id]["error"] = str(exc)
            if part_path.exists():
                try:
                    part_path.unlink()
                except OSError:
                    pass
            raise
