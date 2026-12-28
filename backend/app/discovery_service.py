"""Public music metadata discovery via MusicBrainz, ListenBrainz, and Cover Art Archive."""

from __future__ import annotations

import os
import sqlite3
import threading
import time
from typing import Any

import httpx

from app.database import get_metadata_cache, query_tracks, set_metadata_cache

MUSICBRAINZ_BASE = "https://musicbrainz.org/ws/2"
LISTENBRAINZ_BASE = "https://api.listenbrainz.org/1"
COVERART_BASE = "https://coverartarchive.org"


class DiscoveryError(Exception):
    """Controlled error for online metadata discovery failures."""

    def __init__(self, message: str, *, status_code: int = 502) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code


class MusicDiscoveryService:
    """Rate-limited, cached client for MusicBrainz, ListenBrainz, and Cover Art Archive."""

    def __init__(self, *, timeout_sec: float = 10.0) -> None:
        self._timeout = timeout_sec
        self._rate_lock = threading.Lock()
        self._last_mb_call = 0.0

    def _user_agent(self) -> str:
        contact = os.environ.get("MUSICBRAINZ_CONTACT", "").strip() or "musictrail-local@example.com"
        return f"MusicTrailAI/0.2.0 ({contact})"

    def _mb_get(self, path: str, params: dict[str, Any]) -> dict[str, Any]:
        headers = {
            "User-Agent": self._user_agent(),
            "Accept": "application/json",
        }
        with self._rate_lock:
            elapsed = time.monotonic() - self._last_mb_call
            if elapsed < 1.05:
                time.sleep(1.05 - elapsed)
            self._last_mb_call = time.monotonic()

        last_err: Exception | None = None
        for attempt in range(2):
            try:
                with httpx.Client(timeout=self._timeout) as client:
                    resp = client.get(f"{MUSICBRAINZ_BASE}{path}", params={**params, "fmt": "json"}, headers=headers)
                if resp.status_code == 503 or resp.status_code == 429:
                    if attempt == 0:
                        time.sleep(1.2)
                        continue
                    raise DiscoveryError("MusicBrainz rate limit reached. Please try again shortly.", status_code=429)
                resp.raise_for_status()
                return resp.json()
            except DiscoveryError:
                raise
            except httpx.TimeoutException as exc:
                last_err = exc
            except Exception as exc:
                last_err = exc
        raise DiscoveryError(f"MusicBrainz request failed: {last_err}")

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

    def search_recordings(
        self,
        conn: sqlite3.Connection,
        *,
        title: str | None = None,
        artist: str | None = None,
        album: str | None = None,
        library_id: int | None = None,
        limit: int = 10,
    ) -> dict[str, Any]:
        """Search recordings on MusicBrainz and cross-check local library availability."""
        terms: list[str] = []
        if title and title.strip():
            terms.append(f'recording:"{title.strip()}"')
        if artist and artist.strip():
            terms.append(f'artist:"{artist.strip()}"')
        if album and album.strip():
            terms.append(f'release:"{album.strip()}"')
        if not terms:
            raise DiscoveryError("Provide at least a song title, artist, or album to search.", status_code=400)

        query_str = " AND ".join(terms)
        cache_key = f"mb:rec:{query_str.lower()}:{limit}"
        cached = get_metadata_cache(conn, cache_key)
        if cached is None:
            raw = self._mb_get("/recording", {"query": query_str, "limit": limit})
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
            cached = {"items": items, "count": len(items)}
            set_metadata_cache(conn, cache_key=cache_key, provider="musicbrainz", payload=cached, ttl_seconds=1800)

        local_tracks = query_tracks(conn, library_id=library_id) if library_id is not None else []
        local_index = {
            (str(t.get("title", "")).strip().lower(), str(t.get("artist", "")).strip().lower()): str(t["track_id"])
            for t in local_tracks
        }

        enriched = []
        for item in cached["items"]:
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

    def get_artist_details(
        self,
        conn: sqlite3.Connection,
        *,
        artist_name: str | None = None,
        artist_mbid: str | None = None,
    ) -> dict[str, Any]:
        """Fetch verified artist metadata, genres/tags, and ListenBrainz top recordings."""
        mbid = artist_mbid
        if not mbid and artist_name:
            search = self._mb_get("/artist", {"query": f'artist:"{artist_name.strip()}"', "limit": 3})
            artists = search.get("artists", [])
            if not artists:
                raise DiscoveryError(f"Artist '{artist_name}' was not found on MusicBrainz.", status_code=404)
            mbid = str(artists[0]["id"])
        if not mbid:
            raise DiscoveryError("Artist name or MBID is required.", status_code=400)

        cache_key = f"mb:artist:{mbid}"
        cached = get_metadata_cache(conn, cache_key)
        if cached is not None:
            return cached

        artist_data = self._mb_get(f"/artist/{mbid}", {"inc": "tags+genres+artist-rels"})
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

        lb_pop = self._lb_get(f"/popularity/top-recordings-for-artist/{mbid}")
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

        payload = {
            "mbid": mbid,
            "name": artist_data.get("name", artist_name or "Unknown"),
            "country": artist_data.get("country"),
            "type": artist_data.get("type"),
            "genres": genres[:8],
            "tags": tags[:10],
            "related_artists": related[:10],
            "popular_recordings": popular_recordings,
            "external_url": f"https://musicbrainz.org/artist/{mbid}",
        }
        set_metadata_cache(conn, cache_key=cache_key, provider="musicbrainz+listenbrainz", payload=payload, ttl_seconds=3600)
        return payload
