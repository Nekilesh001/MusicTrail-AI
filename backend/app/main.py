"""FastAPI application for MusicTrail AI (Stage 1.1)."""

from __future__ import annotations

import mimetypes
import os
import secrets
import socket
import json
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Literal

import uvicorn
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from .agent_runner import acknowledge_playback, run_agent_command
from .config import Settings, get_settings
from .llm.provider_factory import (
    create_provider,
    create_provider_for_discovery,
    get_llm_status,
)
from .llm.schemas import LLMError, LLMRateLimitError, compute_action_metadata
from .database import (
    create_playlist_proposal,
    get_connection,
    get_library_by_root,
    get_playlist_proposal,
    get_preferences,
    get_track_with_library,
    get_tracks_by_ids,
    init_db,
    list_artists,
    list_playlists,
    query_tracks,
    replace_library_tracks,
    set_preference,
    update_playlist_proposal_status,
    upsert_library,
    upsert_playlist,
)
from .playlists import (
    InsufficientStorageError,
    StorageMode,
    build_playlist_preview,
    compute_file_fingerprint,
    discover_disk_playlists,
    read_m3u8_playlist,
    resolve_safe_playlist_destination,
    validate_playlist_name,
    write_m3u8_playlist,
    write_physical_playlist_folder,
)
from .scanner import scan_directory

MIME_BY_EXT = {
    ".mp3": "audio/mpeg",
    ".flac": "audio/flac",
    ".wav": "audio/wav",
    ".ogg": "audio/ogg",
    ".opus": "audio/ogg",
}

FORBIDDEN_ROOT_NAMES = {"windows", "program files", "program files (x86)"}


def _validate_library_root_candidate(root_path: str) -> Path:
    """Reject filesystem roots and OS system directories as music library roots."""
    candidate = Path(root_path)
    if not candidate.exists() or not candidate.is_dir():
        raise HTTPException(status_code=404, detail=f"Library root does not exist: {root_path}")
    resolved = candidate.resolve(strict=True)
    if resolved.parent == resolved:
        raise HTTPException(status_code=400, detail="Drive or filesystem root cannot be used as a library root.")
    if any(part.lower() in FORBIDDEN_ROOT_NAMES for part in resolved.parts):
        raise HTTPException(status_code=400, detail="System directories cannot be used as a library root.")
    return resolved


class ScanRequest(BaseModel):
    root_path: str = Field(..., min_length=1)


class PlaylistPreviewRequest(BaseModel):
    root_path: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1, max_length=120)
    track_ids: list[str] = Field(default_factory=list)
    target_count: int = Field(default=5, ge=1, le=500)
    storage_mode: StorageMode = Field(default="reference")
    include_m3u8: bool = Field(default=True)
    allow_replace: bool = Field(default=False)


class PlaylistCreateRequest(BaseModel):
    proposal_id: str = Field(..., min_length=1)
    root_path: str = Field(..., min_length=1)
    name: str = Field(..., min_length=1, max_length=120)
    track_ids: list[str] = Field(..., min_length=1)
    storage_mode: StorageMode = Field(default="reference")
    include_m3u8: bool = Field(default=True)
    approved: bool = Field(...)
    allow_replace: bool = Field(default=False)


class PlaybackAckRequest(BaseModel):
    thread_id: str = Field(default="default", min_length=1, max_length=100)
    request_id: str = Field(..., min_length=1, max_length=100)
    status: Literal["playing", "paused", "failed"]
    track: dict[str, Any] | None = Field(default=None)
    error: str | None = Field(default=None, max_length=300)


class LLMPreferencesRequest(BaseModel):
    provider: Literal["groq", "nvidia"]
    model: str = Field(default="", max_length=200)


class LLMTestConnectionRequest(BaseModel):
    provider: str | None = Field(default=None)
    model: str | None = Field(default=None)


class LLMCommandRequest(BaseModel):
    command: str = Field(..., min_length=1, max_length=1000)
    root_path: str | None = Field(default=None)
    provider: str | None = Field(default=None)
    model: str | None = Field(default=None)
    thread_id: str = Field(default="default", min_length=1, max_length=100)
    input_type: Literal["text", "voice", "bulk_text", "txt_import", "csv_import"] = Field(
        default="text"
    )


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application."""
    cfg = settings or get_settings()
    init_db(cfg.db_path)

    app = FastAPI(title="MusicTrail AI Backend", version="0.1.1")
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

    def _resolve_saved_llm_defaults() -> tuple[str | None, str | None]:
        with get_connection(cfg.db_path) as conn:
            prefs = get_preferences(conn)
        saved_provider = prefs.get("llm_provider") or None
        saved_model = None
        if saved_provider == "groq":
            saved_model = prefs.get("groq_model") or None
        elif saved_provider == "nvidia":
            saved_model = prefs.get("nvidia_model") or None
        return saved_provider, saved_model

    @app.get("/api/llm/status", dependencies=[Depends(require_auth)])
    def llm_status(
        provider: str | None = Query(default=None),
        model: str | None = Query(default=None),
    ) -> dict[str, Any]:
        saved_provider, saved_model = _resolve_saved_llm_defaults()
        with get_connection(cfg.db_path) as conn:
            prefs = get_preferences(conn)
        try:
            res = get_llm_status(
                provider_override=provider or saved_provider,
                model_override=model or saved_model,
            )
            if prefs.get("groq_model"):
                res["providers"]["groq"]["default_model"] = prefs["groq_model"]
            if prefs.get("nvidia_model"):
                res["providers"]["nvidia"]["default_model"] = prefs["nvidia_model"]
            return res
        except LLMError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.post("/api/llm/preferences", dependencies=[Depends(require_auth)])
    def save_llm_preferences(payload: LLMPreferencesRequest) -> dict[str, Any]:
        cleaned_model = payload.model.strip()
        with get_connection(cfg.db_path) as conn:
            set_preference(conn, "llm_provider", payload.provider)
            if payload.provider == "groq":
                set_preference(conn, "groq_model", cleaned_model)
            else:
                set_preference(conn, "nvidia_model", cleaned_model)
        return {
            "provider": payload.provider,
            "model": cleaned_model,
            "saved": True,
        }

    @app.get("/api/llm/models", dependencies=[Depends(require_auth)])
    def llm_models(provider: str | None = Query(default=None)) -> dict[str, Any]:
        saved_provider, _ = _resolve_saved_llm_defaults()
        try:
            adapter = create_provider_for_discovery(provider_override=provider or saved_provider)
            models = adapter.list_models()
        except LLMRateLimitError as exc:
            headers = (
                {"Retry-After": str(int(exc.retry_after_sec))}
                if exc.retry_after_sec is not None
                else None
            )
            raise HTTPException(status_code=429, detail=exc.message, headers=headers) from exc
        except LLMError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        return {
            "provider": adapter.provider_name,
            "models": models,
        }

    @app.post("/api/llm/test-connection", dependencies=[Depends(require_auth)])
    def llm_test_connection(payload: LLMTestConnectionRequest) -> dict[str, Any]:
        saved_provider, saved_model = _resolve_saved_llm_defaults()
        try:
            provider = create_provider(
                provider_override=payload.provider or saved_provider,
                model_override=payload.model or saved_model,
            )
            decision = provider.test_connection()
        except LLMRateLimitError as exc:
            headers = (
                {"Retry-After": str(int(exc.retry_after_sec))}
                if exc.retry_after_sec is not None
                else None
            )
            raise HTTPException(status_code=429, detail=exc.message, headers=headers) from exc
        except LLMError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        return {
            "ok": True,
            "provider": provider.provider_name,
            "model": provider.model,
            "sample_action": decision.selected_action,
        }

    @app.post("/api/llm/command", dependencies=[Depends(require_auth)])
    def llm_command(payload: LLMCommandRequest) -> dict[str, Any]:
        context_summary: dict[str, Any] = {"library_scanned": False, "track_count": 0}
        if payload.root_path and payload.root_path.strip():
            resolved_root = str(Path(payload.root_path).resolve())
            with get_connection(cfg.db_path) as conn:
                lib = get_library_by_root(conn, resolved_root)
                if lib:
                    tracks = query_tracks(conn, int(lib["id"]))
                    artists = list_artists(conn, int(lib["id"]))
                    context_summary = {
                        "library_scanned": True,
                        "track_count": len(tracks),
                        "sample_artists": artists[:15],
                    }

        saved_provider, saved_model = _resolve_saved_llm_defaults()
        try:
            provider = create_provider(
                provider_override=payload.provider or saved_provider,
                model_override=payload.model or saved_model,
            )
            decision = provider.decide_action(payload.command, context=context_summary)
        except LLMRateLimitError as exc:
            headers = (
                {"Retry-After": str(int(exc.retry_after_sec))}
                if exc.retry_after_sec is not None
                else None
            )
            raise HTTPException(status_code=429, detail=exc.message, headers=headers) from exc
        except LLMError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        enriched = compute_action_metadata(decision)
        return {
            **enriched,
            "provider": provider.provider_name,
            "model": provider.model,
        }

    @app.post("/api/agent/run", dependencies=[Depends(require_auth)])
    def agent_run(payload: LLMCommandRequest) -> dict[str, Any]:
        saved_provider, saved_model = _resolve_saved_llm_defaults()
        try:
            provider = create_provider(
                provider_override=payload.provider or saved_provider,
                model_override=payload.model or saved_model,
            )
            return run_agent_command(
                db_path=cfg.db_path,
                provider=provider,
                command=payload.command,
                thread_id=payload.thread_id,
                input_type=payload.input_type,
                root_path=payload.root_path,
            )
        except LLMRateLimitError as exc:
            headers = (
                {"Retry-After": str(int(exc.retry_after_sec))}
                if exc.retry_after_sec is not None
                else None
            )
            raise HTTPException(status_code=429, detail=exc.message, headers=headers) from exc
        except LLMError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/agent/playback-ack", dependencies=[Depends(require_auth)])
    def agent_playback_ack(payload: PlaybackAckRequest) -> dict[str, Any]:
        try:
            return acknowledge_playback(
                cfg.db_path,
                thread_id=payload.thread_id,
                request_id=payload.request_id,
                status=payload.status,
                track=payload.track,
                error=payload.error,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/library/scan", dependencies=[Depends(require_auth)])
    def scan_library(payload: ScanRequest) -> dict[str, Any]:
        resolved_root = _validate_library_root_candidate(payload.root_path)
        try:
            report = scan_directory(resolved_root)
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
            "total_files_discovered": report.total_files_discovered,
            "audio_files_discovered": report.audio_files_discovered,
            "tracks_indexed": len(report.tracks),
            "artists": artists,
            "unsupported_files": report.unsupported_files,
            "corrupt_files": report.corrupt_files,
            "permission_errors": report.permission_errors,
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
                raise HTTPException(status_code=404, detail="Library root is not authorized or scanned.")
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
                raise HTTPException(status_code=404, detail="Library root is not authorized or scanned.")
            tracks = get_tracks_by_ids(conn, int(lib["id"]), payload.track_ids)

            try:
                preview = build_playlist_preview(
                    resolved_root,
                    payload.name,
                    tracks,
                    payload.target_count,
                    storage_mode=payload.storage_mode,
                    include_m3u8=payload.include_m3u8,
                )
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            proposal_id = uuid.uuid4().hex
            ordered_ids = [str(t["track_id"]) for t in preview["tracks"]]
            proposal = create_playlist_proposal(
                conn,
                proposal_id=proposal_id,
                library_id=int(lib["id"]),
                root_path=resolved_root,
                playlist_name=preview["name"],
                track_ids=ordered_ids,
                destination_rel_path=preview["target_rel_path"],
                operation_type=preview["operation_type"],
                storage_mode=preview["storage_mode"],
                include_m3u8=preview["include_m3u8"],
                estimated_bytes=preview["estimated_bytes"],
                copy_plan=preview["copy_plan"],
                allow_replace=payload.allow_replace,
                existing_file_fingerprint=preview["existing_file_fingerprint"],
                target_count=payload.target_count,
            )

        return {
            **preview,
            "proposal_id": proposal["proposal_id"],
            "allow_replace": proposal["allow_replace"],
            "status": proposal["status"],
            "created_at": proposal["created_at"],
            "expires_at": proposal["expires_at"],
        }

    @app.post("/api/playlists/proposals/{proposal_id}/reject", dependencies=[Depends(require_auth)])
    def reject_proposal(proposal_id: str) -> dict[str, str]:
        with get_connection(cfg.db_path) as conn:
            proposal = get_playlist_proposal(conn, proposal_id)
            if not proposal:
                raise HTTPException(status_code=404, detail="Proposal not found.")
            if proposal["status"] == "pending":
                update_playlist_proposal_status(conn, proposal_id, "rejected")
        return {"proposal_id": proposal_id, "status": "rejected"}

    @app.post("/api/playlists", dependencies=[Depends(require_auth)])
    def create_playlist(payload: PlaylistCreateRequest) -> dict[str, Any]:
        if not payload.approved:
            raise HTTPException(
                status_code=400,
                detail="Human approval is required before writing a playlist to disk.",
            )

        resolved_root = str(Path(payload.root_path).resolve())
        try:
            safe_name = validate_playlist_name(payload.name)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            if not lib:
                raise HTTPException(status_code=404, detail="Library root is not authorized or scanned.")

            proposal = get_playlist_proposal(conn, payload.proposal_id)
            if not proposal:
                raise HTTPException(status_code=404, detail="Invalid proposal ID.")

            if proposal["status"] != "pending":
                raise HTTPException(
                    status_code=409,
                    detail=f"Proposal is '{proposal['status']}' and cannot be executed.",
                )

            expires_at = datetime.fromisoformat(proposal["expires_at"])
            if datetime.now(timezone.utc) > expires_at:
                update_playlist_proposal_status(conn, payload.proposal_id, "expired")
                raise HTTPException(
                    status_code=409,
                    detail="Proposal has expired. Please generate a new preview.",
                )

            expected_dest = (
                f"Playlists/{safe_name}/"
                if payload.storage_mode == "physical_folder"
                else f"Playlists/{safe_name}.m3u8"
            )
            if (
                proposal["root_path"] != resolved_root
                or proposal["playlist_name"] != safe_name
                or proposal["track_ids"] != payload.track_ids
                or proposal["storage_mode"] != payload.storage_mode
                or (
                    payload.storage_mode == "physical_folder"
                    and proposal["include_m3u8"] != payload.include_m3u8
                )
                or proposal["destination_rel_path"] != expected_dest
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Stale or mismatched approval: parameters or storage mode do not match the previewed proposal.",
                )

            tracks = get_tracks_by_ids(conn, int(lib["id"]), proposal["track_ids"])
            if len(tracks) != len(proposal["track_ids"]):
                raise HTTPException(
                    status_code=409,
                    detail="One or more tracks from the preview are no longer indexed.",
                )

            resolved_root_path = Path(resolved_root).resolve(strict=True)
            for track in tracks:
                track_file = (resolved_root_path / str(track["rel_path"])).resolve()
                if not track_file.is_relative_to(resolved_root_path) or not track_file.is_file():
                    raise HTTPException(
                        status_code=409,
                        detail=f"Track file is missing on disk: {track['rel_path']}",
                    )

            try:
                _, _, _, dest_path = resolve_safe_playlist_destination(
                    resolved_root,
                    safe_name,
                    storage_mode=payload.storage_mode,
                )
            except (ValueError, FileNotFoundError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            dest_exists_now = os.path.lexists(dest_path)
            if proposal["operation_type"] == "create_playlist":
                if payload.allow_replace:
                    update_playlist_proposal_status(conn, payload.proposal_id, "invalidated")
                    raise HTTPException(
                        status_code=409,
                        detail="Cannot convert a create_playlist proposal into a replacement. Please generate a new preview.",
                    )
                if dest_exists_now:
                    update_playlist_proposal_status(conn, payload.proposal_id, "invalidated")
                    raise HTTPException(
                        status_code=409,
                        detail="Destination playlist was created after preview. Please generate a new preview.",
                    )
            elif proposal["operation_type"] == "replace_playlist":
                if not payload.allow_replace:
                    raise HTTPException(
                        status_code=409,
                        detail=f"Playlist '{safe_name}' already exists. Explicit replacement confirmation is required.",
                    )
                current_fingerprint = compute_file_fingerprint(dest_path)
                if (
                    not dest_exists_now
                    or current_fingerprint != proposal["existing_file_fingerprint"]
                ):
                    update_playlist_proposal_status(conn, payload.proposal_id, "invalidated")
                    raise HTTPException(
                        status_code=409,
                        detail="The existing playlist changed on disk since the preview was created. Please generate a new preview.",
                    )
            else:
                update_playlist_proposal_status(conn, payload.proposal_id, "invalidated")
                raise HTTPException(status_code=409, detail="Unsupported proposal operation type.")

            allow_rep = proposal["operation_type"] == "replace_playlist" and payload.allow_replace
            copied_files: list[dict[str, Any]] = []
            try:
                if payload.storage_mode == "physical_folder":
                    written_path, copied_files = write_physical_playlist_folder(
                        resolved_root,
                        safe_name,
                        tracks,
                        include_m3u8=payload.include_m3u8,
                        allow_replace=allow_rep,
                    )
                    rel_path = f"Playlists/{written_path.name}/"
                else:
                    written_path = write_m3u8_playlist(
                        resolved_root,
                        safe_name,
                        tracks,
                        allow_replace=allow_rep,
                    )
                    rel_path = f"Playlists/{written_path.name}"
            except InsufficientStorageError as exc:
                raise HTTPException(status_code=507, detail=str(exc)) from exc
            except FileExistsError as exc:
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            except (ValueError, OSError) as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

            update_playlist_proposal_status(
                conn,
                payload.proposal_id,
                "approved_consumed",
                mark_consumed=True,
            )
            record = upsert_playlist(conn, int(lib["id"]), safe_name, rel_path)

        return {
            "playlist": record,
            "proposal_id": payload.proposal_id,
            "storage_mode": payload.storage_mode,
            "operation_type": proposal["operation_type"],
            "track_count": len(tracks),
            "copied_files": copied_files,
            "written_path": str(written_path),
        }

    @app.get("/api/playlists", dependencies=[Depends(require_auth)])
    def get_playlists(root_path: str = Query(..., min_length=1)) -> dict[str, Any]:
        resolved_root = str(Path(root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            if not lib:
                raise HTTPException(status_code=404, detail="Library root is not authorized or scanned.")
            db_playlists = list_playlists(conn, int(lib["id"]))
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
            if not lib:
                raise HTTPException(status_code=404, detail="Library root is not authorized or scanned.")
            db_tracks = query_tracks(conn, int(lib["id"]))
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


class ReadySignalingServer(uvicorn.Server):
    """Uvicorn server that emits readiness JSON only after startup is listening."""

    def __init__(self, config: uvicorn.Config, bound_port: int) -> None:
        super().__init__(config)
        self._bound_port = bound_port

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        if self.started:
            print(json.dumps({"port": self._bound_port, "status": "ready"}), flush=True)


def run_server() -> None:
    """Bind to an ephemeral loopback port, serve, and emit readiness JSON once listening."""
    cfg = get_settings()
    app = create_app(cfg)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind((cfg.host, cfg.port))
    bound_port = sock.getsockname()[1]

    config = uvicorn.Config(
        app,
        host=cfg.host,
        port=bound_port,
        log_level="warning",
    )
    server = ReadySignalingServer(config, bound_port)
    server.run(sockets=[sock])


if __name__ == "__main__":
    run_server()
