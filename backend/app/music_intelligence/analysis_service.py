"""Background music analysis worker with caching, pause/resume, and cancel."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

from app.database import (
    get_connection,
    get_library_by_id,
    get_track_audio_features,
    get_track_classifications,
    mark_track_cloud_enriched,
    query_tracks,
    replace_auto_moods_and_activities,
    upsert_track_audio_features,
    upsert_track_intelligence_meta,
    upsert_track_language,
    utc_now_iso,
)
from app.music_intelligence.audio_features import extract_audio_features, features_to_db_dict
from app.music_intelligence.metadata import extract_extended_metadata
from app.music_intelligence.mood_classifier import (
    classify_language_local,
    classify_track_hybrid,
    enrich_tracks_with_llm,
)
from app.music_intelligence.schemas import (
    ANALYSIS_VERSION,
    CLASSIFICATION_VERSION,
    AnalysisProgress,
)


class MusicAnalysisService:
    """Thread-safe background analyzer for local track feature & mood extraction."""

    def __init__(self, db_path: Path) -> None:
        self._db_path = db_path
        self._lock = threading.Lock()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set == not paused
        self._cancel_event = threading.Event()
        self._worker: threading.Thread | None = None
        self._progress = AnalysisProgress()

    def get_status(self) -> dict[str, Any]:
        with self._lock:
            return self._progress.model_dump()

    def pause(self) -> dict[str, Any]:
        self._pause_event.clear()
        with self._lock:
            if self._progress.status == "running":
                self._progress.status = "paused"
            return self._progress.model_dump()

    def resume(self) -> dict[str, Any]:
        self._pause_event.set()
        with self._lock:
            if self._progress.status == "paused":
                self._progress.status = "running"
            return self._progress.model_dump()

    def cancel(self) -> dict[str, Any]:
        self._cancel_event.set()
        self._pause_event.set()
        with self._lock:
            if self._progress.status in ("running", "paused"):
                self._progress.status = "cancelled"
            return self._progress.model_dump()

    def start(
        self,
        *,
        library_id: int,
        mode: str = "all",
        track_id: str | None = None,
        cloud_enrichment: bool = False,
        provider: Any = None,
    ) -> dict[str, Any]:
        """Start background analysis (mode: 'all', 'new', or 'track')."""
        with self._lock:
            if self._worker and self._worker.is_alive() and self._progress.status in ("running", "paused"):
                return self._progress.model_dump()
            self._cancel_event.clear()
            self._pause_event.set()
            self._progress = AnalysisProgress(
                library_id=library_id,
                status="running",
                mode=mode,
            )

        self._worker = threading.Thread(
            target=self._run_worker,
            kwargs={
                "library_id": library_id,
                "mode": mode,
                "track_id": track_id,
                "cloud_enrichment": cloud_enrichment,
                "provider": provider,
            },
            daemon=True,
        )
        self._worker.start()
        return self.get_status()

    def run_sync(
        self,
        *,
        library_id: int,
        mode: str = "all",
        track_id: str | None = None,
        cloud_enrichment: bool = False,
        provider: Any = None,
    ) -> dict[str, Any]:
        """Run analysis synchronously (useful for deterministic tests)."""
        self._cancel_event.clear()
        self._pause_event.set()
        with self._lock:
            self._progress = AnalysisProgress(library_id=library_id, status="running", mode=mode)
        self._run_worker(
            library_id=library_id,
            mode=mode,
            track_id=track_id,
            cloud_enrichment=cloud_enrichment,
            provider=provider,
        )
        return self.get_status()

    def _run_worker(
        self,
        *,
        library_id: int,
        mode: str,
        track_id: str | None,
        cloud_enrichment: bool,
        provider: Any,
    ) -> None:
        try:
            with get_connection(self._db_path) as conn:
                lib = get_library_by_id(conn, library_id)
                if not lib:
                    with self._lock:
                        self._progress.status = "failed"
                        self._progress.last_error = f"Library {library_id} not found."
                    return
                root_path = Path(lib["root_path"]).resolve()
                tracks = query_tracks(conn, library_id=library_id)
                cls_map = get_track_classifications(conn, library_id)
                if mode == "track" and track_id:
                    tracks = [t for t in tracks if t["track_id"] == track_id]
                elif mode == "retry_failed":
                    tracks = [
                        t
                        for t in tracks
                        if cls_map.get(str(t["track_id"]), {}).get("analysis_status") in {"failed", "pending", None}
                    ]

            with self._lock:
                self._progress.total_tracks = len(tracks)
                self._progress.pending_count = len(tracks)

            llm_batch: list[dict[str, Any]] = []

            for tr in tracks:
                self._pause_event.wait()
                if self._cancel_event.is_set():
                    with self._lock:
                        self._progress.status = "cancelled"
                    return

                tid = str(tr["track_id"])
                rel_p = str(tr.get("rel_path") or tr.get("relative_path") or "")
                file_path = (root_path / rel_p).resolve()
                with self._lock:
                    self._progress.current_track_id = tid
                    self._progress.current_track_title = str(tr.get("title") or "")

                try:
                    stat = file_path.stat()
                    file_size = int(stat.st_size)
                    mtime_ns = int(stat.st_mtime_ns)
                except OSError as exc:
                    with get_connection(self._db_path) as conn:
                        upsert_track_audio_features(
                            conn,
                            {
                                "track_id": tid,
                                "analysis_version": ANALYSIS_VERSION,
                                "file_size": int(tr.get("file_size") or 0),
                                "mtime_ns": int(tr.get("mtime_ns") or 0),
                                "analysis_status": "failed",
                                "error_message": str(exc)[:240],
                                "bpm": None,
                                "rms_energy": None,
                                "spectral_centroid": None,
                                "spectral_rolloff": None,
                                "onset_strength": None,
                                "rhythmic_activity": None,
                                "dynamic_range": None,
                                "chroma_summary_json": "[]",
                                "mfcc_summary_json": "[]",
                                "valence_estimate": None,
                                "arousal_estimate": None,
                                "analyzed_at": utc_now_iso(),
                            },
                        )
                    with self._lock:
                        self._progress.failed_count += 1
                        self._progress.pending_count = max(0, self._progress.pending_count - 1)
                    continue

                fingerprint = f"{file_size}:{mtime_ns}:{CLASSIFICATION_VERSION}"
                with get_connection(self._db_path) as conn:
                    cached = get_track_audio_features(conn, tid)
                    meta_cached = get_track_classifications(conn, library_id).get(tid, {})
                is_cache_valid = (
                    mode not in {"track", "force_all"}
                    and cached is not None
                    and cached.get("analysis_status") == "completed"
                    and int(cached.get("analysis_version") or 0) == ANALYSIS_VERSION
                    and int(cached.get("file_size") or 0) == file_size
                    and int(cached.get("mtime_ns") or 0) == mtime_ns
                    and meta_cached.get("fingerprint") == fingerprint
                )
                if mode == "enrich_missing" and cached is not None and cached.get("analysis_status") == "completed":
                    is_cache_valid = True
                if is_cache_valid:
                    if cloud_enrichment and provider is not None:
                        if meta_cached.get("cloud_enriched"):
                            with self._lock:
                                self._progress.cloud_cached_count += 1
                        else:
                            ext_meta_cached = extract_extended_metadata(file_path)
                            llm_batch.append(
                                {
                                    "track_id": tid,
                                    "title": tr.get("title"),
                                    "artist": tr.get("artist"),
                                    "album": tr.get("album"),
                                    "genre": ext_meta_cached.get("genre", ""),
                                    "bpm": cached.get("bpm"),
                                    "valence_estimate": cached.get("valence_estimate"),
                                    "arousal_estimate": cached.get("arousal_estimate"),
                                }
                            )
                    with self._lock:
                        self._progress.cached_count += 1
                        self._progress.completed_count += 1
                        self._progress.pending_count = max(0, self._progress.pending_count - 1)
                    continue

                ext_meta = extract_extended_metadata(file_path)
                features = extract_audio_features(
                    track_id=tid,
                    file_path=file_path,
                    file_size=file_size,
                    mtime_ns=mtime_ns,
                )
                now = utc_now_iso()
                with get_connection(self._db_path) as conn:
                    upsert_track_audio_features(conn, features_to_db_dict(features, now))
                    if features.analysis_status == "completed":
                        moods, activities = classify_track_hybrid(tr, ext_meta, features)
                        replace_auto_moods_and_activities(conn, tid, moods, activities)
                        lang_name, lang_code, lang_conf, lang_src = classify_language_local(tr, ext_meta)
                        upsert_track_language(
                            conn,
                            track_id=tid,
                            language=lang_name,
                            language_code=lang_code,
                            confidence=lang_conf,
                            classification_source=lang_src,
                            user_override=False,
                        )
                        primary_m = moods[0]["mood"] if moods else "Unknown"
                        evidence = (
                            f"Audio: BPM={features.bpm}, arousal={features.arousal_estimate}, "
                            f"valence={features.valence_estimate}; Language={lang_name} ({lang_src})"
                        )
                        upsert_track_intelligence_meta(
                            conn,
                            track_id=tid,
                            classification_version=CLASSIFICATION_VERSION,
                            fingerprint=fingerprint,
                            primary_mood=primary_m,
                            genre=ext_meta.get("genre") or None,
                            energy=features.rms_energy,
                            evidence_summary=evidence,
                        )

                if features.analysis_status == "completed":
                    if cloud_enrichment and provider is not None:
                        llm_batch.append(
                            {
                                "track_id": tid,
                                "title": tr.get("title"),
                                "artist": tr.get("artist"),
                                "album": tr.get("album"),
                                "genre": ext_meta.get("genre", ""),
                                "bpm": features.bpm,
                                "valence_estimate": features.valence_estimate,
                                "arousal_estimate": features.arousal_estimate,
                            }
                        )
                    with self._lock:
                        self._progress.completed_count += 1
                        self._progress.pending_count = max(0, self._progress.pending_count - 1)
                else:
                    with self._lock:
                        self._progress.failed_count += 1
                        self._progress.pending_count = max(0, self._progress.pending_count - 1)
                        self._progress.last_error = features.error_message

            # Optional bounded batch LLM enrichment (opt-in only, max 10 per batch)
            if cloud_enrichment and provider is not None and llm_batch and not self._cancel_event.is_set():
                for i in range(0, len(llm_batch), 10):
                    chunk = llm_batch[i : i + 10]
                    try:
                        enriched = enrich_tracks_with_llm(chunk, provider)
                    except Exception as exc:
                        with self._lock:
                            self._progress.last_error = f"Cloud enrichment error: {str(exc)[:180]}"
                        continue
                    if enriched:
                        with get_connection(self._db_path) as conn:
                            for tid, data in enriched.items():
                                if data.get("moods") or data.get("activities"):
                                    replace_auto_moods_and_activities(
                                        conn,
                                        tid,
                                        data.get("moods", []),
                                        data.get("activities", []),
                                    )
                                if data.get("language") and data["language"] != "Unknown":
                                    upsert_track_language(
                                        conn,
                                        track_id=tid,
                                        language=str(data["language"]),
                                        language_code=str(data.get("language_code") or "und"),
                                        confidence=0.72,
                                        classification_source="llm_enrichment",
                                        user_override=False,
                                    )
                                mark_track_cloud_enriched(
                                    conn,
                                    tid,
                                    genre=data.get("genre"),
                                    evidence_summary=data.get("evidence_summary"),
                                )
                                with self._lock:
                                    self._progress.cloud_enriched_count += 1

            with self._lock:
                if self._progress.status != "cancelled":
                    self._progress.status = "completed"
                self._progress.current_track_id = None
                self._progress.current_track_title = None
        except Exception as exc:
            with self._lock:
                self._progress.status = "failed"
                self._progress.last_error = str(exc)[:240]
