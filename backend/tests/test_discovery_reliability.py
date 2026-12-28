"""Automated tests for Online Discovery reliability, shared rate limiting, caching, and fallback."""

from __future__ import annotations

import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import httpx
import pytest

from app import discovery_service
from app.database import get_connection, init_db, set_metadata_cache
from app.discovery_service import (
    _MB_RATE_LIMITER,
    DiscoveryError,
    ITunesSearchProvider,
    MusicDiscoveryService,
)


def _init_test_db(tmp_path: Path) -> Path:
    db_path = tmp_path / "disc.db"
    init_db(db_path)
    return db_path


def test_shared_rate_limiter_across_multiple_instances(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _MB_RATE_LIMITER.reset_for_tests()
    db_path = _init_test_db(tmp_path)
    call_times: list[float] = []

    class _MockResp:
        status_code = 200
        headers: dict[str, str] = {}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"recordings": []}

    def fake_get(self: Any, url: str, **kwargs: Any) -> _MockResp:
        call_times.append(time.monotonic())
        return _MockResp()

    monkeypatch.setattr(httpx.Client, "get", fake_get)

    s1 = MusicDiscoveryService()
    s2 = MusicDiscoveryService()
    with get_connection(db_path) as conn:
        s1.search_recordings(conn, title="Munbe Vaa", limit=2)
        s2.search_recordings(conn, title="Vaseegara", limit=2)

    assert len(call_times) == 2
    assert call_times[1] - call_times[0] >= 1.0


def test_concurrent_identical_requests_deduplicated(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _MB_RATE_LIMITER.reset_for_tests()
    db_path = _init_test_db(tmp_path)
    upstream_calls = 0
    lock = threading.Lock()

    class _MockResp:
        status_code = 200
        headers: dict[str, str] = {}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {
                "recordings": [
                    {
                        "id": "mb-1",
                        "title": "Munbe Vaa",
                        "artist-credit": [{"name": "A. R. Rahman"}],
                        "releases": [],
                        "tags": [],
                    }
                ]
            }

    def fake_get(self: Any, url: str, **kwargs: Any) -> _MockResp:
        nonlocal upstream_calls
        time.sleep(0.25)
        with lock:
            upstream_calls += 1
        return _MockResp()

    monkeypatch.setattr(httpx.Client, "get", fake_get)

    def _worker() -> dict[str, Any]:
        with get_connection(db_path) as conn:
            return MusicDiscoveryService().search_recordings(conn, title="Munbe Vaa", limit=3)

    with ThreadPoolExecutor(max_workers=3) as pool:
        results = list(pool.map(lambda _: _worker(), range(3)))

    assert upstream_calls == 1
    assert all(len(r["items"]) == 1 for r in results)


def test_http_429_retry_after_and_503_distinction(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _MB_RATE_LIMITER.reset_for_tests()
    db_path = _init_test_db(tmp_path)
    attempts = 0
    sleep_calls: list[float] = []

    class _Resp429:
        status_code = 429
        headers = {"Retry-After": "2"}

        def raise_for_status(self) -> None:
            raise AssertionError("Should not raise_for_status on 429")

    class _Resp200:
        status_code = 200
        headers: dict[str, str] = {}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"recordings": [{"id": "mb-2", "title": "Munbe Vaa", "artist-credit": [], "releases": [], "tags": []}]}

    def fake_get(self: Any, url: str, **kwargs: Any) -> Any:
        nonlocal attempts
        attempts += 1
        return _Resp429() if attempts == 1 else _Resp200()

    monkeypatch.setattr(httpx.Client, "get", fake_get)
    monkeypatch.setattr(MusicDiscoveryService, "_sleep_backoff", lambda self, w, c: sleep_calls.append(w))

    with get_connection(db_path) as conn:
        res = MusicDiscoveryService().search_recordings(conn, title="Munbe Vaa", limit=2)
    assert attempts == 2
    assert sleep_calls and sleep_calls[0] >= 2.0
    assert len(res["items"]) == 1

    # Persistent 503 with fallback also failing -> error_kind == "service_unavailable"
    class _Resp503:
        status_code = 503
        headers: dict[str, str] = {}

    monkeypatch.setattr(httpx.Client, "get", lambda self, url, **kwargs: _Resp503())
    monkeypatch.setattr(
        ITunesSearchProvider,
        "search_recordings",
        lambda self, **kwargs: (_ for _ in ()).throw(DiscoveryError("Fallback failed", status_code=503)),
    )
    with get_connection(db_path) as conn:
        with pytest.raises(DiscoveryError) as exc_info:
            MusicDiscoveryService().search_recordings(conn, title="Unknown Outage Song", limit=2)
    assert exc_info.value.status_code == 503
    assert exc_info.value.error_kind == "service_unavailable"


def test_normalized_cache_stale_fallback_and_provider_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _MB_RATE_LIMITER.reset_for_tests()
    db_path = _init_test_db(tmp_path)

    # 1. Normalized query hits cache
    with get_connection(db_path) as conn:
        set_metadata_cache(
            conn,
            cache_key="mb:rec:munbe vaa||:5",
            provider="musicbrainz",
            payload={"items": [{"mbid": "cached-1", "title": "Munbe Vaa", "artist": "A. R. Rahman", "source": "MusicBrainz"}], "count": 1},
            ttl_seconds=1800,
        )
        res = MusicDiscoveryService().search_recordings(conn, title="  Munbe   Vaa  ", limit=5)
        assert res["from_cache"] is True
        assert res["stale"] is False
        assert res["items"][0]["mbid"] == "cached-1"

        # 2. Expired cache serves stale fallback when MusicBrainz fails
        set_metadata_cache(
            conn,
            cache_key="mb:rec:stale song||:5",
            provider="musicbrainz",
            payload={"items": [{"mbid": "stale-1", "title": "Stale Song", "artist": "Artist", "source": "MusicBrainz"}], "count": 1},
            ttl_seconds=-60,
        )

    monkeypatch.setattr(
        MusicDiscoveryService,
        "_mb_get",
        lambda self, *args, **kwargs: (_ for _ in ()).throw(DiscoveryError("503", status_code=503, error_kind="service_unavailable")),
    )
    with get_connection(db_path) as conn:
        stale_res = MusicDiscoveryService().search_recordings(conn, title="Stale Song", limit=5)
        assert stale_res["stale"] is True
        assert stale_res["from_cache"] is True
        assert "cached results" in stale_res["status_note"].lower()

        # 3. No cache -> iTunes fallback provider
        monkeypatch.setattr(
            ITunesSearchProvider,
            "search_recordings",
            lambda self, **kwargs: [
                {
                    "mbid": "itunes:777",
                    "title": "Munbe Vaa",
                    "artist": "A. R. Rahman",
                    "album": "Sillunu Oru Kaadhal",
                    "duration_sec": 350.0,
                    "tags": ["Soundtrack"],
                    "artwork_url": "https://example.org/art.jpg",
                    "external_url": "https://music.apple.com/track/777",
                    "source": "iTunes Search (Fallback)",
                    "fallback_used": True,
                }
            ],
        )
        fb_res = MusicDiscoveryService().search_recordings(conn, title="Fresh Fallback", limit=5)
        assert fb_res["fallback_used"] is True
        assert fb_res["items"][0]["source"] == "iTunes Search (Fallback)"


def test_cancellation_and_empty_results(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _MB_RATE_LIMITER.reset_for_tests()
    db_path = _init_test_db(tmp_path)

    cancel_ev = threading.Event()
    cancel_ev.set()
    with get_connection(db_path) as conn:
        with pytest.raises(DiscoveryError) as exc_info:
            MusicDiscoveryService().search_recordings(conn, title="Cancelled Song", cancel_event=cancel_ev)
    assert exc_info.value.error_kind == "cancelled"

    class _EmptyResp:
        status_code = 200
        headers: dict[str, str] = {}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict[str, Any]:
            return {"recordings": []}

    monkeypatch.setattr(httpx.Client, "get", lambda self, url, **kwargs: _EmptyResp())
    with get_connection(db_path) as conn:
        empty_res = MusicDiscoveryService().search_recordings(conn, title="NoSuchSongXYZ999", limit=5)
    assert empty_res["items"] == []
    assert empty_res["from_cache"] is False
