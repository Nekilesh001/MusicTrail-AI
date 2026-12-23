"""FastAPI application for MusicTrail AI (Stage 1)."""

from __future__ import annotations

import json
import mimetypes
import secrets
import socket
from pathlib import Path
from typing import Any, Iterator

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .config import Settings, get_settings
from .database import (
    get_connection,
    get_library_by_root,
    get_track_with_library,
    get_tracks_by_ids,
    init_db,
    list_artists,
    list_playlists,
    query_tracks,
    replace_library_tracks,
    upsert_library,
    upsert_playlist,
)
from .playlists import (
    build_playlist_preview,
    discover_disk_playlists,
    read_m3u8_playlist,
    write_m3u8_playlist,
)
from .scanner import scan_directory

MIME_BY_EXT = {
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
}


class ScanRequest(BaseModel):
    root_path: str = Field(..., min_length=1)


class PlaylistPreviewRequest(BaseModel):
    root_path: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1, max_length=120)
    track_ids: list[str] = Field(default_factory=list)
    target_count: int = Field(default=5, ge=1, le=500)


class PlaylistCreateRequest(BaseModel):
    root_path: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1, max_length=120)
    track_ids: list[str] = Field(..., min_length=1)
    approved: bool = Field(...)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    init_db(cfg.db_path)

    app = FastAPI(title="MusicTrail AI Backend", version="0.1.0")
    app.state.settings = cfg

    def require_auth(
        x_auth_token: str | None = Header(default=None, alias="X-Auth-Token"),
    ) -> None:
        expected = cfg.auth_token
        if not expected:
            return
        if not x_auth_token or not secrets.compare_digest(x_auth_token, expected):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing authentication token.",
            )

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/library/scan", dependencies=[Depends(require_auth)])
    def scan_library(payload: ScanRequest) -> dict[str, Any]:
        try:
            report = scan_directory(payload.root_path)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        with get_connection(cfg.db_path) as conn:
            library_id = upsert_library(conn, report.root_path)
            replace_library_tracks(conn, library_id, report.tracks)
            artists = list_artists(conn, library_id)

        return {
            "library_id": library_id,
            "root_path": report.root_path,
            "tracks_indexed": len(report.tracks),
            "artists": artists,
            "unsupported_files": report.unsupported_files,
            "corrupt_files": report.corrupt_files,
            "skipped_items": report.skipped_items,
            "duration_ms": report.duration_ms,
        }

    @app.get("/api/library/tracks", dependencies=[Depends(require_auth)])
    def get_library_tracks(
        root_path: str = Query(..., min_length=1),
        artist: str | None = Query(default=None),
        search: str | None = Query(default=None),
    ) -> dict[str, Any]:
        resolved_root = str(Path(root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            if not lib:
                raise HTTPException(status_code=404, detail="Library root has not been scanned yet.")
            tracks = query_tracks(conn, int(lib["id"]), artist=artist, search=search)
            artists = list_artists(conn, int(lib["id"]))
        return {
            "library_id": lib["id"],
            "root_path": lib["root_path"],
            "last_scanned_at": lib["last_scanned_at"],
            "artists": artists,
            "tracks": tracks,
        }

    @app.post("/api/playlists/preview", dependencies=[Depends(require_auth)])
    def preview_playlist(payload: PlaylistPreviewRequest) -> dict[str, Any]:
        resolved_root = str(Path(payload.root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            if not lib:
                raise HTTPException(status_code=404, detail="Library root has not been scanned yet.")
            tracks = get_tracks_by_ids(conn, int(lib["id"]), payload.track_ids)

        try:
            return build_playlist_preview(payload.name, tracks, payload.target_count)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/playlists", dependencies=[Depends(require_auth)])
    def create_playlist(payload: PlaylistCreateRequest) -> dict[str, Any]:
        if not payload.approved:
            raise HTTPException(
                status_code=400,
                detail="Human approval is required before writing a playlist to disk.",
            )

        resolved_root = str(Path(payload.root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            if not lib:
                raise HTTPException(status_code=404, detail="Library root has not been scanned yet.")
            tracks = get_tracks_by_ids(conn, int(lib["id"]), payload.track_ids)
            if not tracks:
                raise HTTPException(status_code=400, detail="No valid tracks found for playlist.")

            try:
                written_path = write_m3u8_playlist(resolved_root, payload.name, tracks)
            except (ValueError, OSError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            rel_path = f"Playlists/{written_path.name}"
            record = upsert_playlist(conn, int(lib["id"]), written_path.stem, rel_path)

        return {
            "playlist": record,
            "track_count": len(tracks),
            "written_path": str(written_path),
        }

    @app.get("/api/playlists", dependencies=[Depends(require_auth)])
    def get_playlists(root_path: str = Query(..., min_length=1)) -> dict[str, Any]:
        resolved_root = str(Path(root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            db_playlists = list_playlists(conn, int(lib["id"])) if lib else []
        disk_playlists = discover_disk_playlists(resolved_root)

        merged: dict[str, dict[str, Any]] = {}
        for item in disk_playlists:
            merged[item["name"]] = {
                "name": item["name"],
                "rel_path": item["rel_path"],
                "updated_at": None,
            }
        for item in db_playlists:
            merged[item["name"]] = {
                "name": item["name"],
                "rel_path": item["rel_path"],
                "updated_at": item["updated_at"],
            }

        return {"playlists": list(merged.values())}

    @app.get("/api/playlists/{playlist_name}", dependencies=[Depends(require_auth)])
    def get_playlist_detail(
        playlist_name: str,
        root_path: str = Query(..., min_length=1),
    ) -> dict[str, Any]:
        resolved_root = str(Path(root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            db_tracks = query_tracks(conn, int(lib["id"])) if lib else []
        by_rel = {t["rel_path"]: t for t in db_tracks}

        try:
            return read_m3u8_playlist(resolved_root, playlist_name, db_tracks_by_rel=by_rel)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/tracks/{track_id}/stream", dependencies=[Depends(require_auth)])
    def stream_track(track_id: str, request: Request) -> StreamingResponse:
        with get_connection(cfg.db_path) as conn:
            track = get_track_with_library(conn, track_id)
        if not track:
            raise HTTPException(status_code=404, detail="Track not found.")

        resolved_root = Path(track["root_path"]).resolve(strict=True)
        file_path = (resolved_root / track["rel_path"]).resolve()
        if not file_path.is_relative_to(resolved_root) or not file_path.is_file():
            raise HTTPException(status_code=404, detail="Audio file is unavailable.")

        file_size = file_path.stat().st_size
        ext = file_path.suffix.lower()
        media_type = MIME_BY_EXT.get(ext) or mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"

        range_header = request.headers.get("range")
        start = 0
        end = file_size - 1
        status_code = 200

        if range_header and range_header.startswith("bytes="):
            range_spec = range_header.replace("bytes=", "", 1).split(",")[0].strip()
            start_str, _, end_str = range_spec.partition("-")
            try:
                if start_str:
                    start = int(start_str)
                    end = int(end_str) if end_str else file_size - 1
                elif end_str:
                    suffix_len = int(end_str)
                    start = max(0, file_size - suffix_len)
                    end = file_size - 1
            except ValueError as exc:
                raise HTTPException(status_code=416, detail="Invalid Range header.") from exc

            if start < 0 or end >= file_size or start > end:
                raise HTTPException(
                    status_code=416,
                    detail="Requested range not satisfiable.",
                    headers={"Content-Range": f"bytes */{file_size}"},
                )
            status_code = 206

        content_length = (end - start) + 1

        def _iter_file() -> Iterator[bytes]:
            chunk_size = 64 * 1024
            remaining = content_length
            with file_path.open("rb") as fh:
                fh.seek(start)
                while remaining > 0:
                    data = fh.read(min(chunk_size, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
        }
        if status_code == 206:
            headers["Content-Range"] = f"bytes {start}-{end}/{file_size}"

        return StreamingResponse(
            _iter_file(),
            status_code=status_code,
            media_type=media_type,
            headers=headers,
        )

    return app


def run_server() -> None:
    """Bind to an ephemeral loopback port, emit readiness JSON, and serve."""
    cfg = get_settings()
    app = create_app(cfg)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((cfg.host, cfg.port))
    bound_port = sock.getsockname()[1]

    print(json.dumps({"port": bound_port, "status": "ready"}), flush=True)

    config = uvicorn.Config(
        app,
        host=cfg.host,
        port=bound_port,
        log_level="warning",
    )
    server = uvicorn.Server(config)
    server.run(sockets=[sock])


if __name__ == "__main__":
    run_server()
