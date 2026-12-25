"""SQLite database management for MusicTrail AI."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def utc_expires_iso(minutes: int = 30) -> str:
    """Return a future UTC timestamp in ISO-8601 format."""
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def init_db(db_path: Path) -> None:
    """Initialize SQLite schema if it does not already exist."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS libraries (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                root_path TEXT UNIQUE NOT NULL,
                last_scanned_at TEXT
            );

            CREATE TABLE IF NOT EXISTS tracks (
                track_id TEXT PRIMARY KEY,
                library_id INTEGER NOT NULL,
                rel_path TEXT NOT NULL,
                title TEXT NOT NULL,
                artist TEXT NOT NULL,
                album TEXT NOT NULL,
                duration_sec REAL NOT NULL,
                fmt TEXT NOT NULL,
                file_size INTEGER NOT NULL,
                mtime_ns INTEGER NOT NULL,
                FOREIGN KEY (library_id) REFERENCES libraries(id) ON DELETE CASCADE,
                UNIQUE (library_id, rel_path)
            );

            CREATE INDEX IF NOT EXISTS idx_tracks_library_artist
                ON tracks (library_id, artist);

            CREATE TABLE IF NOT EXISTS playlists (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                library_id INTEGER NOT NULL,
                name TEXT NOT NULL,
                rel_path TEXT NOT NULL,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                FOREIGN KEY (library_id) REFERENCES libraries(id) ON DELETE CASCADE,
                UNIQUE (library_id, name)
            );

            CREATE TABLE IF NOT EXISTS playlist_proposals (
                proposal_id TEXT PRIMARY KEY,
                library_id INTEGER NOT NULL,
                root_path TEXT NOT NULL,
                playlist_name TEXT NOT NULL,
                track_ids_json TEXT NOT NULL,
                destination_rel_path TEXT NOT NULL,
                operation_type TEXT NOT NULL,
                storage_mode TEXT NOT NULL DEFAULT 'reference',
                include_m3u8 INTEGER NOT NULL DEFAULT 1,
                estimated_bytes INTEGER NOT NULL DEFAULT 0,
                copy_plan_json TEXT NOT NULL DEFAULT '[]',
                allow_replace INTEGER NOT NULL DEFAULT 0,
                existing_file_fingerprint TEXT,
                target_count INTEGER NOT NULL,
                status TEXT NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                consumed_at TEXT,
                FOREIGN KEY (library_id) REFERENCES libraries(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS app_preferences (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS agent_threads (
                thread_id TEXT PRIMARY KEY,
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_proposals_library_status
                ON playlist_proposals (library_id, status);
            """
        )
        conn.commit()
    with sqlite3.connect(db_path) as conn:
        cols = {row[1] for row in conn.execute("PRAGMA table_info(playlist_proposals)").fetchall()}
        migrations = [
            ("existing_file_fingerprint", "TEXT"),
            ("storage_mode", "TEXT NOT NULL DEFAULT 'reference'"),
            ("include_m3u8", "INTEGER NOT NULL DEFAULT 1"),
            ("estimated_bytes", "INTEGER NOT NULL DEFAULT 0"),
            ("copy_plan_json", "TEXT NOT NULL DEFAULT '[]'"),
        ]
        for col_name, col_def in migrations:
            if col_name not in cols:
                conn.execute(f"ALTER TABLE playlist_proposals ADD COLUMN {col_name} {col_def}")
        conn.commit()


@contextmanager
def get_connection(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Yield a configured SQLite connection with row access by column name."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        yield conn
    finally:
        conn.close()


def upsert_library(conn: sqlite3.Connection, root_path: str) -> int:
    """Insert or update a library root and return its library_id."""
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO libraries (root_path, last_scanned_at)
        VALUES (?, ?)
        ON CONFLICT(root_path) DO UPDATE SET last_scanned_at = excluded.last_scanned_at
        """,
        (root_path, now),
    )
    row = conn.execute(
        "SELECT id FROM libraries WHERE root_path = ?",
        (root_path,),
    ).fetchone()
    conn.commit()
    assert row is not None
    return int(row["id"])


def get_library_by_root(conn: sqlite3.Connection, root_path: str) -> dict[str, Any] | None:
    """Fetch a library record by its normalized root path."""
    row = conn.execute(
        "SELECT id, root_path, last_scanned_at FROM libraries WHERE root_path = ?",
        (root_path,),
    ).fetchone()
    return dict(row) if row else None


def replace_library_tracks(
    conn: sqlite3.Connection,
    library_id: int,
    tracks: list[dict[str, Any]],
) -> None:
    """Replace indexed tracks for a library in a single transaction."""
    conn.execute("DELETE FROM tracks WHERE library_id = ?", (library_id,))
    conn.executemany(
        """
        INSERT INTO tracks (
            track_id, library_id, rel_path, title, artist, album,
            duration_sec, fmt, file_size, mtime_ns
        ) VALUES (
            :track_id, :library_id, :rel_path, :title, :artist, :album,
            :duration_sec, :fmt, :file_size, :mtime_ns
        )
        """,
        [{**t, "library_id": library_id} for t in tracks],
    )
    conn.commit()


def query_tracks(
    conn: sqlite3.Connection,
    library_id: int,
    artist: str | None = None,
    search: str | None = None,
) -> list[dict[str, Any]]:
    """Query tracks for a library with optional artist and substring filters."""
    sql = """
        SELECT track_id, library_id, rel_path, title, artist, album,
               duration_sec, fmt, file_size, mtime_ns
        FROM tracks
        WHERE library_id = ?
    """
    params: list[Any] = [library_id]
    if artist and artist.strip():
        sql += " AND LOWER(artist) = LOWER(?)"
        params.append(artist.strip())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        sql += " AND (title LIKE ? OR artist LIKE ? OR album LIKE ? OR rel_path LIKE ?)"
        params.extend([pattern, pattern, pattern, pattern])
    sql += " ORDER BY artist COLLATE NOCASE, title COLLATE NOCASE"
    rows = conn.execute(sql, params).fetchall()
    return [dict(r) for r in rows]


def list_artists(conn: sqlite3.Connection, library_id: int) -> list[str]:
    """Return sorted distinct artist names for a library."""
    rows = conn.execute(
        """
        SELECT DISTINCT artist
        FROM tracks
        WHERE library_id = ?
        ORDER BY artist COLLATE NOCASE
        """,
        (library_id,),
    ).fetchall()
    return [str(r["artist"]) for r in rows]


def get_tracks_by_ids(
    conn: sqlite3.Connection,
    library_id: int,
    track_ids: list[str],
) -> list[dict[str, Any]]:
    """Fetch tracks matching the given IDs, preserving the requested order."""
    if not track_ids:
        return []
    placeholders = ",".join("?" for _ in track_ids)
    rows = conn.execute(
        f"""
        SELECT track_id, library_id, rel_path, title, artist, album,
               duration_sec, fmt, file_size, mtime_ns
        FROM tracks
        WHERE library_id = ? AND track_id IN ({placeholders})
        """,
        [library_id, *track_ids],
    ).fetchall()
    by_id = {str(r["track_id"]): dict(r) for r in rows}
    return [by_id[tid] for tid in track_ids if tid in by_id]


def get_track_with_library(
    conn: sqlite3.Connection,
    track_id: str,
) -> dict[str, Any] | None:
    """Fetch a single track along with its library root path."""
    row = conn.execute(
        """
        SELECT t.track_id, t.library_id, t.rel_path, t.title, t.artist, t.album,
               t.duration_sec, t.fmt, t.file_size, t.mtime_ns, l.root_path
        FROM tracks t
        JOIN libraries l ON l.id = t.library_id
        WHERE t.track_id = ?
        """,
        (track_id,),
    ).fetchone()
    return dict(row) if row else None


def upsert_playlist(
    conn: sqlite3.Connection,
    library_id: int,
    name: str,
    rel_path: str,
) -> dict[str, Any]:
    """Insert or update a playlist metadata record."""
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO playlists (library_id, name, rel_path, created_at, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(library_id, name) DO UPDATE SET
            rel_path = excluded.rel_path,
            updated_at = excluded.updated_at
        """,
        (library_id, name, rel_path, now, now),
    )
    row = conn.execute(
        """
        SELECT id, library_id, name, rel_path, created_at, updated_at
        FROM playlists
        WHERE library_id = ? AND name = ?
        """,
        (library_id, name),
    ).fetchone()
    conn.commit()
    assert row is not None
    return dict(row)


def list_playlists(conn: sqlite3.Connection, library_id: int) -> list[dict[str, Any]]:
    """List saved playlists for a library."""
    rows = conn.execute(
        """
        SELECT id, library_id, name, rel_path, created_at, updated_at
        FROM playlists
        WHERE library_id = ?
        ORDER BY updated_at DESC
        """,
        (library_id,),
    ).fetchall()
    return [dict(r) for r in rows]


def create_playlist_proposal(
    conn: sqlite3.Connection,
    *,
    proposal_id: str,
    library_id: int,
    root_path: str,
    playlist_name: str,
    track_ids: list[str],
    destination_rel_path: str,
    operation_type: str,
    storage_mode: str = "reference",
    include_m3u8: bool = True,
    estimated_bytes: int = 0,
    copy_plan: list[dict[str, Any]] | None = None,
    allow_replace: bool,
    existing_file_fingerprint: str | None,
    target_count: int,
    ttl_minutes: int = 30,
) -> dict[str, Any]:
    """Persist a pending server-side playlist proposal."""
    created_at = utc_now_iso()
    expires_at = utc_expires_iso(ttl_minutes)
    conn.execute(
        """
        INSERT INTO playlist_proposals (
            proposal_id, library_id, root_path, playlist_name,
            track_ids_json, destination_rel_path, operation_type,
            storage_mode, include_m3u8, estimated_bytes, copy_plan_json,
            allow_replace, existing_file_fingerprint, target_count,
            status, created_at, expires_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?, ?)
        """,
        (
            proposal_id,
            library_id,
            root_path,
            playlist_name,
            json.dumps(track_ids),
            destination_rel_path,
            operation_type,
            storage_mode,
            1 if include_m3u8 else 0,
            estimated_bytes,
            json.dumps(copy_plan or []),
            1 if allow_replace else 0,
            existing_file_fingerprint,
            target_count,
            created_at,
            expires_at,
        ),
    )
    conn.commit()
    row = get_playlist_proposal(conn, proposal_id)
    assert row is not None
    return row


def get_playlist_proposal(
    conn: sqlite3.Connection,
    proposal_id: str,
) -> dict[str, Any] | None:
    """Fetch a playlist proposal by ID."""
    row = conn.execute(
        """
        SELECT proposal_id, library_id, root_path, playlist_name,
               track_ids_json, destination_rel_path, operation_type,
               storage_mode, include_m3u8, estimated_bytes, copy_plan_json,
               allow_replace, existing_file_fingerprint, target_count,
               status, created_at, expires_at, consumed_at
        FROM playlist_proposals
        WHERE proposal_id = ?
        """,
        (proposal_id,),
    ).fetchone()
    if not row:
        return None
    data = dict(row)
    data["track_ids"] = json.loads(data["track_ids_json"])
    data["copy_plan"] = json.loads(data.get("copy_plan_json") or "[]")
    data["include_m3u8"] = bool(data.get("include_m3u8", 1))
    data["allow_replace"] = bool(data["allow_replace"])
    return data


def update_playlist_proposal_status(
    conn: sqlite3.Connection,
    proposal_id: str,
    status_value: str,
    *,
    mark_consumed: bool = False,
) -> None:
    """Update a proposal's status (e.g. approved_consumed, rejected, expired)."""
    consumed_at = utc_now_iso() if mark_consumed else None
    conn.execute(
        """
        UPDATE playlist_proposals
        SET status = ?,
            consumed_at = COALESCE(?, consumed_at)
        WHERE proposal_id = ?
        """,
        (status_value, consumed_at, proposal_id),
    )
    conn.commit()


def set_preference(conn: sqlite3.Connection, key: str, value: str) -> None:
    """Store a non-secret application preference in SQLite."""
    conn.execute(
        """
        INSERT INTO app_preferences (key, value, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(key) DO UPDATE SET
            value = excluded.value,
            updated_at = excluded.updated_at
        """,
        (key, value, utc_now_iso()),
    )
    conn.commit()


def get_preferences(conn: sqlite3.Connection) -> dict[str, str]:
    """Return all saved non-secret application preferences."""
    rows = conn.execute("SELECT key, value FROM app_preferences").fetchall()
    return {str(r["key"]): str(r["value"]) for r in rows}


def save_agent_thread_state(
    conn: sqlite3.Connection,
    thread_id: str,
    state_dict: dict[str, Any],
) -> None:
    """Persist JSON-serializable agent working memory for a thread."""
    conn.execute(
        """
        INSERT INTO agent_threads (thread_id, state_json, updated_at)
        VALUES (?, ?, ?)
        ON CONFLICT(thread_id) DO UPDATE SET
            state_json = excluded.state_json,
            updated_at = excluded.updated_at
        """,
        (thread_id, json.dumps(state_dict), utc_now_iso()),
    )
    conn.commit()


def load_agent_thread_state(
    conn: sqlite3.Connection,
    thread_id: str,
) -> dict[str, Any] | None:
    """Load persisted agent working memory for a thread, if it exists."""
    row = conn.execute(
        "SELECT state_json FROM agent_threads WHERE thread_id = ?",
        (thread_id,),
    ).fetchone()
    if not row:
        return None
    return json.loads(str(row["state_json"]))
