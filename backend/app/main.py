"""FastAPI application for MusicTrail AI (Stage 1.1)."""

from __future__ import annotations

import base64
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

from .agent_runner import (
    acknowledge_playback,
    continue_agent_search,
    resume_agent_run,
    run_agent_command,
)
from .bulk_service import create_and_process_batch, process_bulk_batch
from .config import Settings, get_settings
from .discovery_service import DiscoveryError, MusicDiscoveryService
from .inbox_service import MusicInboxService
from .llm.provider_factory import (
    create_provider,
    create_provider_for_discovery,
    get_llm_status,
)
from .llm.schemas import LLMError, LLMRateLimitError, compute_action_metadata
from .music_intelligence import (
    ACTIVITY_TAGS,
    MOOD_CATEGORIES,
    MusicAnalysisService,
)
from .music_intelligence.mood_classifier import normalize_language
from .music_intelligence.schemas import TrackClassificationUpdate, TrackLanguageUpdate
from .organization_service import (
    apply_organization_proposal,
    build_organization_proposal,
    list_organization_history,
    undo_organization,
)
from .telegram_service import TelegramRemoteService
from .voice_service import VoiceService
from .database import (
    add_user_preference,
    confirm_track_classification,
    create_playlist_proposal,
    delete_bulk_batch_item,
    delete_conversation,
    get_active_conversation,
    get_connection,
    get_library_by_root,
    get_library_intelligence_stats,
    get_playlist_proposal,
    get_preferences,
    get_track_classifications,
    get_track_intelligence_detail,
    get_track_with_library,
    get_tracks_by_ids,
    init_db,
    list_artists,
    list_bulk_batches,
    list_conversations,
    list_inbox_items,
    list_pending_approval_runs,
    list_playlists,
    list_user_preferences,
    load_agent_thread_state,
    query_tracks,
    record_recommendation_feedback,
    rename_conversation,
    replace_library_tracks,
    reset_auto_classifications,
    reset_learned_preferences,
    set_human_track_moods,
    set_preference,
    undo_human_correction,
    update_bulk_batch_item,
    update_playlist_proposal_status,
    upsert_conversation,
    upsert_library,
    upsert_playlist,
    upsert_track_language,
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
    playback_session_id: str | None = Field(default=None, max_length=100)
    is_resume: bool = Field(default=False)


class AnalysisStartRequest(BaseModel):
    root_path: str = Field(..., min_length=1)
    mode: Literal["all", "new", "track", "retry_failed", "enrich_missing", "force_all"] = "all"
    track_id: str | None = Field(default=None)
    cloud_enrichment: bool = Field(default=False)


class AgentContinueRequest(BaseModel):
    thread_id: str = Field(..., min_length=1, max_length=100)
    run_id: str = Field(..., min_length=1, max_length=100)
    action: Literal[
        "relax_constraints",
        "change_search_criteria",
        "accept_available_results",
        "include_related_moods",
        "include_unknown_language",
        "drop_language",
        "reduce_count",
        "cancel_request",
    ]
    updated_criteria: dict[str, Any] | None = Field(default=None)


class TrackFeedbackRequest(BaseModel):
    track_id: str = Field(..., min_length=1)
    feedback_type: Literal["good_match", "not_a_match", "like", "dislike", "exclude_mood"]
    context_mood: str | None = Field(default=None, max_length=100)
    context_activity: str | None = Field(default=None, max_length=100)
    reason: str | None = Field(default=None, max_length=300)


class UserPreferenceRequest(BaseModel):
    pref_type: Literal["preferred_artist", "excluded_artist"]
    value: str = Field(..., min_length=1, max_length=150)


class ConversationCreateRequest(BaseModel):
    title: str = Field(default="New Conversation", min_length=1, max_length=120)


class ConversationRenameRequest(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)


class AgentResumeRequest(BaseModel):
    thread_id: str = Field(..., min_length=1, max_length=100)
    run_id: str = Field(..., min_length=1, max_length=100)
    decision: Literal["approve", "reject", "modify", "cancel", "alternatives"]
    allow_replace: bool = Field(default=False)
    rejected_track_ids: list[str] = Field(default_factory=list)
    modified_moods: list[str] = Field(default_factory=list)
    modified_language: str | None = Field(default=None, max_length=60)


class BulkBatchCreateRequest(BaseModel):
    thread_id: str = Field(default="default", min_length=1, max_length=100)
    raw_text: str = Field(..., min_length=1, max_length=50000)
    input_type: Literal["bulk_text", "txt_import", "csv_import"] = "bulk_text"
    root_path: str | None = Field(default=None)


class BulkItemUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=200)
    artist: str | None = Field(default=None, max_length=200)
    status: str | None = Field(default=None, max_length=40)


class VoiceDownloadRequest(BaseModel):
    model_size: Literal["tiny", "base", "small", "medium"] = "small"


class VoiceTranscribeRequest(BaseModel):
    audio_base64: str = Field(..., min_length=4)
    language: str | None = Field(default=None, max_length=16)


class InboxImportRequest(BaseModel):
    file_paths: list[str] = Field(..., min_length=1, max_length=100)
    root_path: str | None = Field(default=None)


class InboxWatchRequest(BaseModel):
    folder_path: str = Field(..., min_length=1)


class InboxExternalLinkRequest(BaseModel):
    url: str = Field(..., min_length=10, max_length=500)
    title: str | None = Field(default=None, max_length=120)


class InboxAuthorizedDownloadRequest(BaseModel):
    url: str = Field(..., min_length=10, max_length=500)
    filename: str = Field(..., min_length=3, max_length=160)
    root_path: str | None = Field(default=None)
    download_id: str | None = Field(default=None, max_length=64)
    source_name: str | None = Field(default=None, max_length=120)
    authorization_note: str | None = Field(default=None, max_length=240)


class InboxDownloadCancelRequest(BaseModel):
    download_id: str = Field(..., min_length=1, max_length=64)


class OrganizePreviewRequest(BaseModel):
    inbox_id: str = Field(..., min_length=1)
    root_path: str = Field(..., min_length=1)
    strategy: Literal["language", "artist", "album", "genre", "mood", "activity", "custom_playlist"] = "artist"
    storage_mode: Literal["reference", "physical_folder"] = "reference"
    custom_playlist: str | None = Field(default=None, max_length=100)


class OrganizeApplyRequest(BaseModel):
    op_id: str = Field(..., min_length=1)
    approved: bool = Field(...)


class OrganizeUndoRequest(BaseModel):
    op_id: str = Field(..., min_length=1)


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
    analysis_service = MusicAnalysisService(cfg.db_path)
    app.state.analysis_service = analysis_service
    voice_service = VoiceService(cfg.db_path.parent / "voice_models")
    discovery_service = MusicDiscoveryService()
    inbox_service = MusicInboxService(cfg.db_path, analysis_service)
    telegram_service = TelegramRemoteService(cfg.db_path)
    app.state.voice_service = voice_service
    app.state.discovery_service = discovery_service
    app.state.inbox_service = inbox_service
    app.state.telegram_service = telegram_service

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
                playback_session_id=payload.playback_session_id,
                is_resume=payload.is_resume,
            )
        except ValueError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.post("/api/agent/resume", dependencies=[Depends(require_auth)])
    def agent_resume(payload: AgentResumeRequest) -> dict[str, Any]:
        try:
            return resume_agent_run(
                db_path=cfg.db_path,
                provider=None,
                thread_id=payload.thread_id,
                run_id=payload.run_id,
                decision=payload.decision,
                allow_replace=payload.allow_replace,
                rejected_track_ids=payload.rejected_track_ids,
                modified_moods=payload.modified_moods,
                modified_language=payload.modified_language,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/agent/pending-approvals", dependencies=[Depends(require_auth)])
    def agent_pending_approvals() -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            return {"pending": list_pending_approval_runs(conn)}

    @app.get("/api/agent/recently-played", dependencies=[Depends(require_auth)])
    def agent_recently_played(
        thread_id: str = Query(default="default"),
        distinct: bool = Query(default=True),
    ) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            raw = load_agent_thread_state(conn, thread_id) or {}
        events = list(raw.get("recently_played", []))
        if not distinct:
            return {"items": list(reversed(events)), "total_events": len(events)}
        seen: set[str] = set()
        unique_items: list[dict[str, Any]] = []
        for item in reversed(events):
            tid = str(item.get("track_id") or "")
            if tid and tid not in seen:
                seen.add(tid)
                unique_items.append(item)
        return {"items": unique_items, "total_events": len(events)}

    @app.get("/api/conversations", dependencies=[Depends(require_auth)])
    def conversations_list() -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            items = list_conversations(conn)
            active = get_active_conversation(conn)
            if not active and not items:
                upsert_conversation(conn, thread_id="default", title="MusicTrail Session", set_active=True)
                items = list_conversations(conn)
                active = get_active_conversation(conn)
        return {"conversations": items, "active": active}

    @app.post("/api/conversations", dependencies=[Depends(require_auth)])
    def conversations_create(payload: ConversationCreateRequest) -> dict[str, Any]:
        tid = f"conv-{uuid.uuid4().hex[:10]}"
        with get_connection(cfg.db_path) as conn:
            conv = upsert_conversation(conn, thread_id=tid, title=payload.title.strip(), set_active=True)
        return {"conversation": conv}

    @app.post("/api/conversations/{thread_id}/activate", dependencies=[Depends(require_auth)])
    def conversations_activate(thread_id: str) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            conv = upsert_conversation(conn, thread_id=thread_id, title="Resumed Conversation", set_active=True)
        return {"conversation": conv}

    @app.patch("/api/conversations/{thread_id}", dependencies=[Depends(require_auth)])
    def conversations_rename(thread_id: str, payload: ConversationRenameRequest) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            rename_conversation(conn, thread_id, payload.title.strip())
        return {"ok": True}

    @app.delete("/api/conversations/{thread_id}", dependencies=[Depends(require_auth)])
    def conversations_delete(thread_id: str) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            delete_conversation(conn, thread_id)
        return {"ok": True}

    @app.get("/api/conversations/{thread_id}/state", dependencies=[Depends(require_auth)])
    def conversations_state(thread_id: str) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            state = load_agent_thread_state(conn, thread_id) or {}
            pending = [r for r in list_pending_approval_runs(conn) if r["thread_id"] == thread_id]
        return {"thread_id": thread_id, "state": state, "pending_approvals": pending}

    @app.post("/api/analysis/start", dependencies=[Depends(require_auth)])
    def analysis_start(payload: AnalysisStartRequest) -> dict[str, Any]:
        resolved_root = str(Path(payload.root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            if not lib:
                raise HTTPException(status_code=404, detail="Library root is not scanned.")
            lib_id = int(lib["id"])
        provider_obj = None
        if payload.cloud_enrichment:
            saved_provider, saved_model = _resolve_saved_llm_defaults()
            try:
                provider_obj = create_provider(provider_override=saved_provider, model_override=saved_model)
            except LLMError:
                provider_obj = None
        return analysis_service.start(
            library_id=lib_id,
            mode=payload.mode,
            track_id=payload.track_id,
            cloud_enrichment=payload.cloud_enrichment,
            provider=provider_obj,
        )

    @app.post("/api/analysis/pause", dependencies=[Depends(require_auth)])
    def analysis_pause() -> dict[str, Any]:
        return analysis_service.pause()

    @app.post("/api/analysis/resume", dependencies=[Depends(require_auth)])
    def analysis_resume() -> dict[str, Any]:
        return analysis_service.resume()

    @app.post("/api/analysis/cancel", dependencies=[Depends(require_auth)])
    def analysis_cancel() -> dict[str, Any]:
        return analysis_service.cancel()

    @app.get("/api/analysis/status", dependencies=[Depends(require_auth)])
    def analysis_status() -> dict[str, Any]:
        return analysis_service.get_status()

    @app.get("/api/analysis/stats", dependencies=[Depends(require_auth)])
    def analysis_stats(root_path: str = Query(..., min_length=1)) -> dict[str, Any]:
        resolved_root = str(Path(root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            if not lib:
                raise HTTPException(status_code=404, detail="Library root is not scanned.")
            return get_library_intelligence_stats(conn, int(lib["id"]))

    @app.put("/api/tracks/{track_id}/moods", dependencies=[Depends(require_auth)])
    def update_track_moods(track_id: str, payload: TrackClassificationUpdate) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            if not get_track_with_library(conn, track_id):
                raise HTTPException(status_code=404, detail="Track not found.")
            set_human_track_moods(conn, track_id, payload.moods, payload.excluded_moods)
        return {"ok": True, "track_id": track_id, "moods": payload.moods}

    @app.post("/api/tracks/feedback", dependencies=[Depends(require_auth)])
    def track_feedback(payload: TrackFeedbackRequest) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            if not get_track_with_library(conn, payload.track_id):
                raise HTTPException(status_code=404, detail="Track not found.")
            record_recommendation_feedback(
                conn,
                track_id=payload.track_id,
                feedback_type=payload.feedback_type,
                context_mood=payload.context_mood,
                context_activity=payload.context_activity,
                reason=payload.reason,
            )
        return {"ok": True}

    @app.get("/api/preferences/learned", dependencies=[Depends(require_auth)])
    def get_learned_preferences() -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            return {
                "preferences": list_user_preferences(conn),
                "mood_categories": list(MOOD_CATEGORIES),
                "activity_tags": list(ACTIVITY_TAGS),
            }

    @app.post("/api/preferences/learned", dependencies=[Depends(require_auth)])
    def add_learned_preference(payload: UserPreferenceRequest) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            add_user_preference(conn, payload.pref_type, payload.value)
        return {"ok": True}

    @app.delete("/api/preferences/learned", dependencies=[Depends(require_auth)])
    def clear_learned_preferences() -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            reset_learned_preferences(conn)
        return {"ok": True}

    # --- Milestone B: Bulk, Voice, Discovery, Inbox, Organization, Telegram ---

    @app.post("/api/bulk/batches", dependencies=[Depends(require_auth)])
    def bulk_create(payload: BulkBatchCreateRequest) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            lib_id = None
            if payload.root_path and payload.root_path.strip():
                lib = get_library_by_root(conn, str(Path(payload.root_path).resolve()))
                if lib:
                    lib_id = int(lib["id"])
            try:
                batch = create_and_process_batch(
                    conn,
                    thread_id=payload.thread_id,
                    raw_text=payload.raw_text,
                    input_type=payload.input_type,
                    library_id=lib_id,
                )
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc
        return {"batch": batch}

    @app.get("/api/bulk/batches", dependencies=[Depends(require_auth)])
    def bulk_list(thread_id: str | None = Query(default=None)) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            return {"batches": list_bulk_batches(conn, thread_id=thread_id)}

    @app.post("/api/bulk/batches/{batch_id}/process", dependencies=[Depends(require_auth)])
    def bulk_reprocess(batch_id: str, root_path: str = Query(..., min_length=1)) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, str(Path(root_path).resolve()))
            if not lib:
                raise HTTPException(status_code=404, detail="Library not scanned.")
            try:
                batch = process_bulk_batch(conn, batch_id=batch_id, library_id=int(lib["id"]))
            except ValueError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
        return {"batch": batch}

    @app.patch("/api/bulk/items/{item_id}", dependencies=[Depends(require_auth)])
    def bulk_update_item(item_id: str, payload: BulkItemUpdateRequest) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            update_bulk_batch_item(
                conn,
                item_id=item_id,
                title=payload.title,
                artist=payload.artist,
                status=payload.status,
            )
        return {"ok": True}

    @app.delete("/api/bulk/items/{item_id}", dependencies=[Depends(require_auth)])
    def bulk_delete_item(item_id: str) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            delete_bulk_batch_item(conn, item_id)
        return {"ok": True}

    @app.get("/api/voice/status", dependencies=[Depends(require_auth)])
    def voice_status() -> dict[str, Any]:
        return voice_service.get_status()

    @app.post("/api/voice/download-model", dependencies=[Depends(require_auth)])
    def voice_download(payload: VoiceDownloadRequest) -> dict[str, Any]:
        try:
            return voice_service.download_and_load_model(payload.model_size)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/voice/transcribe", dependencies=[Depends(require_auth)])
    def voice_transcribe(payload: VoiceTranscribeRequest) -> dict[str, Any]:
        try:
            raw_bytes = base64.b64decode(payload.audio_base64, validate=True)
            return voice_service.transcribe_audio_bytes(raw_bytes, language=payload.language)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/discover/search", dependencies=[Depends(require_auth)])
    def discover_search(
        title: str | None = Query(default=None),
        artist: str | None = Query(default=None),
        album: str | None = Query(default=None),
        root_path: str | None = Query(default=None),
        limit: int = Query(default=10, ge=1, le=25),
    ) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            lib_id = None
            if root_path and root_path.strip():
                lib = get_library_by_root(conn, str(Path(root_path).resolve()))
                if lib:
                    lib_id = int(lib["id"])
            try:
                return discovery_service.search_recordings(
                    conn,
                    title=title,
                    artist=artist,
                    album=album,
                    library_id=lib_id,
                    limit=limit,
                )
            except DiscoveryError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.get("/api/discover/artist", dependencies=[Depends(require_auth)])
    def discover_artist(
        name: str | None = Query(default=None),
        mbid: str | None = Query(default=None),
    ) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            try:
                return discovery_service.get_artist_details(conn, artist_name=name, artist_mbid=mbid)
            except DiscoveryError as exc:
                raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

    @app.get("/api/inbox", dependencies=[Depends(require_auth)])
    def inbox_list(status_filter: str | None = Query(default=None, alias="status")) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            items = list_inbox_items(conn, status=status_filter)
        return {"items": items, "watch": inbox_service.get_watch_status()}

    @app.post("/api/inbox/import", dependencies=[Depends(require_auth)])
    def inbox_import(payload: InboxImportRequest) -> dict[str, Any]:
        lib_id = None
        inbox_dir = cfg.db_path.parent / "inbox"
        if payload.root_path and payload.root_path.strip():
            resolved_root = _validate_library_root_candidate(payload.root_path)
            inbox_dir = resolved_root / "Inbox"
            with get_connection(cfg.db_path) as conn:
                lib = get_library_by_root(conn, str(resolved_root))
                if lib:
                    lib_id = int(lib["id"])
        try:
            items = inbox_service.import_into_inbox_dir(
                source_paths=payload.file_paths,
                inbox_dir=inbox_dir,
                library_id=lib_id,
            )
            return {"imported": items}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/inbox/watch/start", dependencies=[Depends(require_auth)])
    def inbox_watch_start(payload: InboxWatchRequest) -> dict[str, Any]:
        try:
            resolved = _validate_library_root_candidate(payload.folder_path)
            return inbox_service.start_watching(str(resolved))
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/inbox/watch/stop", dependencies=[Depends(require_auth)])
    def inbox_watch_stop() -> dict[str, Any]:
        return inbox_service.stop_watching()

    @app.get("/api/inbox/watch/status", dependencies=[Depends(require_auth)])
    def inbox_watch_status() -> dict[str, Any]:
        return inbox_service.get_watch_status()

    @app.post("/api/inbox/external-link", dependencies=[Depends(require_auth)])
    def inbox_external_link(payload: InboxExternalLinkRequest) -> dict[str, Any]:
        try:
            return inbox_service.register_external_audio_link(url=payload.url, title=payload.title)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/inbox/download", dependencies=[Depends(require_auth)])
    def inbox_authorized_download(payload: InboxAuthorizedDownloadRequest) -> dict[str, Any]:
        lib_id = None
        resolved_root: Path | None = None
        inbox_dir = cfg.db_path.parent / "inbox"
        if payload.root_path and payload.root_path.strip():
            resolved_root = _validate_library_root_candidate(payload.root_path)
            inbox_dir = resolved_root / "Inbox"
            with get_connection(cfg.db_path) as conn:
                lib = get_library_by_root(conn, str(resolved_root))
                if lib:
                    lib_id = int(lib["id"])
        try:
            item = inbox_service.download_authorized_audio(
                url=payload.url,
                inbox_dir=inbox_dir,
                filename=payload.filename,
                library_id=lib_id,
                download_id=payload.download_id,
                source_name=payload.source_name,
                authorization_note=payload.authorization_note,
            )
            if resolved_root is not None:
                report = scan_directory(resolved_root)
                with get_connection(cfg.db_path) as conn:
                    synced_lib_id = upsert_library(conn, report.root_path)
                    replace_library_tracks(conn, synced_lib_id, report.tracks)
            return {"imported": item}
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/inbox/download/cancel", dependencies=[Depends(require_auth)])
    def inbox_download_cancel(payload: InboxDownloadCancelRequest) -> dict[str, Any]:
        return inbox_service.cancel_download(payload.download_id)

    @app.get("/api/inbox/download/status/{download_id}", dependencies=[Depends(require_auth)])
    def inbox_download_status(download_id: str) -> dict[str, Any]:
        return inbox_service.get_download_status(download_id)

    @app.post("/api/organize/preview", dependencies=[Depends(require_auth)])
    def organize_preview(payload: OrganizePreviewRequest) -> dict[str, Any]:
        resolved_root = str(Path(payload.root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            if not lib:
                raise HTTPException(status_code=404, detail="Library root is not scanned.")
            try:
                return build_organization_proposal(
                    conn,
                    inbox_id=payload.inbox_id,
                    library_id=int(lib["id"]),
                    strategy=payload.strategy,
                    storage_mode=payload.storage_mode,
                    custom_playlist=payload.custom_playlist,
                )
            except FileNotFoundError as exc:
                raise HTTPException(status_code=404, detail=str(exc)) from exc
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/organize/apply", dependencies=[Depends(require_auth)])
    def organize_apply(payload: OrganizeApplyRequest) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            try:
                return apply_organization_proposal(conn, op_id=payload.op_id, approved=payload.approved)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/organize/undo", dependencies=[Depends(require_auth)])
    def organize_undo(payload: OrganizeUndoRequest) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            try:
                return undo_organization(conn, op_id=payload.op_id)
            except ValueError as exc:
                raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/organize/history", dependencies=[Depends(require_auth)])
    def organize_history() -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            return {"history": list_organization_history(conn)}

    @app.get("/api/telegram/status", dependencies=[Depends(require_auth)])
    def telegram_status() -> dict[str, Any]:
        return telegram_service.get_status()

    @app.post("/api/telegram/poll/start", dependencies=[Depends(require_auth)])
    def telegram_poll_start(root_path: str | None = Query(default=None)) -> dict[str, Any]:
        try:
            return telegram_service.start_polling(root_path=root_path)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/telegram/poll/stop", dependencies=[Depends(require_auth)])
    def telegram_poll_stop() -> dict[str, Any]:
        return telegram_service.stop_polling()

    @app.post("/api/agent/continue", dependencies=[Depends(require_auth)])
    def agent_continue(payload: AgentContinueRequest) -> dict[str, Any]:
        try:
            return continue_agent_search(
                db_path=cfg.db_path,
                thread_id=payload.thread_id,
                run_id=payload.run_id,
                action=payload.action,
                updated_criteria=payload.updated_criteria,
            )
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.put("/api/tracks/{track_id}/language", dependencies=[Depends(require_auth)])
    def update_track_language_endpoint(track_id: str, payload: TrackLanguageUpdate) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            if not get_track_with_library(conn, track_id):
                raise HTTPException(status_code=404, detail="Track not found.")
            lang_name, lang_code = normalize_language(payload.language)
            if lang_name == "Unknown":
                lang_name = payload.language.strip().title()
            upsert_track_language(
                conn,
                track_id=track_id,
                language=lang_name,
                language_code=lang_code,
                confidence=1.0,
                classification_source="human",
                user_override=True,
            )
        return {"ok": True, "track_id": track_id, "language": lang_name, "language_code": lang_code}

    @app.get("/api/tracks/{track_id}/intelligence", dependencies=[Depends(require_auth)])
    def track_intelligence_endpoint(track_id: str) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            detail = get_track_intelligence_detail(conn, track_id)
            if not detail:
                raise HTTPException(status_code=404, detail="Track not found.")
        return detail

    @app.post("/api/tracks/{track_id}/confirm", dependencies=[Depends(require_auth)])
    def track_confirm_endpoint(track_id: str) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            if not get_track_with_library(conn, track_id):
                raise HTTPException(status_code=404, detail="Track not found.")
            confirm_track_classification(conn, track_id)
        return {"ok": True, "track_id": track_id}

    @app.post("/api/tracks/{track_id}/undo-correction", dependencies=[Depends(require_auth)])
    def track_undo_correction_endpoint(track_id: str) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            if not get_track_with_library(conn, track_id):
                raise HTTPException(status_code=404, detail="Track not found.")
            restored = undo_human_correction(conn, track_id)
        return {"ok": restored, "track_id": track_id}

    @app.post("/api/intelligence/reset-auto", dependencies=[Depends(require_auth)])
    def reset_auto_endpoint(track_id: str | None = Query(default=None)) -> dict[str, Any]:
        with get_connection(cfg.db_path) as conn:
            reset_auto_classifications(conn, track_id=track_id)
        return {"ok": True}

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
        mood: str | None = Query(default=None),
        activity: str | None = Query(default=None),
    ) -> dict[str, Any]:
        resolved_root = str(Path(root_path).resolve())
        with get_connection(cfg.db_path) as conn:
            lib = get_library_by_root(conn, resolved_root)
            if not lib:
                raise HTTPException(status_code=404, detail="Library root is not authorized or scanned.")
            tracks = query_tracks(conn, int(lib["id"]), artist=artist, search=search, mood=mood, activity=activity)
            artists = list_artists(conn, int(lib["id"]))
            cls_map = get_track_classifications(conn, int(lib["id"]))
            for tr in tracks:
                cls = cls_map.get(str(tr["track_id"]), {})
                tr["moods"] = cls.get("moods", [])
                tr["activities"] = cls.get("activities", [])
                tr["analysis_status"] = cls.get("analysis_status", "pending")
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
