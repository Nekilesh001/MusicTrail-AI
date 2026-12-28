# MusicTrail AI — Database Schema

MusicTrail AI uses **SQLite** with WAL mode enabled, foreign keys enforced, and additive schema migrations tracked in `schema_migrations` (`backend/app/database.py`).

## Entity-Relationship Overview

```mermaid
erDiagram
    libraries ||--o{ tracks : contains
    libraries ||--o{ playlists : owns
    tracks ||--o| track_audio_features : analyzed_by
    tracks ||--o| track_moods : classified_by
    tracks ||--o| track_languages : language_of
    tracks ||--o{ track_feedback : receives
    tracks ||--o{ playlist_tracks : included_in
    playlists ||--o{ playlist_tracks : lists
    agent_runs ||--o{ pending_approvals : requests
    agent_runs ||--o{ execution_receipts : produces
```

## Core Tables

| Table | Purpose |
| :--- | :--- |
| `libraries` | Authorized library root paths (`library_id`, `root_path`, `last_scanned_at`). |
| `tracks` | Indexed local audio tracks (`track_id`, `library_id`, `rel_path`, `title`, `artist`, `album`, `duration_sec`, `fmt`, `file_size`, `mtime_ns`, `imported_at`). |
| `playlists` | Saved Reference M3U8 playlists and Physical Playlist Folders (`playlist_id`, `library_id`, `name`, `rel_path`, `storage_mode`). |
| `playlist_tracks` | Ordered track references per playlist. |
| `playlist_proposals` | Server-side HITL playlist previews with `proposal_id`, `storage_mode`, `operation_type`, `existing_file_fingerprint`, `expires_at`, and `status`. |

## Music Intelligence & Personalization Tables

| Table | Purpose |
| :--- | :--- |
| `track_audio_features` | Cached Librosa descriptors (`bpm`, `rms_energy`, `spectral_centroid`, `spectral_rolloff`, `onset_strength`, `rhythmic_activity`, `dynamic_range`, `chroma_json`, `mfcc_json`, `file_fingerprint`, `analysis_version`, `status`). |
| `track_moods` | Hybrid mood/activity/genre classifications (`moods_json`, `activities_json`, `genre`, `valence`, `arousal`, `confidence`, `source`, `cloud_enriched`, `user_override`). |
| `track_languages` | Persistent language classification (`language`, `language_code`, `confidence`, `classification_source`, `user_override`, `updated_at`). |
| `track_feedback` | Human feedback (`like`, `dislike`, `exclude_mood`, `mood_correction`). |
| `user_preferences` | Long-term learned and explicit preferences (`preferred_artists`, `excluded_artists`, `preferred_moods`, `preferred_genres`, `preferred_storage_mode`, custom preference keys). |

## Agent Memory, HITL & Inbox Tables

| Table | Purpose |
| :--- | :--- |
| `conversations` | Persistent conversation threads (`thread_id`, `title`, `created_at`, `updated_at`). |
| `conversation_messages` | Ordered user/assistant messages with structured `result_json`. |
| `agent_runs` | LangGraph run state (`run_id`, `thread_id`, `execution_status`, `state_json`, `iteration_count`). |
| `pending_approvals` | Interrupted HITL proposals (`proposal_id`, `run_id`, `thread_id`, `operation_type`, `payload_json`, `status`, `expires_at`). |
| `execution_receipts` | Idempotent completion receipts preventing duplicate execution on restart/replay. |
| `search_history` | Chronological search events with timestamps (`artist`, `mood`, `activity`, `query`, `result_count`). |
| `playback_history` | Deduplicated recently played history (`track_id`, `played_at`). |
| `agent_search_contexts` | Persistent search continuation contexts (`context_id`, `parent_context_id`, `constraints_json`, `status`). |
| `bulk_batches` / `bulk_items` | Persisted bulk song request batches and per-item status. |
| `inbox_imports` / `organization_proposals` | Imported inbox files, hash/metadata deduplication, and physical file organization undo history. |
