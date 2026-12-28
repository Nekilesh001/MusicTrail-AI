"""Public music metadata discovery via MusicBrainz, ListenBrainz, Cover Art Archive, and iTunes Search fallback."""

from __future__ import annotations

import logging
import os
import random
import sqlite3
import threading
import time
from abc import ABC, abstractmethod
from email.utils import parsedate_to_datetime
from typing import Any, Callable

import httpx

from app.database import get_metadata_cache, query_tracks, set_metadata_cache
from app.llm.provider_factory import load_local_dotenv

logger = logging.getLogger("musictrail.discovery")

MUSICBRAINZ_BASE = "https://musicbrainz.org/ws/2"
LISTENBRAINZ_BASE = "https://api.listenbrainz.org/1"
COVERART_BASE = "https://coverartarchive.org"
ITUNES_SEARCH_BASE = "https://itunes.apple.com/search"
PROJECT_URL = "https://github.com/Nekilesh001/MusicTrail-AI"

MAX_RETRY_ATTEMPTS = 4
MIN_MB_INTERVAL_SEC = 1.1


def _normalize_query(text: str | None) -> str:
    if not text:
        return ""
    return " ".join(text.strip().lower().split())


def _parse_retry_after(header_val: str | None) -> float | None:
    if not header_val:
        return None
    raw = header_val.strip()
    if not raw:
        return None
    try:
        secs = float(raw)
        return max(1.1, min(secs, 12.0))
    except ValueError:
        pass
    try:
        dt = parsedate_to_datetime(raw)
        delta = dt.timestamp() - time.time()
        return max(1.1, min(delta, 12.0))
    except Exception:
        return None


class SharedRateLimiter:
    """Process-wide thread-safe rate limiter shared across all discovery instances."""

    def __init__(self, min_interval_sec: float = MIN_MB_INTERVAL_SEC) -> None:
        self.min_interval_sec = float(min_interval_sec)
        self._lock = threading.Lock()
        self._next_allowed_at = 0.0

    def wait_turn(self, cancel_event: threading.Event | None = None) -> None:
        """Reserve the next outgoing slot and sleep outside the lock if needed."""
        with self._lock:
            now = time.monotonic()
            wait_for = max(0.0, self._next_allowed_at - now)
            slot_time = max(now, self._next_allowed_at)
            self._next_allowed_at = slot_time + self.min_interval_sec

        if wait_for > 0:
            if cancel_event is not None:
                if cancel_event.wait(timeout=wait_for):
                    raise DiscoveryError("Online discovery request cancelled.", status_code=499, error_kind="cancelled")
            else:
                time.sleep(wait_for)

    def mark_request(self) -> None:
        """Record actual outgoing request completion/dispatch time."""
        with self._lock:
            target = time.monotonic() + self.min_interval_sec
            if target > self._next_allowed_at:
                self._next_allowed_at = target

    def penalize(self, delay_sec: float) -> None:
        """Push back the next shared slot when a provider returns 429/503."""
        with self._lock:
            target = time.monotonic() + max(self.min_interval_sec, min(delay_sec, 12.0))
            if target > self._next_allowed_at:
                self._next_allowed_at = target

    def reset_for_tests(self) -> None:
        with self._lock:
            self._next_allowed_at = 0.0


_MB_RATE_LIMITER = SharedRateLimiter(min_interval_sec=MIN_MB_INTERVAL_SEC)
_ITUNES_RATE_LIMITER = SharedRateLimiter(min_interval_sec=0.4)

_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_CALLS: dict[str, dict[str, Any]] = {}


def _run_deduplicated(key: str, fn: Callable[[], Any]) -> Any:
    """Deduplicate identical simultaneous upstream requests across threads."""
    with _INFLIGHT_LOCK:
        existing = _INFLIGHT_CALLS.get(key)
        if existing is None:
            event = threading.Event()
            entry: dict[str, Any] = {"event": event, "result": None, "error": None}
            _INFLIGHT_CALLS[key] = entry
            is_leader = True
        else:
            event = existing["event"]
            entry = existing
            is_leader = False

    if not is_leader:
        event.wait(timeout=30.0)
        if entry["error"] is not None:
            raise entry["error"]
        return entry["result"]

    try:
        res = fn()
        entry["result"] = res
        return res
    except Exception as exc:
        entry["error"] = exc
        raise
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT_CALLS.pop(key, None)
        event.set()


class DiscoveryError(Exception):
    """Controlled error for online metadata discovery failures."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 502,
        error_kind: str = "provider_error",
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_kind = error_kind


class MetadataProvider(ABC):
    """Provider-independent interface for public music metadata discovery."""

    provider_name: str

    @abstractmethod
    def search_recordings(
        self,
        *,
        title: str | None = None,
        artist: str | None = None,
        album: str | None = None,
        limit: int = 10,
        cancel_event: threading.Event | None = None,
    ) -> list[dict[str, Any]]:
        """Search recordings and return normalized candidate dictionaries."""

    @abstractmethod
    def search_artist_recordings(
        self,
        *,
        artist_name: str,
        limit: int = 10,
        cancel_event: threading.Event | None = None,
    ) -> list[dict[str, Any]]:
        """Fallback recording search for an artist."""


class ITunesSearchProvider(MetadataProvider):
    """Documented free-access iTunes Search API fallback provider (no API key required)."""

    provider_name = "iTunes Search"

    def __init__(self, *, timeout_sec: float = 10.0) -> None:
        self._timeout = timeout_sec

    def _query(
        self,
        *,
        term: str,
        entity: str = "song",
        limit: int = 10,
        cancel_event: threading.Event | None = None,
    ) -> list[dict[str, Any]]:
        _ITUNES_RATE_LIMITER.wait_turn(cancel_event=cancel_event)
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.get(
                    ITUNES_SEARCH_BASE,
                    params={"term": term, "media": "music", "entity": entity, "limit": limit},
                )
            resp.raise_for_status()
            data = resp.json()
            return list(data.get("results", []))
        except httpx.TimeoutException as exc:
            raise DiscoveryError(
                "Fallback metadata provider timed out.",
                status_code=504,
                error_kind="network_timeout",
            ) from exc
        except httpx.ConnectError as exc:
            raise DiscoveryError(
                "Unable to reach online metadata providers (offline or DNS error).",
                status_code=503,
                error_kind="offline",
            ) from exc
        except Exception as exc:
            raise DiscoveryError(f"Fallback metadata provider failed: {exc}", status_code=502) from exc

    def _normalize_items(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        for r in rows:
            tid = str(r.get("trackId") or r.get("collectionId") or "")
            items.append(
                {
                    "mbid": f"itunes:{tid}" if tid else "",
                    "title": str(r.get("trackName") or r.get("collectionName") or "Unknown"),
                    "artist": str(r.get("artistName") or "Unknown Artist"),
                    "artist_mbid": str(r.get("artistId")) if r.get("artistId") else None,
                    "album": str(r.get("collectionName") or ""),
                    "release_mbid": str(r.get("collectionId")) if r.get("collectionId") else None,
                    "duration_sec": round(float(r["trackTimeMillis"]) / 1000.0, 1) if r.get("trackTimeMillis") else None,
                    "tags": [str(r["primaryGenreName"])] if r.get("primaryGenreName") else [],
                    "artwork_url": r.get("artworkUrl100"),
                    "external_url": r.get("trackViewUrl") or "",
                    "source": "iTunes Search (Fallback)",
                    "fallback_used": True,
                }
            )
        return items

    def search_recordings(
        self,
        *,
        title: str | None = None,
        artist: str | None = None,
        album: str | None = None,
        limit: int = 10,
        cancel_event: threading.Event | None = None,
    ) -> list[dict[str, Any]]:
        term_parts = [p.strip() for p in (title, artist, album) if p and p.strip()]
        if not term_parts:
            return []
        rows = self._query(term=" ".join(term_parts), limit=limit, cancel_event=cancel_event)
        return self._normalize_items(rows)

    def search_artist_recordings(
        self,
        *,
        artist_name: str,
        limit: int = 10,
        cancel_event: threading.Event | None = None,
    ) -> list[dict[str, Any]]:
        rows = self._query(term=artist_name.strip(), limit=limit, cancel_event=cancel_event)
        return self._normalize_items(rows)


class MusicDiscoveryService(MetadataProvider):
    """Process-wide rate-limited, cached client for MusicBrainz, ListenBrainz, Cover Art Archive, and fallback."""

    provider_name = "MusicBrainz"

    def __init__(self, *, timeout_sec: float = 10.0) -> None:
        self._timeout = timeout_sec
        self._fallback_provider = ITunesSearchProvider(timeout_sec=timeout_sec)

    def _user_agent(self) -> str:
        load_local_dotenv()
        contact = os.environ.get("MUSICBRAINZ_CONTACT", "").strip()
        ident = contact if contact else PROJECT_URL
        return f"MusicTrailAI/0.2.0 ({ident})"

    def _sleep_backoff(self, wait_sec: float, cancel_event: threading.Event | None) -> None:
        if cancel_event is not None:
            if cancel_event.wait(timeout=wait_sec):
                raise DiscoveryError("Online discovery request cancelled.", status_code=499, error_kind="cancelled")
        else:
            time.sleep(wait_sec)

    def _mb_get(
        self,
        path: str,
        params: dict[str, Any],
        *,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        headers = {
            "User-Agent": self._user_agent(),
            "Accept": "application/json",
        }
        last_err_kind = "provider_error"
        last_msg = "MusicBrainz request failed."

        for attempt in range(MAX_RETRY_ATTEMPTS):
            if cancel_event is not None and cancel_event.is_set():
                raise DiscoveryError("Online discovery request cancelled.", status_code=499, error_kind="cancelled")

            try:
                with httpx.Client(timeout=self._timeout) as client:
                    _MB_RATE_LIMITER.wait_turn(cancel_event=cancel_event)
                    try:
                        resp = client.get(f"{MUSICBRAINZ_BASE}{path}", params={**params, "fmt": "json"}, headers=headers)
                    finally:
                        _MB_RATE_LIMITER.mark_request()

                resp_headers = getattr(resp, "headers", None) or {}
                if resp.status_code == 429:
                    retry_after = _parse_retry_after(resp_headers.get("Retry-After"))
                    backoff = retry_after if retry_after is not None else min(1.5 * (2**attempt) + random.uniform(0.05, 0.35), 12.0)
                    _MB_RATE_LIMITER.penalize(backoff)
                    logger.warning("MusicBrainz HTTP 429 on %s (attempt %d/%d, wait=%.2fs)", path, attempt + 1, MAX_RETRY_ATTEMPTS, backoff)
                    last_err_kind = "rate_limited"
                    last_msg = "MusicBrainz rate limit reached (HTTP 429). Please try again shortly."
                    if attempt < MAX_RETRY_ATTEMPTS - 1:
                        self._sleep_backoff(backoff, cancel_event)
                        continue
                    raise DiscoveryError(last_msg, status_code=429, error_kind="rate_limited")

                if resp.status_code == 503:
                    retry_after = _parse_retry_after(resp_headers.get("Retry-After"))
                    backoff = retry_after if retry_after is not None else min(1.4 * (2**attempt) + random.uniform(0.05, 0.35), 12.0)
                    _MB_RATE_LIMITER.penalize(backoff)
                    logger.warning("MusicBrainz HTTP 503 on %s (attempt %d/%d, wait=%.2fs)", path, attempt + 1, MAX_RETRY_ATTEMPTS, backoff)
                    last_err_kind = "service_unavailable"
                    last_msg = "MusicBrainz service is temporarily unavailable (HTTP 503). Please try again shortly."
                    if attempt < MAX_RETRY_ATTEMPTS - 1:
                        self._sleep_backoff(backoff, cancel_event)
                        continue
                    raise DiscoveryError(last_msg, status_code=503, error_kind="service_unavailable")

                if resp.status_code == 400:
                    raise DiscoveryError("Invalid MusicBrainz search request.", status_code=400, error_kind="invalid_request")
                if resp.status_code == 404:
                    raise DiscoveryError("Requested MusicBrainz resource was not found.", status_code=404, error_kind="not_found")

                resp.raise_for_status()
                return resp.json()

            except DiscoveryError:
                raise
            except httpx.TimeoutException as exc:
                last_err_kind = "network_timeout"
                last_msg = f"MusicBrainz request timed out: {exc}"
                logger.warning("MusicBrainz timeout on %s (attempt %d/%d)", path, attempt + 1, MAX_RETRY_ATTEMPTS)
                if attempt < MAX_RETRY_ATTEMPTS - 1:
                    self._sleep_backoff(min(1.2 * (2**attempt), 8.0), cancel_event)
                    continue
                raise DiscoveryError(last_msg, status_code=504, error_kind="network_timeout") from exc
            except httpx.ConnectError as exc:
                last_err_kind = "offline"
                last_msg = "Unable to reach MusicBrainz (offline or connection refused)."
                logger.warning("MusicBrainz connection error on %s: %s", path, exc)
                raise DiscoveryError(last_msg, status_code=503, error_kind="offline") from exc
            except Exception as exc:
                last_err_kind = "provider_error"
                last_msg = f"MusicBrainz request failed: {exc}"
                logger.warning("MusicBrainz error on %s: %s", path, exc)
                if attempt < MAX_RETRY_ATTEMPTS - 1:
                    self._sleep_backoff(1.2, cancel_event)
                    continue
                raise DiscoveryError(last_msg, status_code=502, error_kind=last_err_kind) from exc

        raise DiscoveryError(last_msg, status_code=503, error_kind=last_err_kind)

    def _lb_get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            with httpx.Client(timeout=self._timeout) as client:
                resp = client.get(
                    f"{LISTENBRAINZ_BASE}{path}",
                    params=params or {},
                    headers={"User-Agent": self._user_agent()},
                )
            if resp.status_code >= 400:
                return None
            return resp.json()
        except Exception:
            return None

    def _cover_art_url(self, release_mbid: str | None) -> str | None:
        if not release_mbid:
            return None
        return f"{COVERART_BASE}/release/{release_mbid}/front-250"

    def search_artist_recordings(
        self,
        *,
        artist_name: str,
        limit: int = 10,
        cancel_event: threading.Event | None = None,
    ) -> list[dict[str, Any]]:
        return self._fallback_provider.search_artist_recordings(
            artist_name=artist_name,
            limit=limit,
            cancel_event=cancel_event,
        )

    def _enrich_local_availability(
        self,
        conn: sqlite3.Connection,
        items: list[dict[str, Any]],
        library_id: int | None,
    ) -> dict[str, Any]:
        local_tracks = query_tracks(conn, library_id=library_id) if library_id is not None else []
        local_index = {
            (str(t.get("title", "")).strip().lower(), str(t.get("artist", "")).strip().lower()): str(t["track_id"])
            for t in local_tracks
        }
        enriched = []
        for item in items:
            key = (str(item["title"]).strip().lower(), str(item["artist"]).strip().lower())
            local_tid = local_index.get(key)
            enriched.append(
                {
                    **item,
                    "availability_status": "local_playable" if local_tid else "online_metadata",
                    "local_track_id": local_tid,
                }
            )
        ambiguous = len({(i["title"].lower(), i["artist"].lower()) for i in enriched}) > 1 or len(enriched) > 1
        return {
            "items": enriched,
            "ambiguous": ambiguous,
            "requires_clarification": len(enriched) > 1,
        }

    def search_recordings(
        self,
        conn: sqlite3.Connection | None = None,
        *,
        title: str | None = None,
        artist: str | None = None,
        album: str | None = None,
        library_id: int | None = None,
        limit: int = 10,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Search recordings on MusicBrainz (with SQLite cache, dedup, stale fallback, and iTunes fallback)."""
        norm_title = _normalize_query(title)
        norm_artist = _normalize_query(artist)
        norm_album = _normalize_query(album)
        terms: list[str] = []
        if norm_title:
            terms.append(f'recording:"{norm_title}"')
        if norm_artist:
            terms.append(f'artist:"{norm_artist}"')
        if norm_album:
            terms.append(f'release:"{norm_album}"')
        if not terms:
            raise DiscoveryError(
                "Provide at least a song title, artist, or album to search.",
                status_code=400,
                error_kind="invalid_request",
            )

        query_str = " AND ".join(terms)
        cache_key = f"mb:rec:{norm_title}|{norm_artist}|{norm_album}:{limit}"

        cached = get_metadata_cache(conn, cache_key) if conn is not None else None
        if cached is not None:
            result = self._enrich_local_availability(conn, cached["items"], library_id) if conn is not None else {"items": cached["items"], "ambiguous": False, "requires_clarification": False}
            return {**result, "from_cache": True, "stale": False, "provider": "MusicBrainz"}

        def _fetch_mb() -> dict[str, Any]:
            mb_kw = {"cancel_event": cancel_event} if cancel_event is not None else {}
            raw = self._mb_get("/recording", {"query": query_str, "limit": limit}, **mb_kw)
            recordings = raw.get("recordings", [])
            items: list[dict[str, Any]] = []
            for r in recordings:
                artists_list = [
                    ac.get("name") or ac.get("artist", {}).get("name", "")
                    for ac in r.get("artist-credit", [])
                    if isinstance(ac, dict)
                ]
                artist_mbid = None
                for ac in r.get("artist-credit", []):
                    if isinstance(ac, dict) and isinstance(ac.get("artist"), dict):
                        artist_mbid = ac["artist"].get("id")
                        break
                releases = r.get("releases", [])
                release_id = releases[0].get("id") if releases else None
                release_title = releases[0].get("title") if releases else ""
                tags = [t.get("name") for t in r.get("tags", []) if isinstance(t, dict) and t.get("name")]
                items.append(
                    {
                        "mbid": r.get("id", ""),
                        "title": r.get("title", "Unknown"),
                        "artist": ", ".join(a for a in artists_list if a) or "Unknown Artist",
                        "artist_mbid": artist_mbid,
                        "album": release_title or "",
                        "release_mbid": release_id,
                        "duration_sec": round((r.get("length") or 0) / 1000.0, 1) if r.get("length") else None,
                        "tags": tags[:6],
                        "artwork_url": self._cover_art_url(release_id),
                        "external_url": f"https://musicbrainz.org/recording/{r.get('id', '')}",
                        "source": "MusicBrainz",
                    }
                )
            return {"items": items, "count": len(items)}

        try:
            fresh = _run_deduplicated(cache_key, _fetch_mb)
            if conn is not None:
                set_metadata_cache(conn, cache_key=cache_key, provider="musicbrainz", payload=fresh, ttl_seconds=1800)
                enriched = self._enrich_local_availability(conn, fresh["items"], library_id)
            else:
                enriched = {"items": fresh["items"], "ambiguous": len(fresh["items"]) > 1, "requires_clarification": len(fresh["items"]) > 1}
            return {**enriched, "from_cache": False, "stale": False, "provider": "MusicBrainz"}
        except DiscoveryError as primary_err:
            if primary_err.error_kind in {"invalid_request", "cancelled"}:
                raise
            # 1. Try stale SQLite cache on temporary provider outage
            stale = get_metadata_cache(conn, cache_key, allow_stale=True) if conn is not None else None
            if stale is not None:
                enriched = self._enrich_local_availability(conn, stale["items"], library_id) if conn is not None else {"items": stale["items"], "ambiguous": False, "requires_clarification": False}
                return {
                    **enriched,
                    "from_cache": True,
                    "stale": True,
                    "provider": "MusicBrainz (Cached)",
                    "status_note": "Using cached results (MusicBrainz temporarily unavailable).",
                }
            # 2. Try documented free-access fallback provider (iTunes Search)
            try:
                fb_items = self._fallback_provider.search_recordings(
                    title=title,
                    artist=artist,
                    album=album,
                    limit=limit,
                    cancel_event=cancel_event,
                )
                if conn is not None and fb_items:
                    set_metadata_cache(
                        conn,
                        cache_key=cache_key,
                        provider="itunes_fallback",
                        payload={"items": fb_items, "count": len(fb_items)},
                        ttl_seconds=900,
                    )
                enriched = self._enrich_local_availability(conn, fb_items, library_id) if conn is not None else {"items": fb_items, "ambiguous": len(fb_items) > 1, "requires_clarification": len(fb_items) > 1}
                return {
                    **enriched,
                    "from_cache": False,
                    "stale": False,
                    "fallback_used": True,
                    "provider": "iTunes Search (Fallback)",
                    "status_note": f"MusicBrainz unavailable ({primary_err.message}); showing fallback metadata from iTunes Search.",
                }
            except DiscoveryError:
                raise primary_err

    def get_artist_details(
        self,
        conn: sqlite3.Connection,
        *,
        artist_name: str | None = None,
        artist_mbid: str | None = None,
        cancel_event: threading.Event | None = None,
    ) -> dict[str, Any]:
        """Fetch verified artist metadata, genres/tags, and ListenBrainz top recordings."""
        norm_name = _normalize_query(artist_name)
        if not artist_mbid and not norm_name:
            raise DiscoveryError("Artist name or MBID is required.", status_code=400, error_kind="invalid_request")

        name_cache_key = f"mb:artist_id:{norm_name}" if norm_name else ""
        mbid = artist_mbid
        if not mbid and norm_name:
            cached_id = get_metadata_cache(conn, name_cache_key)
            if cached_id and cached_id.get("mbid"):
                mbid = str(cached_id["mbid"])

        detail_cache_key = f"mb:artist:{mbid}" if mbid else f"mb:artist_name:{norm_name}"
        if mbid:
            cached_detail = get_metadata_cache(conn, detail_cache_key)
            if cached_detail is not None:
                return {**cached_detail, "from_cache": True, "stale": False}

        def _fetch_artist() -> dict[str, Any]:
            resolved_mbid = mbid
            if not resolved_mbid and artist_name:
                mb_kw = {"cancel_event": cancel_event} if cancel_event is not None else {}
                search = self._mb_get("/artist", {"query": f'artist:"{artist_name.strip()}"', "limit": 3}, **mb_kw)
                artists = search.get("artists", [])
                if not artists:
                    raise DiscoveryError(
                        f"Artist '{artist_name}' was not found on MusicBrainz.",
                        status_code=404,
                        error_kind="not_found",
                    )
                resolved_mbid = str(artists[0]["id"])
                set_metadata_cache(conn, cache_key=name_cache_key, provider="musicbrainz", payload={"mbid": resolved_mbid}, ttl_seconds=3600)

            assert resolved_mbid is not None
            mb_kw = {"cancel_event": cancel_event} if cancel_event is not None else {}
            artist_data = self._mb_get(f"/artist/{resolved_mbid}", {"inc": "tags+genres+artist-rels"}, **mb_kw)
            tags = [t.get("name") for t in artist_data.get("tags", []) if isinstance(t, dict) and t.get("name")]
            genres = [g.get("name") for g in artist_data.get("genres", []) if isinstance(g, dict) and g.get("name")]
            related = []
            for rel in artist_data.get("relations", []):
                if isinstance(rel, dict) and isinstance(rel.get("artist"), dict):
                    related.append(
                        {
                            "mbid": rel["artist"].get("id"),
                            "name": rel["artist"].get("name"),
                            "type": rel.get("type", "related"),
                        }
                    )

            lb_pop = self._lb_get(f"/popularity/top-recordings-for-artist/{resolved_mbid}")
            popular_recordings = []
            if isinstance(lb_pop, list):
                for rec in lb_pop[:10]:
                    if isinstance(rec, dict):
                        popular_recordings.append(
                            {
                                "recording_mbid": rec.get("recording_mbid"),
                                "title": rec.get("recording_name") or rec.get("title") or "Unknown",
                                "listen_count": rec.get("total_listen_count"),
                            }
                        )

            return {
                "mbid": resolved_mbid,
                "name": artist_data.get("name", artist_name or "Unknown"),
                "country": artist_data.get("country"),
                "type": artist_data.get("type"),
                "genres": genres[:8],
                "tags": tags[:10],
                "related_artists": related[:10],
                "popular_recordings": popular_recordings,
                "external_url": f"https://musicbrainz.org/artist/{resolved_mbid}",
            }

        try:
            payload = _run_deduplicated(f"artist:{norm_name or artist_mbid}", _fetch_artist)
            set_metadata_cache(conn, cache_key=f"mb:artist:{payload['mbid']}", provider="musicbrainz+listenbrainz", payload=payload, ttl_seconds=3600)
            set_metadata_cache(conn, cache_key=f"mb:artist_name:{norm_name}", provider="musicbrainz+listenbrainz", payload=payload, ttl_seconds=3600)
            return {**payload, "from_cache": False, "stale": False}
        except DiscoveryError as err:
            if err.error_kind in {"invalid_request", "not_found", "cancelled"}:
                raise
            stale = get_metadata_cache(conn, detail_cache_key, allow_stale=True) or (
                get_metadata_cache(conn, f"mb:artist_name:{norm_name}", allow_stale=True) if norm_name else None
            )
            if stale is not None:
                return {**stale, "from_cache": True, "stale": True}
            if artist_name and artist_name.strip():
                try:
                    fb_items = self._fallback_provider.search_artist_recordings(
                        artist_name=artist_name.strip(),
                        limit=10,
                        cancel_event=cancel_event,
                    )
                    if fb_items:
                        genres_fb = list({t for item in fb_items for t in item.get("tags", [])})[:6]
                        return {
                            "mbid": str(fb_items[0].get("artist_mbid") or ""),
                            "name": str(fb_items[0].get("artist") or artist_name.strip()),
                            "country": None,
                            "type": None,
                            "genres": genres_fb,
                            "tags": genres_fb,
                            "related_artists": [],
                            "popular_recordings": [],
                            "fallback_recordings": fb_items,
                            "external_url": "",
                            "from_cache": False,
                            "stale": False,
                            "fallback_used": True,
                            "provider": "iTunes Search (Fallback)",
                            "status_note": (
                                f"MusicBrainz temporarily unavailable ({err.message}); "
                                f"popularity rankings unavailable, retrieved ordinary recordings via iTunes Search fallback."
                            ),
                        }
                except DiscoveryError:
                    pass
            raise
