"""Unified bulk song request parser, deduplicator, and persistent batch processor."""

from __future__ import annotations

import csv
import io
import sqlite3
import uuid
from typing import Any

from app.database import (
    create_bulk_batch,
    get_bulk_batch,
    query_tracks,
    update_bulk_batch_item,
)


def parse_bulk_lines(raw_text: str, *, fmt: str = "text") -> list[dict[str, str | None]]:
    """Parse pasted lines, TXT, or CSV into deduplicated {title, artist} requests."""
    entries: list[dict[str, str | None]] = []
    if fmt == "csv":
        reader = csv.reader(io.StringIO(raw_text))
        rows = list(reader)
        for idx, row in enumerate(rows):
            cells = [c.strip() for c in row if c and c.strip()]
            if not cells:
                continue
            if idx == 0 and cells[0].lower() in {"title", "song", "song title", "track"}:
                continue
            title = cells[0]
            artist = cells[1] if len(cells) > 1 else None
            entries.append({"title": title, "artist": artist})
    else:
        for line in raw_text.splitlines():
            cleaned = line.strip()
            if not cleaned or cleaned.startswith("#"):
                continue
            if " - " in cleaned:
                title, artist = cleaned.split(" - ", 1)
                entries.append({"title": title.strip(), "artist": artist.strip() or None})
            elif "\t" in cleaned:
                title, artist = cleaned.split("\t", 1)
                entries.append({"title": title.strip(), "artist": artist.strip() or None})
            else:
                entries.append({"title": cleaned, "artist": None})

    seen: set[tuple[str, str]] = set()
    deduped: list[dict[str, str | None]] = []
    for entry in entries:
        title = (entry["title"] or "").strip()
        if not title:
            continue
        artist = entry["artist"].strip() if entry.get("artist") else None
        key = (title.lower(), (artist or "").lower())
        if key in seen:
            continue
        seen.add(key)
        deduped.append({"title": title, "artist": artist})
    return deduped


def create_and_process_batch(
    conn: sqlite3.Connection,
    *,
    thread_id: str,
    raw_text: str,
    input_type: str = "bulk_text",
    library_id: int | None = None,
) -> dict[str, Any]:
    """Create a persistent bulk batch and optionally match against local library."""
    fmt = "csv" if input_type == "csv_import" else "text"
    parsed = parse_bulk_lines(raw_text, fmt=fmt)
    if not parsed:
        raise ValueError("No valid song requests found in bulk input.")

    batch_id = f"batch-{uuid.uuid4().hex[:10]}"
    items = [
        {
            "item_id": f"bi-{uuid.uuid4().hex[:10]}",
            "title": entry["title"],
            "artist": entry["artist"],
            "status": "pending",
        }
        for entry in parsed
    ]
    create_bulk_batch(
        conn,
        batch_id=batch_id,
        thread_id=thread_id,
        input_type=input_type,
        items=items,
    )
    if library_id is not None:
        return process_bulk_batch(conn, batch_id=batch_id, library_id=library_id)
    return get_bulk_batch(conn, batch_id)  # type: ignore[return-value]


def process_bulk_batch(
    conn: sqlite3.Connection,
    *,
    batch_id: str,
    library_id: int,
) -> dict[str, Any]:
    """Search local library for unfinished bulk items, skipping already completed items."""
    batch = get_bulk_batch(conn, batch_id)
    if not batch:
        raise ValueError(f"Bulk batch '{batch_id}' not found.")

    all_tracks = query_tracks(conn, library_id=library_id)
    for item in batch["items"]:
        if item["status"] in {"completed", "found_local", "cancelled"}:
            continue

        title_q = str(item["title"]).strip().lower()
        artist_q = str(item["artist"] or "").strip().lower()
        matches = []
        for tr in all_tracks:
            t_title = str(tr.get("title") or "").lower()
            t_artist = str(tr.get("artist") or "").lower()
            if title_q in t_title and (not artist_q or artist_q in t_artist):
                matches.append(tr)

        if len(matches) == 1:
            update_bulk_batch_item(
                conn,
                item_id=item["item_id"],
                status="found_local",
                matched_track_ids=[str(matches[0]["track_id"])],
                notes=f"Matched '{matches[0]['title']}' by {matches[0]['artist']}",
            )
        elif len(matches) > 1:
            update_bulk_batch_item(
                conn,
                item_id=item["item_id"],
                status="multiple_matches",
                matched_track_ids=[str(m["track_id"]) for m in matches[:10]],
                notes=f"{len(matches)} local matches found; clarification needed.",
            )
        else:
            update_bulk_batch_item(
                conn,
                item_id=item["item_id"],
                status="awaiting_clarification",
                matched_track_ids=[],
                notes="Not found in local library; search online metadata or import audio.",
            )

    return get_bulk_batch(conn, batch_id)  # type: ignore[return-value]
