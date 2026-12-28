"""SQLite database management and versioned migrations for MusicTrail AI."""

from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Iterator

LATEST_SCHEMA_VERSION = 3


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def utc_expires_iso(minutes: int = 30) -> str:
    """Return a future UTC timestamp in ISO-8601 format."""
    return (datetime.now(timezone.utc) + timedelta(minutes=minutes)).isoformat()


def _apply_migration_v1(conn: sqlite3.Connection) -> None:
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
    cols = {row[1] for row in conn.execute("PRAGMA table_info(playlist_proposals)").fetchall()}
    for col_name, col_def in [
        ("existing_file_fingerprint", "TEXT"),
        ("storage_mode", "TEXT NOT NULL DEFAULT 'reference'"),
        ("include_m3u8", "INTEGER NOT NULL DEFAULT 1"),
        ("estimated_bytes", "INTEGER NOT NULL DEFAULT 0"),
        ("copy_plan_json", "TEXT NOT NULL DEFAULT '[]'"),
    ]:
        if col_name not in cols:
            conn.execute(f"ALTER TABLE playlist_proposals ADD COLUMN {col_name} {col_def}")


def _apply_migration_v2(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS track_audio_features (
            track_id TEXT PRIMARY KEY,
            analysis_version INTEGER NOT NULL,
            file_size INTEGER NOT NULL,
            mtime_ns INTEGER NOT NULL,
            analysis_status TEXT NOT NULL,
            error_message TEXT,
            bpm REAL,
            rms_energy REAL,
            spectral_centroid REAL,
            spectral_rolloff REAL,
            onset_strength REAL,
            rhythmic_activity REAL,
            dynamic_range REAL,
            chroma_summary_json TEXT,
            mfcc_summary_json TEXT,
            valence_estimate REAL,
            arousal_estimate REAL,
            analyzed_at TEXT NOT NULL,
            FOREIGN KEY (track_id) REFERENCES tracks(track_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_features_status
            ON track_audio_features (analysis_status);

        CREATE TABLE IF NOT EXISTS track_moods (
            track_id TEXT NOT NULL,
            mood TEXT NOT NULL,
            confidence REAL NOT NULL,
            source TEXT NOT NULL,
            is_excluded INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (track_id, mood),
            FOREIGN KEY (track_id) REFERENCES tracks(track_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_track_moods_mood
            ON track_moods (mood, is_excluded);

        CREATE TABLE IF NOT EXISTS track_activities (
            track_id TEXT NOT NULL,
            activity TEXT NOT NULL,
            confidence REAL NOT NULL,
            source TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (track_id, activity),
            FOREIGN KEY (track_id) REFERENCES tracks(track_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_track_activities_activity
            ON track_activities (activity);
        """
    )


def _apply_migration_v3(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS recommendation_feedback (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            track_id TEXT NOT NULL,
            feedback_type TEXT NOT NULL,
            context_mood TEXT,
            context_activity TEXT,
            reason TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (track_id) REFERENCES tracks(track_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_feedback_track
            ON recommendation_feedback (track_id, feedback_type);

        CREATE TABLE IF NOT EXISTS user_preferences (
            pref_type TEXT NOT NULL,
            value TEXT NOT NULL,
            created_at TEXT NOT NULL,
            PRIMARY KEY (pref_type, value)
        );

        CREATE TABLE IF NOT EXISTS conversations (
            thread_id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            is_active INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS agent_runs (
            run_id TEXT PRIMARY KEY,
            thread_id TEXT NOT NULL,
            original_goal TEXT NOT NULL,
            current_goal TEXT NOT NULL,
            execution_status TEXT NOT NULL,
            iteration_count INTEGER NOT NULL,
            pending_approval_json TEXT,
            result_summary TEXT,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_agent_runs_thread
            ON agent_runs (thread_id, updated_at DESC);

        CREATE TABLE IF NOT EXISTS execution_receipts (
            receipt_id TEXT PRIMARY KEY,
            proposal_id TEXT NOT NULL UNIQUE,
            thread_id TEXT NOT NULL,
            run_id TEXT NOT NULL,
            operation_type TEXT NOT NULL,
            destination TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )


def _apply_migration_v4(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS bulk_batches (
            batch_id TEXT PRIMARY KEY,
            thread_id TEXT NOT NULL,
            input_type TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS bulk_batch_items (
            item_id TEXT PRIMARY KEY,
            batch_id TEXT NOT NULL,
            title TEXT NOT NULL,
            artist TEXT,
            status TEXT NOT NULL,
            matched_track_ids_json TEXT NOT NULL DEFAULT '[]',
            notes TEXT,
            position INTEGER NOT NULL,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (batch_id) REFERENCES bulk_batches(batch_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_bulk_items_batch
            ON bulk_batch_items (batch_id, position);

        CREATE TABLE IF NOT EXISTS inbox_items (
            inbox_id TEXT PRIMARY KEY,
            library_id INTEGER,
            file_path TEXT NOT NULL UNIQUE,
            file_hash TEXT,
            title TEXT NOT NULL,
            artist TEXT NOT NULL,
            album TEXT NOT NULL,
            fmt TEXT NOT NULL,
            duration_sec REAL NOT NULL DEFAULT 0.0,
            status TEXT NOT NULL DEFAULT 'unorganized',
            source_type TEXT NOT NULL DEFAULT 'local_drop',
            imported_at TEXT NOT NULL,
            assigned_playlists_json TEXT NOT NULL DEFAULT '[]'
        );

        CREATE INDEX IF NOT EXISTS idx_inbox_imported
            ON inbox_items (imported_at DESC);

        CREATE TABLE IF NOT EXISTS organization_history (
            op_id TEXT PRIMARY KEY,
            inbox_id TEXT,
            library_id INTEGER NOT NULL,
            strategy TEXT NOT NULL,
            original_path TEXT NOT NULL,
            proposed_path TEXT NOT NULL,
            playlist_assignments_json TEXT NOT NULL DEFAULT '[]',
            storage_mode TEXT NOT NULL DEFAULT 'reference',
            status TEXT NOT NULL DEFAULT 'pending',
            created_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS metadata_cache (
            cache_key TEXT PRIMARY KEY,
            provider TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        """
    )


def _apply_migration_v5(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS track_languages (
            track_id TEXT PRIMARY KEY,
            language TEXT NOT NULL,
            language_code TEXT NOT NULL,
            confidence REAL NOT NULL DEFAULT 0.0,
            classification_source TEXT NOT NULL,
            user_override INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (track_id) REFERENCES tracks(track_id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_track_languages_lang
            ON track_languages (language, language_code);

        CREATE TABLE IF NOT EXISTS track_intelligence_meta (
            track_id TEXT PRIMARY KEY,
            classification_version INTEGER NOT NULL DEFAULT 1,
            fingerprint TEXT NOT NULL,
            primary_mood TEXT,
            genre TEXT,
            energy REAL,
            evidence_summary TEXT,
            human_confirmed INTEGER NOT NULL DEFAULT 0,
            previous_human_snapshot_json TEXT,
            updated_at TEXT NOT NULL,
            FOREIGN KEY (track_id) REFERENCES tracks(track_id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS agent_search_contexts (
            run_id TEXT PRIMARY KEY,
            thread_id TEXT NOT NULL,
            context_json TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active',
            updated_at TEXT NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_search_ctx_thread
            ON agent_search_contexts (thread_id, updated_at DESC);
        """
    )


def _apply_migration_v6(conn: sqlite3.Connection) -> None:
    cols = {row[1] for row in conn.execute("PRAGMA table_info(track_intelligence_meta)").fetchall()}
    if "cloud_enriched" not in cols:
        conn.execute("ALTER TABLE track_intelligence_meta ADD COLUMN cloud_enriched INTEGER NOT NULL DEFAULT 0")
    if "cloud_enriched_at" not in cols:
        conn.execute("ALTER TABLE track_intelligence_meta ADD COLUMN cloud_enriched_at TEXT")


MIGRATIONS: list[tuple[int, str, Any]] = [
    (1, "Baseline libraries, tracks, playlists, proposals, preferences, threads", _apply_migration_v1),
    (2, "Music intelligence audio features, mood classifications, and activity tags", _apply_migration_v2),
    (3, "Personalization feedback, preferences, conversations, agent runs, and receipts", _apply_migration_v3),
    (4, "Bulk song batches, Music Inbox, organization history, and metadata cache", _apply_migration_v4),
    (5, "Track languages, intelligence meta/undo snapshots, and agent search contexts", _apply_migration_v5),
    (6, "Separate cloud enrichment caching flag on track_intelligence_meta", _apply_migration_v6),
]


def init_db(db_path: Path) -> None:
    """Initialize SQLite schema and apply versioned migrations idempotently."""
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS schema_migrations (
                version INTEGER PRIMARY KEY,
                description TEXT NOT NULL,
                applied_at TEXT NOT NULL
            )
            """
        )
        applied = {
            int(r[0])
            for r in conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for version, desc, fn in MIGRATIONS:
            if version not in applied:
                fn(conn)
                conn.execute(
                    "INSERT INTO schema_migrations (version, description, applied_at) VALUES (?, ?, ?)",
                    (version, desc, utc_now_iso()),
                )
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


def get_library_by_id(conn: sqlite3.Connection, library_id: int) -> dict[str, Any] | None:
    """Fetch a library record by its numeric ID."""
    row = conn.execute(
        "SELECT id, root_path, last_scanned_at FROM libraries WHERE id = ?",
        (library_id,),
    ).fetchone()
    return dict(row) if row else None


def replace_library_tracks(
    conn: sqlite3.Connection,
    library_id: int,
    tracks: list[dict[str, Any]],
) -> None:
    """Upsert indexed tracks for a library while preserving features and human labels."""
    new_ids = [str(t["track_id"]) for t in tracks]
    if new_ids:
        placeholders = ",".join("?" for _ in new_ids)
        conn.execute(
            f"DELETE FROM tracks WHERE library_id = ? AND track_id NOT IN ({placeholders})",
            [library_id, *new_ids],
        )
    else:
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
        ON CONFLICT(track_id) DO UPDATE SET
            library_id = excluded.library_id,
            rel_path = excluded.rel_path,
            title = excluded.title,
            artist = excluded.artist,
            album = excluded.album,
            duration_sec = excluded.duration_sec,
            fmt = excluded.fmt,
            file_size = excluded.file_size,
            mtime_ns = excluded.mtime_ns
        """,
        [{**t, "library_id": library_id} for t in tracks],
    )
    conn.commit()


def query_tracks(
    conn: sqlite3.Connection,
    library_id: int,
    artist: str | None = None,
    search: str | None = None,
    mood: str | None = None,
    activity: str | None = None,
) -> list[dict[str, Any]]:
    """Query tracks for a library with optional artist, mood, activity, and substring filters."""
    sql = """
        SELECT DISTINCT t.track_id, t.library_id, t.rel_path, t.title, t.artist, t.album,
               t.duration_sec, t.fmt, t.file_size, t.mtime_ns
        FROM tracks t
    """
    params: list[Any] = []
    joins: list[str] = []
    wheres: list[str] = ["t.library_id = ?"]
    params.append(library_id)

    if mood and mood.strip():
        joins.append("JOIN track_moods tm ON tm.track_id = t.track_id")
        wheres.append("LOWER(tm.mood) = LOWER(?) AND tm.is_excluded = 0")
        params.append(mood.strip())
    if activity and activity.strip():
        joins.append("JOIN track_activities ta ON ta.track_id = t.track_id")
        wheres.append("LOWER(ta.activity) = LOWER(?)")
        params.append(activity.strip())
    if artist and artist.strip():
        wheres.append("LOWER(t.artist) = LOWER(?)")
        params.append(artist.strip())
    if search and search.strip():
        pattern = f"%{search.strip()}%"
        wheres.append("(t.title LIKE ? OR t.artist LIKE ? OR t.album LIKE ? OR t.rel_path LIKE ?)")
        params.extend([pattern, pattern, pattern, pattern])

    if joins:
        sql += " " + " ".join(joins)
    sql += " WHERE " + " AND ".join(wheres)
    sql += " ORDER BY t.artist COLLATE NOCASE, t.title COLLATE NOCASE"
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


# --- Music Intelligence & Personalization Helpers ---


def upsert_track_audio_features(conn: sqlite3.Connection, features: dict[str, Any]) -> None:
    """Insert or update extracted audio features and analysis status for a track."""
    conn.execute(
        """
        INSERT INTO track_audio_features (
            track_id, analysis_version, file_size, mtime_ns, analysis_status,
            error_message, bpm, rms_energy, spectral_centroid, spectral_rolloff,
            onset_strength, rhythmic_activity, dynamic_range, chroma_summary_json,
            mfcc_summary_json, valence_estimate, arousal_estimate, analyzed_at
        ) VALUES (
            :track_id, :analysis_version, :file_size, :mtime_ns, :analysis_status,
            :error_message, :bpm, :rms_energy, :spectral_centroid, :spectral_rolloff,
            :onset_strength, :rhythmic_activity, :dynamic_range, :chroma_summary_json,
            :mfcc_summary_json, :valence_estimate, :arousal_estimate, :analyzed_at
        )
        ON CONFLICT(track_id) DO UPDATE SET
            analysis_version = excluded.analysis_version,
            file_size = excluded.file_size,
            mtime_ns = excluded.mtime_ns,
            analysis_status = excluded.analysis_status,
            error_message = excluded.error_message,
            bpm = excluded.bpm,
            rms_energy = excluded.rms_energy,
            spectral_centroid = excluded.spectral_centroid,
            spectral_rolloff = excluded.spectral_rolloff,
            onset_strength = excluded.onset_strength,
            rhythmic_activity = excluded.rhythmic_activity,
            dynamic_range = excluded.dynamic_range,
            chroma_summary_json = excluded.chroma_summary_json,
            mfcc_summary_json = excluded.mfcc_summary_json,
            valence_estimate = excluded.valence_estimate,
            arousal_estimate = excluded.arousal_estimate,
            analyzed_at = excluded.analyzed_at
        """,
        features,
    )
    conn.commit()


def get_track_audio_features(conn: sqlite3.Connection, track_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM track_audio_features WHERE track_id = ?",
        (track_id,),
    ).fetchone()
    return dict(row) if row else None


def replace_auto_moods_and_activities(
    conn: sqlite3.Connection,
    track_id: str,
    moods: list[dict[str, Any]],
    activities: list[dict[str, Any]],
) -> None:
    """Update automatic mood/activity labels while preserving human corrections & exclusions."""
    now = utc_now_iso()
    conn.execute(
        "DELETE FROM track_moods WHERE track_id = ? AND source != 'human' AND is_excluded = 0",
        (track_id,),
    )
    for m in moods:
        conn.execute(
            """
            INSERT INTO track_moods (track_id, mood, confidence, source, is_excluded, updated_at)
            VALUES (?, ?, ?, ?, 0, ?)
            ON CONFLICT(track_id, mood) DO UPDATE SET
                confidence = CASE WHEN track_moods.source = 'human' OR track_moods.is_excluded = 1
                                  THEN track_moods.confidence ELSE excluded.confidence END,
                source = CASE WHEN track_moods.source = 'human' OR track_moods.is_excluded = 1
                              THEN track_moods.source ELSE excluded.source END,
                updated_at = excluded.updated_at
            """,
            (track_id, m["mood"], float(m["confidence"]), m["source"], now),
        )

    conn.execute(
        "DELETE FROM track_activities WHERE track_id = ? AND source != 'human'",
        (track_id,),
    )
    for a in activities:
        conn.execute(
            """
            INSERT INTO track_activities (track_id, activity, confidence, source, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(track_id, activity) DO UPDATE SET
                confidence = CASE WHEN track_activities.source = 'human'
                                  THEN track_activities.confidence ELSE excluded.confidence END,
                source = CASE WHEN track_activities.source = 'human'
                              THEN track_activities.source ELSE excluded.source END,
                updated_at = excluded.updated_at
            """,
            (track_id, a["activity"], float(a["confidence"]), a["source"], now),
        )
    conn.commit()


def _snapshot_human_state(conn: sqlite3.Connection, track_id: str) -> str:
    moods = [
        {"mood": r["mood"], "is_excluded": int(r["is_excluded"])}
        for r in conn.execute(
            "SELECT mood, is_excluded FROM track_moods WHERE track_id = ? AND source = 'human'",
            (track_id,),
        ).fetchall()
    ]
    lang = conn.execute(
        "SELECT language, language_code, confidence, classification_source, user_override FROM track_languages WHERE track_id = ?",
        (track_id,),
    ).fetchone()
    return json.dumps({"moods": moods, "language": dict(lang) if lang else None})


def set_human_track_moods(
    conn: sqlite3.Connection,
    track_id: str,
    moods: list[str],
    excluded_moods: list[str] | None = None,
) -> None:
    """Apply explicit human mood assignments and exclusions (highest precedence)."""
    now = utc_now_iso()
    snapshot = _snapshot_human_state(conn, track_id)
    conn.execute(
        """
        INSERT INTO track_intelligence_meta (track_id, classification_version, fingerprint, previous_human_snapshot_json, updated_at)
        VALUES (?, 1, '', ?, ?)
        ON CONFLICT(track_id) DO UPDATE SET
            previous_human_snapshot_json = excluded.previous_human_snapshot_json,
            updated_at = excluded.updated_at
        """,
        (track_id, snapshot, now),
    )
    conn.execute("DELETE FROM track_moods WHERE track_id = ? AND source = 'human'", (track_id,))
    for m in moods:
        cleaned = m.strip()
        if not cleaned:
            continue
        conn.execute(
            """
            INSERT INTO track_moods (track_id, mood, confidence, source, is_excluded, updated_at)
            VALUES (?, ?, 1.0, 'human', 0, ?)
            ON CONFLICT(track_id, mood) DO UPDATE SET
                confidence = 1.0, source = 'human', is_excluded = 0, updated_at = excluded.updated_at
            """,
            (track_id, cleaned, now),
        )
    for ex in excluded_moods or []:
        cleaned = ex.strip()
        if not cleaned:
            continue
        conn.execute(
            """
            INSERT INTO track_moods (track_id, mood, confidence, source, is_excluded, updated_at)
            VALUES (?, ?, 1.0, 'human', 1, ?)
            ON CONFLICT(track_id, mood) DO UPDATE SET
                confidence = 1.0, source = 'human', is_excluded = 1, updated_at = excluded.updated_at
            """,
            (track_id, cleaned, now),
        )
    conn.commit()


def get_track_classifications(
    conn: sqlite3.Connection,
    library_id: int,
) -> dict[str, dict[str, Any]]:
    """Return moods, activities, language, and analysis status keyed by track_id for a library."""
    rows = conn.execute(
        """
        SELECT t.track_id, f.analysis_status, f.bpm, f.rms_energy, f.valence_estimate, f.arousal_estimate,
               l.language, l.language_code, l.confidence AS language_confidence,
               l.classification_source AS language_source, l.user_override AS language_user_override,
               m.primary_mood, m.genre, m.energy, m.evidence_summary, m.human_confirmed,
               m.classification_version, m.fingerprint, m.cloud_enriched, m.cloud_enriched_at
        FROM tracks t
        LEFT JOIN track_audio_features f ON f.track_id = t.track_id
        LEFT JOIN track_languages l ON l.track_id = t.track_id
        LEFT JOIN track_intelligence_meta m ON m.track_id = t.track_id
        WHERE t.library_id = ?
        """,
        (library_id,),
    ).fetchall()
    result: dict[str, dict[str, Any]] = {
        str(r["track_id"]): {
            "analysis_status": r["analysis_status"] or "pending",
            "bpm": r["bpm"],
            "rms_energy": r["rms_energy"],
            "valence_estimate": r["valence_estimate"],
            "arousal_estimate": r["arousal_estimate"],
            "language": r["language"] or "Unknown",
            "language_code": r["language_code"] or "und",
            "language_confidence": float(r["language_confidence"]) if r["language_confidence"] is not None else 0.0,
            "language_source": r["language_source"] or "unknown",
            "language_user_override": bool(r["language_user_override"]),
            "primary_mood": r["primary_mood"],
            "genre": r["genre"],
            "energy": r["energy"],
            "evidence_summary": r["evidence_summary"],
            "human_confirmed": bool(r["human_confirmed"]),
            "classification_version": r["classification_version"],
            "fingerprint": r["fingerprint"],
            "cloud_enriched": bool(r["cloud_enriched"]) if r["cloud_enriched"] is not None else False,
            "cloud_enriched_at": r["cloud_enriched_at"],
            "moods": [],
            "excluded_moods": [],
            "activities": [],
        }
        for r in rows
    }
    if not result:
        return result

    mood_rows = conn.execute(
        """
        SELECT tm.track_id, tm.mood, tm.confidence, tm.source, tm.is_excluded
        FROM track_moods tm
        JOIN tracks t ON t.track_id = tm.track_id
        WHERE t.library_id = ?
        ORDER BY tm.confidence DESC, tm.mood
        """,
        (library_id,),
    ).fetchall()
    for mr in mood_rows:
        tid = str(mr["track_id"])
        if tid not in result:
            continue
        if mr["is_excluded"]:
            result[tid]["excluded_moods"].append(str(mr["mood"]))
        else:
            result[tid]["moods"].append(
                {"mood": str(mr["mood"]), "confidence": float(mr["confidence"]), "source": str(mr["source"])}
            )

    act_rows = conn.execute(
        """
        SELECT ta.track_id, ta.activity, ta.confidence, ta.source
        FROM track_activities ta
        JOIN tracks t ON t.track_id = ta.track_id
        WHERE t.library_id = ?
        ORDER BY ta.confidence DESC, ta.activity
        """,
        (library_id,),
    ).fetchall()
    for ar in act_rows:
        tid = str(ar["track_id"])
        if tid in result:
            result[tid]["activities"].append(
                {"activity": str(ar["activity"]), "confidence": float(ar["confidence"]), "source": str(ar["source"])}
            )
    return result


def record_recommendation_feedback(
    conn: sqlite3.Connection,
    *,
    track_id: str,
    feedback_type: str,
    context_mood: str | None = None,
    context_activity: str | None = None,
    reason: str | None = None,
) -> None:
    conn.execute(
        """
        INSERT INTO recommendation_feedback (
            track_id, feedback_type, context_mood, context_activity, reason, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (track_id, feedback_type, context_mood, context_activity, reason, utc_now_iso()),
    )
    conn.commit()


def get_feedback_summary(conn: sqlite3.Connection) -> dict[str, dict[str, int]]:
    rows = conn.execute(
        """
        SELECT track_id, feedback_type, COUNT(*) as cnt
        FROM recommendation_feedback
        GROUP BY track_id, feedback_type
        """
    ).fetchall()
    summary: dict[str, dict[str, int]] = {}
    for r in rows:
        tid = str(r["track_id"])
        summary.setdefault(tid, {})[str(r["feedback_type"])] = int(r["cnt"])
    return summary


def add_user_preference(conn: sqlite3.Connection, pref_type: str, value: str) -> None:
    cleaned = value.strip()
    if not cleaned:
        return
    conn.execute(
        """
        INSERT OR IGNORE INTO user_preferences (pref_type, value, created_at)
        VALUES (?, ?, ?)
        """,
        (pref_type, cleaned, utc_now_iso()),
    )
    conn.commit()


def list_user_preferences(conn: sqlite3.Connection) -> list[dict[str, str]]:
    rows = conn.execute(
        "SELECT pref_type, value, created_at FROM user_preferences ORDER BY pref_type, value"
    ).fetchall()
    return [dict(r) for r in rows]


def reset_learned_preferences(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM user_preferences")
    conn.execute("DELETE FROM recommendation_feedback")
    conn.commit()


# --- Conversations, Runs & Execution Receipts ---


def upsert_conversation(
    conn: sqlite3.Connection,
    *,
    thread_id: str,
    title: str,
    set_active: bool = True,
) -> dict[str, Any]:
    now = utc_now_iso()
    if set_active:
        conn.execute("UPDATE conversations SET is_active = 0")
    conn.execute(
        """
        INSERT INTO conversations (thread_id, title, created_at, updated_at, is_active)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(thread_id) DO UPDATE SET
            title = COALESCE(NULLIF(excluded.title, ''), conversations.title),
            updated_at = excluded.updated_at,
            is_active = CASE WHEN ? THEN 1 ELSE conversations.is_active END
        """,
        (thread_id, title, now, now, 1 if set_active else 0, 1 if set_active else 0),
    )
    row = conn.execute("SELECT * FROM conversations WHERE thread_id = ?", (thread_id,)).fetchone()
    conn.commit()
    assert row is not None
    return dict(row)


def list_conversations(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        "SELECT thread_id, title, created_at, updated_at, is_active FROM conversations ORDER BY updated_at DESC"
    ).fetchall()
    return [dict(r) for r in rows]


def get_active_conversation(conn: sqlite3.Connection) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM conversations WHERE is_active = 1 ORDER BY updated_at DESC LIMIT 1"
    ).fetchone()
    if not row:
        row = conn.execute(
            "SELECT * FROM conversations ORDER BY updated_at DESC LIMIT 1"
        ).fetchone()
    return dict(row) if row else None


def rename_conversation(conn: sqlite3.Connection, thread_id: str, title: str) -> None:
    conn.execute(
        "UPDATE conversations SET title = ?, updated_at = ? WHERE thread_id = ?",
        (title.strip(), utc_now_iso(), thread_id),
    )
    conn.commit()


def delete_conversation(conn: sqlite3.Connection, thread_id: str) -> None:
    conn.execute("DELETE FROM conversations WHERE thread_id = ?", (thread_id,))
    conn.execute("DELETE FROM agent_threads WHERE thread_id = ?", (thread_id,))
    conn.execute("DELETE FROM agent_runs WHERE thread_id = ?", (thread_id,))
    conn.commit()


def upsert_agent_run(conn: sqlite3.Connection, run_data: dict[str, Any]) -> None:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO agent_runs (
            run_id, thread_id, original_goal, current_goal, execution_status,
            iteration_count, pending_approval_json, result_summary, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(run_id) DO UPDATE SET
            current_goal = excluded.current_goal,
            execution_status = excluded.execution_status,
            iteration_count = excluded.iteration_count,
            pending_approval_json = excluded.pending_approval_json,
            result_summary = excluded.result_summary,
            updated_at = excluded.updated_at
        """,
        (
            run_data["run_id"],
            run_data["thread_id"],
            run_data["original_goal"],
            run_data["current_goal"],
            run_data["execution_status"],
            int(run_data.get("iteration_count", 0)),
            json.dumps(run_data.get("pending_approval")) if run_data.get("pending_approval") is not None else None,
            run_data.get("result_summary"),
            now,
            now,
        ),
    )
    conn.commit()


def get_agent_run(conn: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM agent_runs WHERE run_id = ?", (run_id,)).fetchone()
    return dict(row) if row else None


def list_pending_approval_runs(conn: sqlite3.Connection) -> list[dict[str, Any]]:
    rows = conn.execute(
        """
        SELECT run_id, thread_id, original_goal, current_goal, execution_status,
               iteration_count, pending_approval_json, updated_at
        FROM agent_runs
        WHERE execution_status = 'awaiting_human_approval' AND pending_approval_json IS NOT NULL
        ORDER BY updated_at DESC
        """
    ).fetchall()
    out: list[dict[str, Any]] = []
    for r in rows:
        d = dict(r)
        d["pending_approval"] = json.loads(d.pop("pending_approval_json"))
        out.append(d)
    return out


def record_execution_receipt(
    conn: sqlite3.Connection,
    *,
    proposal_id: str,
    thread_id: str,
    run_id: str,
    operation_type: str,
    destination: str,
    status: str,
) -> dict[str, Any]:
    existing = conn.execute(
        "SELECT * FROM execution_receipts WHERE proposal_id = ?",
        (proposal_id,),
    ).fetchone()
    if existing:
        return dict(existing)
    import uuid

    receipt_id = uuid.uuid4().hex
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO execution_receipts (
            receipt_id, proposal_id, thread_id, run_id, operation_type, destination, status, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (receipt_id, proposal_id, thread_id, run_id, operation_type, destination, status, now),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM execution_receipts WHERE receipt_id = ?", (receipt_id,)).fetchone()
    assert row is not None
    return dict(row)


# --- Milestone B: Bulk Batches, Inbox, Organization, Metadata Cache ---


def create_bulk_batch(
    conn: sqlite3.Connection,
    *,
    batch_id: str,
    thread_id: str,
    input_type: str,
    items: list[dict[str, Any]],
) -> dict[str, Any]:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO bulk_batches (batch_id, thread_id, input_type, status, created_at, updated_at)
        VALUES (?, ?, ?, 'pending', ?, ?)
        """,
        (batch_id, thread_id, input_type, now, now),
    )
    for idx, item in enumerate(items):
        conn.execute(
            """
            INSERT INTO bulk_batch_items (
                item_id, batch_id, title, artist, status, matched_track_ids_json, notes, position, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                item["item_id"],
                batch_id,
                item["title"],
                item.get("artist"),
                item.get("status", "pending"),
                json.dumps(item.get("matched_track_ids", [])),
                item.get("notes"),
                idx,
                now,
            ),
        )
    conn.commit()
    return get_bulk_batch(conn, batch_id)  # type: ignore[return-value]


def get_bulk_batch(conn: sqlite3.Connection, batch_id: str) -> dict[str, Any] | None:
    row = conn.execute("SELECT * FROM bulk_batches WHERE batch_id = ?", (batch_id,)).fetchone()
    if not row:
        return None
    item_rows = conn.execute(
        "SELECT * FROM bulk_batch_items WHERE batch_id = ? ORDER BY position ASC",
        (batch_id,),
    ).fetchall()
    items = []
    for ir in item_rows:
        d = dict(ir)
        d["matched_track_ids"] = json.loads(d.pop("matched_track_ids_json"))
        items.append(d)
    return {**dict(row), "items": items}


def list_bulk_batches(conn: sqlite3.Connection, thread_id: str | None = None) -> list[dict[str, Any]]:
    if thread_id:
        rows = conn.execute(
            "SELECT batch_id FROM bulk_batches WHERE thread_id = ? ORDER BY updated_at DESC",
            (thread_id,),
        ).fetchall()
    else:
        rows = conn.execute("SELECT batch_id FROM bulk_batches ORDER BY updated_at DESC").fetchall()
    return [b for r in rows if (b := get_bulk_batch(conn, str(r["batch_id"]))) is not None]


def update_bulk_batch_item(
    conn: sqlite3.Connection,
    *,
    item_id: str,
    title: str | None = None,
    artist: str | None = None,
    status: str | None = None,
    matched_track_ids: list[str] | None = None,
    notes: str | None = None,
) -> None:
    row = conn.execute("SELECT * FROM bulk_batch_items WHERE item_id = ?", (item_id,)).fetchone()
    if not row:
        return
    now = utc_now_iso()
    conn.execute(
        """
        UPDATE bulk_batch_items
        SET title = ?, artist = ?, status = ?, matched_track_ids_json = ?, notes = ?, updated_at = ?
        WHERE item_id = ?
        """,
        (
            title if title is not None else row["title"],
            artist if artist is not None else row["artist"],
            status if status is not None else row["status"],
            json.dumps(matched_track_ids) if matched_track_ids is not None else row["matched_track_ids_json"],
            notes if notes is not None else row["notes"],
            now,
            item_id,
        ),
    )
    conn.execute("UPDATE bulk_batches SET updated_at = ? WHERE batch_id = ?", (now, row["batch_id"]))
    conn.commit()


def delete_bulk_batch_item(conn: sqlite3.Connection, item_id: str) -> None:
    conn.execute("DELETE FROM bulk_batch_items WHERE item_id = ?", (item_id,))
    conn.commit()


def upsert_inbox_item(conn: sqlite3.Connection, item: dict[str, Any]) -> dict[str, Any]:
    now = item.get("imported_at") or utc_now_iso()
    conn.execute(
        """
        INSERT INTO inbox_items (
            inbox_id, library_id, file_path, file_hash, title, artist, album, fmt,
            duration_sec, status, source_type, imported_at, assigned_playlists_json
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(file_path) DO UPDATE SET
            file_hash = excluded.file_hash,
            title = excluded.title,
            artist = excluded.artist,
            album = excluded.album,
            status = excluded.status,
            assigned_playlists_json = excluded.assigned_playlists_json
        """,
        (
            item["inbox_id"],
            item.get("library_id"),
            item["file_path"],
            item.get("file_hash"),
            item["title"],
            item["artist"],
            item["album"],
            item["fmt"],
            float(item.get("duration_sec", 0.0)),
            item.get("status", "unorganized"),
            item.get("source_type", "local_drop"),
            now,
            json.dumps(item.get("assigned_playlists", [])),
        ),
    )
    conn.commit()
    row = conn.execute("SELECT * FROM inbox_items WHERE file_path = ?", (item["file_path"],)).fetchone()
    assert row is not None
    d = dict(row)
    d["assigned_playlists"] = json.loads(d.pop("assigned_playlists_json"))
    return d


def list_inbox_items(
    conn: sqlite3.Connection,
    *,
    status: str | None = None,
    limit: int = 200,
) -> list[dict[str, Any]]:
    if status:
        rows = conn.execute(
            "SELECT * FROM inbox_items WHERE status = ? ORDER BY imported_at DESC LIMIT ?",
            (status, limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT * FROM inbox_items ORDER BY imported_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    out = []
    for r in rows:
        d = dict(r)
        d["assigned_playlists"] = json.loads(d.pop("assigned_playlists_json"))
        out.append(d)
    return out


def get_metadata_cache(
    conn: sqlite3.Connection,
    cache_key: str,
    *,
    allow_stale: bool = False,
) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT payload_json, expires_at FROM metadata_cache WHERE cache_key = ?",
        (cache_key,),
    ).fetchone()
    if not row:
        return None
    is_expired = str(row["expires_at"]) <= utc_now_iso()
    if is_expired and not allow_stale:
        return None
    payload = json.loads(str(row["payload_json"]))
    if is_expired and allow_stale and isinstance(payload, dict):
        return {**payload, "stale": True}
    return payload


def set_metadata_cache(
    conn: sqlite3.Connection,
    *,
    cache_key: str,
    provider: str,
    payload: dict[str, Any],
    ttl_seconds: int = 3600,
) -> None:
    from datetime import datetime, timedelta, timezone

    now = datetime.now(timezone.utc)
    expires = (now + timedelta(seconds=ttl_seconds)).isoformat()
    conn.execute(
        """
        INSERT INTO metadata_cache (cache_key, provider, payload_json, expires_at, created_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(cache_key) DO UPDATE SET
            payload_json = excluded.payload_json,
            expires_at = excluded.expires_at
        """,
        (cache_key, provider, json.dumps(payload), expires, now.isoformat()),
    )
    conn.commit()


def get_receipt_by_proposal(conn: sqlite3.Connection, proposal_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM execution_receipts WHERE proposal_id = ?",
        (proposal_id,),
    ).fetchone()
    return dict(row) if row else None


# --- Milestone B.1: Language, Intelligence Meta & Search Context Helpers ---


def upsert_track_language(
    conn: sqlite3.Connection,
    *,
    track_id: str,
    language: str,
    language_code: str,
    confidence: float,
    classification_source: str,
    user_override: bool = False,
) -> None:
    """Persist track language; human overrides are never overwritten by automatic runs."""
    now = utc_now_iso()
    if user_override:
        snapshot = _snapshot_human_state(conn, track_id)
        conn.execute(
            """
            INSERT INTO track_intelligence_meta (track_id, classification_version, fingerprint, previous_human_snapshot_json, updated_at)
            VALUES (?, 1, '', ?, ?)
            ON CONFLICT(track_id) DO UPDATE SET
                previous_human_snapshot_json = excluded.previous_human_snapshot_json,
                updated_at = excluded.updated_at
            """,
            (track_id, snapshot, now),
        )
    conn.execute(
        """
        INSERT INTO track_languages (
            track_id, language, language_code, confidence, classification_source, user_override, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(track_id) DO UPDATE SET
            language = CASE WHEN track_languages.user_override = 1 AND excluded.user_override = 0
                            THEN track_languages.language ELSE excluded.language END,
            language_code = CASE WHEN track_languages.user_override = 1 AND excluded.user_override = 0
                                 THEN track_languages.language_code ELSE excluded.language_code END,
            confidence = CASE WHEN track_languages.user_override = 1 AND excluded.user_override = 0
                              THEN track_languages.confidence ELSE excluded.confidence END,
            classification_source = CASE WHEN track_languages.user_override = 1 AND excluded.user_override = 0
                                         THEN track_languages.classification_source ELSE excluded.classification_source END,
            user_override = CASE WHEN track_languages.user_override = 1 OR excluded.user_override = 1 THEN 1 ELSE 0 END,
            updated_at = excluded.updated_at
        """,
        (track_id, language, language_code, float(confidence), classification_source, 1 if user_override else 0, now),
    )
    conn.commit()


def upsert_track_intelligence_meta(
    conn: sqlite3.Connection,
    *,
    track_id: str,
    classification_version: int,
    fingerprint: str,
    primary_mood: str | None = None,
    genre: str | None = None,
    energy: float | None = None,
    evidence_summary: str | None = None,
) -> None:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO track_intelligence_meta (
            track_id, classification_version, fingerprint, primary_mood, genre, energy, evidence_summary, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(track_id) DO UPDATE SET
            classification_version = excluded.classification_version,
            fingerprint = excluded.fingerprint,
            primary_mood = excluded.primary_mood,
            genre = excluded.genre,
            energy = excluded.energy,
            evidence_summary = excluded.evidence_summary,
            updated_at = excluded.updated_at
        """,
        (track_id, classification_version, fingerprint, primary_mood, genre, energy, evidence_summary, now),
    )
    conn.commit()


def mark_track_cloud_enriched(
    conn: sqlite3.Connection,
    track_id: str,
    *,
    genre: str | None = None,
    evidence_summary: str | None = None,
) -> None:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO track_intelligence_meta (
            track_id, classification_version, fingerprint, genre, evidence_summary, cloud_enriched, cloud_enriched_at, updated_at
        ) VALUES (?, 2, '', ?, ?, 1, ?, ?)
        ON CONFLICT(track_id) DO UPDATE SET
            genre = COALESCE(excluded.genre, track_intelligence_meta.genre),
            evidence_summary = COALESCE(excluded.evidence_summary, track_intelligence_meta.evidence_summary),
            cloud_enriched = 1,
            cloud_enriched_at = excluded.cloud_enriched_at,
            updated_at = excluded.updated_at
        """,
        (track_id, genre, evidence_summary, now, now),
    )
    conn.commit()


def get_library_intelligence_stats(conn: sqlite3.Connection, library_id: int) -> dict[str, int]:
    """Return independent counts for local analysis, cloud enrichment, unknown language, and failures."""
    total = int(
        conn.execute("SELECT COUNT(*) FROM tracks WHERE library_id = ?", (library_id,)).fetchone()[0]
    )
    locally_analyzed = int(
        conn.execute(
            """
            SELECT COUNT(*) FROM tracks t
            JOIN track_audio_features f ON f.track_id = t.track_id
            WHERE t.library_id = ? AND f.analysis_status = 'completed'
            """,
            (library_id,),
        ).fetchone()[0]
    )
    failed_tracks = int(
        conn.execute(
            """
            SELECT COUNT(*) FROM tracks t
            JOIN track_audio_features f ON f.track_id = t.track_id
            WHERE t.library_id = ? AND f.analysis_status = 'failed'
            """,
            (library_id,),
        ).fetchone()[0]
    )
    cloud_enriched = int(
        conn.execute(
            """
            SELECT COUNT(*) FROM tracks t
            JOIN track_intelligence_meta m ON m.track_id = t.track_id
            WHERE t.library_id = ? AND m.cloud_enriched = 1
            """,
            (library_id,),
        ).fetchone()[0]
    )
    unknown_language = int(
        conn.execute(
            """
            SELECT COUNT(*) FROM tracks t
            LEFT JOIN track_languages l ON l.track_id = t.track_id
            WHERE t.library_id = ? AND (l.language IS NULL OR l.language = 'Unknown')
            """,
            (library_id,),
        ).fetchone()[0]
    )
    return {
        "total_tracks": total,
        "locally_analyzed": locally_analyzed,
        "cloud_enriched": cloud_enriched,
        "unknown_language": unknown_language,
        "failed_tracks": failed_tracks,
        "remaining_tracks": max(0, total - locally_analyzed - failed_tracks),
    }


def get_track_intelligence_detail(conn: sqlite3.Connection, track_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        """
        SELECT t.track_id, t.title, t.artist, t.album, t.duration_sec, t.fmt,
               f.analysis_status, f.bpm, f.rms_energy, f.valence_estimate, f.arousal_estimate,
               l.language, l.language_code, l.confidence AS language_confidence,
               l.classification_source AS language_source, l.user_override AS language_user_override,
               m.primary_mood, m.genre, m.energy, m.evidence_summary, m.human_confirmed,
               m.classification_version, m.fingerprint, m.updated_at AS intelligence_updated_at
        FROM tracks t
        LEFT JOIN track_audio_features f ON f.track_id = t.track_id
        LEFT JOIN track_languages l ON l.track_id = t.track_id
        LEFT JOIN track_intelligence_meta m ON m.track_id = t.track_id
        WHERE t.track_id = ?
        """,
        (track_id,),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["moods"] = [
        dict(r)
        for r in conn.execute(
            "SELECT mood, confidence, source, is_excluded FROM track_moods WHERE track_id = ? ORDER BY confidence DESC",
            (track_id,),
        ).fetchall()
    ]
    d["activities"] = [
        dict(r)
        for r in conn.execute(
            "SELECT activity, confidence, source FROM track_activities WHERE track_id = ? ORDER BY confidence DESC",
            (track_id,),
        ).fetchall()
    ]
    d["language"] = d.get("language") or "Unknown"
    d["language_code"] = d.get("language_code") or "und"
    d["language_source"] = d.get("language_source") or "unknown"
    d["language_user_override"] = bool(d.get("language_user_override"))
    d["human_confirmed"] = bool(d.get("human_confirmed"))
    return d


def confirm_track_classification(conn: sqlite3.Connection, track_id: str) -> None:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO track_intelligence_meta (track_id, classification_version, fingerprint, human_confirmed, updated_at)
        VALUES (?, 1, '', 1, ?)
        ON CONFLICT(track_id) DO UPDATE SET human_confirmed = 1, updated_at = excluded.updated_at
        """,
        (track_id, now),
    )
    conn.commit()


def reset_auto_classifications(conn: sqlite3.Connection, track_id: str | None = None) -> None:
    """Reset automatic classifications while preserving all human overrides."""
    if track_id:
        conn.execute("DELETE FROM track_moods WHERE track_id = ? AND source != 'human' AND is_excluded = 0", (track_id,))
        conn.execute("DELETE FROM track_activities WHERE track_id = ? AND source != 'human'", (track_id,))
        conn.execute("DELETE FROM track_languages WHERE track_id = ? AND user_override = 0", (track_id,))
        conn.execute("UPDATE track_intelligence_meta SET fingerprint = '' WHERE track_id = ?", (track_id,))
    else:
        conn.execute("DELETE FROM track_moods WHERE source != 'human' AND is_excluded = 0")
        conn.execute("DELETE FROM track_activities WHERE source != 'human'")
        conn.execute("DELETE FROM track_languages WHERE user_override = 0")
        conn.execute("UPDATE track_intelligence_meta SET fingerprint = ''")
    conn.commit()


def undo_human_correction(conn: sqlite3.Connection, track_id: str) -> bool:
    """Restore previous human mood/language snapshot if available."""
    row = conn.execute(
        "SELECT previous_human_snapshot_json FROM track_intelligence_meta WHERE track_id = ?",
        (track_id,),
    ).fetchone()
    if not row or not row["previous_human_snapshot_json"]:
        return False
    snap = json.loads(str(row["previous_human_snapshot_json"]))
    now = utc_now_iso()
    conn.execute("DELETE FROM track_moods WHERE track_id = ? AND source = 'human'", (track_id,))
    for m in snap.get("moods", []):
        conn.execute(
            """
            INSERT INTO track_moods (track_id, mood, confidence, source, is_excluded, updated_at)
            VALUES (?, ?, 1.0, 'human', ?, ?)
            ON CONFLICT(track_id, mood) DO UPDATE SET
                confidence = 1.0, source = 'human', is_excluded = excluded.is_excluded, updated_at = excluded.updated_at
            """,
            (track_id, m["mood"], int(m.get("is_excluded", 0)), now),
        )
    lang = snap.get("language")
    if lang:
        conn.execute(
            """
            INSERT INTO track_languages (
                track_id, language, language_code, confidence, classification_source, user_override, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(track_id) DO UPDATE SET
                language = excluded.language,
                language_code = excluded.language_code,
                confidence = excluded.confidence,
                classification_source = excluded.classification_source,
                user_override = excluded.user_override,
                updated_at = excluded.updated_at
            """,
            (
                track_id,
                lang["language"],
                lang["language_code"],
                float(lang["confidence"]),
                lang["classification_source"],
                int(lang["user_override"]),
                now,
            ),
        )
    else:
        conn.execute("DELETE FROM track_languages WHERE track_id = ? AND user_override = 1", (track_id,))
    conn.execute(
        "UPDATE track_intelligence_meta SET previous_human_snapshot_json = NULL, updated_at = ? WHERE track_id = ?",
        (now, track_id),
    )
    conn.commit()
    return True


def save_agent_search_context(
    conn: sqlite3.Connection,
    *,
    run_id: str,
    thread_id: str,
    context: dict[str, Any],
    status: str = "active",
) -> None:
    now = utc_now_iso()
    conn.execute(
        """
        INSERT INTO agent_search_contexts (run_id, thread_id, context_json, status, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(run_id) DO UPDATE SET
            context_json = excluded.context_json,
            status = excluded.status,
            updated_at = excluded.updated_at
        """,
        (run_id, thread_id, json.dumps(context), status, now),
    )
    conn.commit()


def get_agent_search_context(conn: sqlite3.Connection, run_id: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT run_id, thread_id, context_json, status, updated_at FROM agent_search_contexts WHERE run_id = ?",
        (run_id,),
    ).fetchone()
    if not row:
        return None
    d = dict(row)
    d["context"] = json.loads(str(d.pop("context_json")))
    return d


def update_agent_search_context_status(conn: sqlite3.Connection, run_id: str, status: str) -> None:
    conn.execute(
        "UPDATE agent_search_contexts SET status = ?, updated_at = ? WHERE run_id = ?",
        (status, utc_now_iso(), run_id),
    )
    conn.commit()
