"""Opt-in live online metadata discovery test (requires RUN_LIVE_DISCOVERY_TESTS=1 and network)."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from app.database import get_connection, init_db
from app.discovery_service import MusicDiscoveryService

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_LIVE_DISCOVERY_TESTS") != "1",
    reason="Set RUN_LIVE_DISCOVERY_TESTS=1 to execute live MusicBrainz/ListenBrainz/fallback tests.",
)


def test_live_discovery_queries(tmp_path: Path) -> None:
    db_path = tmp_path / "live_disc.db"
    init_db(db_path)
    svc = MusicDiscoveryService()

    with get_connection(db_path) as conn:
        munbe = svc.search_recordings(conn, title="Munbe Vaa", limit=3)
        assert len(munbe["items"]) >= 1

        arctic = svc.get_artist_details(conn, artist_name="Arctic Monkeys")
        assert arctic["name"]

        rahman = svc.get_artist_details(conn, artist_name="A. R. Rahman")
        assert rahman["name"]
