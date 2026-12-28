# Changelog

All notable changes to MusicTrail AI will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Added & Fixed
- **Final Integration & Release Corrections:**
  - **Authorized Download UI & Electron IPC (`inbox_service.py`, `main.py`, `electron/main.ts`, `preload.ts`, `DiscoverAndInboxViews.tsx`, `types.ts`):** Connected `POST /api/inbox/download`, `POST /api/inbox/download/cancel`, and `GET /api/inbox/download/status/{download_id}` through Electron IPC/preload with `requireAuthorizedRoot`, URL/streaming-domain & `Content-Type` validation, single/bulk authorized URL staging, approval preview, progress, cancel, retry, duplicate detection, and immediate Recently Added sync.
  - **Interactive Online Candidates & Artist Top Tracks (`agent_runner.py`, `CommandCenter.tsx`):** Returned structured `online_candidates` (with MBID, source, artwork, local availability, and authorized acquisition flags) separate from local `tracks` and rendered interactive candidate cards. Updated `get_artist_top_tracks` so empty ListenBrainz rankings stay `insufficient_results` (`goal_satisfied=False`) and offer ordinary recordings without fabricating rankings.
  - **True Playlist Append (`agent_runner.py`, `CommandCenter.tsx`, `App.tsx`):** Updated `add_to_playlist` to read existing M3U8/folder playlists, preserve existing track order, skip duplicates, compute `existing_count`/`newly_added_count`/`final_count`, bind server-side HITL proposals to the existing fingerprint + final track list, and pass `allowReplace` cleanly on approval.
  - **Real Integration Tests & Windows Installer (`test_release_integration.py`, `run_backend.py`, `musictrail_backend.spec`, `scripts/build_windows.ps1`):** Added `test_release_integration.py` (4 integration tests), Vitest & Electron E2E coverage, and built/verified `frontend/release/MusicTrail AI-Setup-0.1.0.exe` + `frontend/release/win-unpacked/MusicTrail AI.exe`.

- **Final Implementation & Completion (Phases 1–13):**
  - **Relevance vs. Confidence & Zero-Evidence Exclusion (`CommandCenter.tsx`, `recommendation.py`):** Displayed recommendation `score` (`Relevance`) separately from classification `confidence` (`Class. conf.`), removed zero-evidence candidates from `low_confidence_suggestions`, enforced `requested_count`/`matched_count`/`remaining_count` in `find_similar_local_tracks`, and rejected empty HITL modifications in `apply_proposal_node`.
  - **Multi-Feature Similarity Engine (`backend/app/music_intelligence/similarity.py`):** Added weighted multi-feature similarity (`audio_features` 35%, `mood` 25%, `energy_valence` 15%, half/double-time-aware `tempo` 10%, `genre` 10%, `user_preference` 5%) with missing-feature weight renormalization, artist diversity, seed/duplicate exclusion, and `more_emotional` / `less_energetic` nudges.
  - **Enrichment Stats & Controls (`database.py`, `analysis_service.py`, `main.py`, `AISettings.tsx`):** Added `GET /api/analysis/stats`, `enrich_missing` and `force_all` analysis modes, error surfacing in `last_error`, and Settings UI stats + controls.
  - **Authorized Atomic Download & New Agent Tools (`inbox_service.py`, `agent_runner.py`, `llm/schemas.py`):** Added `download_authorized_audio` (`POST /api/inbox/download`) with `.part` atomic staging, disk-space check, and Mutagen verification; added `get_artist_top_tracks`, `add_to_playlist`, `remember_preference`, `get_preferences`, `forget_preference`, `import_music`, and `bulk_import_music`.
  - **Windows Packaging & Documentation:** Added `backend/musictrail_backend.spec`, `electron-builder` NSIS config in `frontend/package.json`, packaged backend launcher in `frontend/electron/main.ts`, `scripts/build_windows.ps1`, and comprehensive docs (`DATABASE_SCHEMA.md`, `API_REFERENCE.md`, `INSTALLATION.md`, `PROJECT_PRESENTATION.md`).
  - **Tests:** Added `backend/tests/test_final_completion.py` (3 tests) and Vitest coverage in `frontend/src/App.test.tsx` (12 tests total).

### Fixed & Added
- **Milestone B.1.1 (Independent Code Review Corrections):**
  - **Goal Completion & Multi-step Continuation (`agent_runner.py`):** Preserved `requested_count`, `matched_count`, and `remaining_count` in `continue_agent_search()` so partial matches stay `insufficient_results` unless explicitly accepted via `accept_available_results`. Persisted search contexts for `search_local_tracks`, `search_by_mood`, and `find_similar_local_tracks`, issuing chained `next_run_id` contexts while rejecting stale/replayed runs.
  - **Human-Controlled Relaxation & Independent Unknown-Language (`agent_runner.py`, `recommendation.py`):** `relax_constraints` now presents explicit choices (`include_related_moods`, `include_unknown_language`, `drop_language`, `reduce_count`, `cancel_request`) instead of silently relaxing multiple constraints. Fixed `recommendation.py` so `include_unknown_language=True` returns unknown-language matches independently of `include_related_moods`.
  - **Explicit Frontend Continuation Rendering (`CommandCenter.tsx`, `App.tsx`, `types.ts`):** Added explicit `clarification_actions` (removing button-text inference) and rendered full `AgentRunResult` cards in `onContinueAction` without overwriting the main library.
  - **Separate Local & Cloud Enrichment Caching (`database.py` Migration v6, `analysis_service.py`, `AISettings.tsx`):** Added `cloud_enriched` / `cloud_enriched_at` on `track_intelligence_meta` so enabling cloud enrichment enriches locally cached tracks without re-extracting audio, and displayed local vs cloud counts separately.
  - **Tests:** Updated `test_milestone_b1.py`, `frontend/src/App.test.tsx`, and added a 4th Playwright Electron E2E test in `frontend/e2e/desktop.spec.ts`.

### Added & Fixed
- **Milestone B.1 (Music Intelligence & Contextual Agent Corrections):**
  - **Real Language Classification (`database.py` Migration v5, `mood_classifier.py`, `recommendation.py`):** Added persistent `track_languages` and `track_intelligence_meta` tables. Replaced literal filename/path substring matching with priority-ordered classification (`human` > `metadata` / Unicode script > `llm_enrichment` > `folder_hint` > `Unknown`). Never assumes ASCII means English; reports `unknown_language_count` separately.
  - **Recommendation Engine Corrections (`recommendation.py`):** Removed artificial 5% minimum score floor (zero-evidence tracks get `0.0` confidence in `insufficient_evidence`), added canonical mood/activity synonym normalization (`love` → `Romantic`, `night drive` → `Late Night Drive`), weighted related-mood matching, and separated `strong_matches`, `related_suggestions`, and `insufficient_evidence`.
  - **Contextual Continuation & 7 New Agent Tools (`schemas.py`, `prompts.py`, `agent_runner.py`, `CommandCenter.tsx`):** Added `agent_search_contexts` and `POST /api/agent/continue` so clarification buttons dispatch typed actions (`relax_constraints`, `change_search_criteria`, `accept_available_results`, `include_unknown_language`, `cancel_request`) and reject stale continuations. Implemented `get_track_intelligence`, `explain_recommendation`, `update_track_mood` (HITL-gated), `update_track_language` (HITL-gated), `find_similar_local_tracks`, `refine_search`, and `relax_constraints` with partial-title resolution and `undo_human_correction`.
  - **Telegram Incoming Polling (`telegram_service.py`):** Added `getUpdates` background polling (`poll_once`, `start_polling`, `stop_polling`).
  - **Tests:** Added `backend/tests/test_milestone_b1.py` and Vitest structured-continuation test in `frontend/src/App.test.tsx`.

### Added
- **Milestone B (Voice, Bulk Input, Online Discovery, Music Inbox, Intelligent Organization & Optional Telegram Bot):**
  - **Milestone A Review Corrections:** Multi-step autonomous chaining (`search_by_mood`/`search_local_tracks` -> `create_playlist`), agent `storage_mode` support (`reference` & `physical_folder`), hardened `resume_agent_run` & `apply_proposal_node` (validating thread/run match, expiry, storage mode, exact track order, destination, source availability, and `execution_receipts` idempotency), and visible frontend approval errors.
  - **Unified & Bulk Input (`backend/app/bulk_service.py`):** Unified composer in `CommandCenter.tsx` (text, microphone, `.txt`/`.csv` attachment, bulk paste, Send, Stop) with deduplication, persistent `bulk_batches` / `bulk_batch_items` (Migration v4), and per-item status tracking.
  - **Local Voice Assistant (`backend/app/voice_service.py`):** Local Faster-Whisper transcription supporting English, Tamil, and mixed Tamil/English, CUDA/CPU `int8` fallback, explicit model download/status, and editable transcription before sending.
  - **Online Discovery (`backend/app/discovery_service.py`):** Rate-limited, SQLite-cached MusicBrainz, ListenBrainz, and Cover Art Archive client distinguishing `local_playable` vs `online_metadata`, artist details, related artists, and ambiguity handling.
  - **Music Inbox & Watchdog (`backend/app/inbox_service.py`):** Explicit folder monitoring via `watchdog`, write-completion stabilization, temp-file filtering, SHA-256 duplicate detection, native multi-file import, and Audio.com external link registration.
  - **Intelligent Organization (`backend/app/organization_service.py`):** 12-step organization proposal (Language, Artist, Album, Genre, Mood, Activity, Custom playlist) with detailed preview, human approval, original-file preservation, and `undo_organization`.
  - **Optional Telegram Bot (`backend/app/telegram_service.py`):** Authorized-user-ID restricted Bot API remote control (`/status`, `/pending`, `/search`, `/approve`, `/reject`, natural-language commands).
  - **Tests & UI:** Added `Discover`, `Music Inbox`, and `Unorganized` views, `backend/tests/test_milestone_b_part1.py`, `backend/tests/test_milestone_b.py`, and Vitest coverage in `frontend/src/App.test.tsx`.

### Added (Earlier)
- **Milestone A (Music Intelligence, Persistent Memory, HITL & Autonomous Execution):**
  - Added `backend/app/music_intelligence/` (`audio_features.py`, `metadata.py`, `mood_classifier.py`, `recommendation.py`, `analysis_service.py`, `schemas.py`) using Librosa, SoundFile, NumPy, SciPy, and Mutagen for background audio descriptor extraction, representative-segment sampling, file-change caching, hybrid mood/activity classification, optional opt-in batch LLM enrichment, and constraint-aware recommendation.
  - Added versioned SQLite migrations (v1–v3) in `backend/app/database.py` (`track_audio_features`, `track_moods`, `track_activities`, `recommendation_feedback`, `user_preferences`, `conversations`, `agent_runs`, `execution_receipts`) and upsert-based rescanning to preserve cached features and human mood labels.
  - Added `search_by_mood` action, duplicate unsuccessful query prevention, and persistent LangGraph HITL (`SqliteSaver`, `interrupt()`, `Command(resume=...)`, `approval_gate` -> `apply_proposal` with `execution_receipts` idempotency) in `backend/app/agent_runner.py`.
  - Fixed `recently_played` resume deduplication using `playback_session_id` and added `GET /api/agent/recently-played?distinct=true`.
  - Added UI controls for Music Analysis & Personalization in `AISettings.tsx`, Mood/Activity filters & inline mood editor in `TrackTable.tsx`, and Conversation History, Pending Approval resume banner, and track recommendation feedback in `CommandCenter.tsx`.
  - Added `docs/MUSIC_INTELLIGENCE.md`, `docs/MEMORY_AND_HITL.md`, `backend/tests/test_milestone_a.py` (8 tests covering Scenarios 1–5), and Vitest coverage in `frontend/src/App.test.tsx`.

### Added (Earlier)
- **Stage 3A.2 (LangGraph Loop, Verified Playback & Memory Retrieval):**
  - Replaced single-turn execution with a LangGraph `StateGraph` loop (`decide` -> `execute` -> `evaluate`, max 8 model decisions, 2 consecutive no-progress stop, cancellation) in `backend/app/agent_runner.py`.
  - Added playback execution & acknowledgement (`playback_command.request_id`, `awaiting_playback_confirmation`, `POST /api/agent/playback-ack`, explicit `audio.play()` promise handling in `AudioPlayer.tsx`, plus `pause_playback`, `resume_playback`, `next_track`, `previous_track`).
  - Separated chronological `search_history`, `artist_preferences`, `current_playback`, `recently_played`, `selected_tracks`, and `pending_goal` in `agent_threads`; added `recall_memory`, `get_search_history`, `get_recently_played`, `get_selection`, and `get_current_track`.
  - Added insufficient-results tracking (`requested_count`, `matched_count`, `remaining_count`, `clarification_options`), metadata-assisted mood candidate ranking (`select_ranked_tracks` with strict `track_id` validation), and 1-retry LLM JSON error recovery in `backend/app/llm/base.py`.
  - Added `docs/AGENT_ARCHITECTURE.md`, `docs/LANGGRAPH_WORKFLOW.md`, `backend/tests/test_stage3a_2_regressions.py`, and AI-command real `audio.currentTime` advancement E2E test in `frontend/e2e/desktop.spec.ts`.

### Added (Earlier)
- **Stage 3A (Actual Tool Execution, Working Memory & Conversational AI Assistant):**
  - Added `backend/app/agent_runner.py` (`run_agent_command`) and `POST /api/agent/run` connecting LLM structured decisions to real SQLite tool execution (`search_local_tracks`, `list_playlists`, `play_track`, `update_selection`, `create_playlist` proposal preparation).
  - Added `agent_threads` SQLite table in `backend/app/database.py` to persist `AgentConversationState` working memory across turns and restarts, supporting contextual follow-ups (`"Play the first one"`, `"Add these songs to my playlist"`, `"Remove the second song"`, `"Show me more songs by this artist"`).
  - Redesigned `CommandCenter.tsx` into a conversational AI Assistant displaying user/assistant messages, real matched tracks with **Play** and **Add to Playlist** buttons, and a collapsible **Agent Activity** panel.
  - Added `backend/tests/test_stage3a_agent.py` and Electron preload bridge verification (`window.musictrail.getLlmModels`, `saveLlmPreferences`, `runAgentCommand`) in `frontend/e2e/desktop.spec.ts`.

### Added (Earlier)
- **Playlist Storage Modes (`reference` & `physical_folder`):** Added physical playlist folder mode (`Playlists/<Name>/`) with disk-space preflight (`shutil.disk_usage`), duplicate filename resolution (`Track (2).wav`), SHA-256 copy integrity verification, staging rollback on failure, optional `.m3u8` inside folder, and scanner exclusion of `<root>/Playlists/` to prevent duplicate indexing.
- **Dynamic Model Discovery & Preferences:** Added `GET /api/llm/models` (Groq/NVIDIA `/models` discovery distinguishing chat candidates from audio/moderation models), `POST /api/llm/preferences` (`app_preferences` SQLite table), searchable model selector, and manual model ID fallback in `AISettings.tsx`.
- **Clarified Rejection & Replacement Messages:** Distinguished new playlist cancellation, existing replacement cancellation (preserving existing playlist), successful replacement, successful physical copy, and creation failure.

### Fixed (Earlier)
- **Desktop Stabilization & UI Redesign:**
  - Replaced clipped inline playlist preview with an accessible modal dialog (`PlaylistPreviewModal.tsx`) supporting 1+ songs, optional target count, editable name, track removal, conflict confirmation, and permanently visible action buttons.
  - Fixed Electron custom media protocol (`musictrail-media://`) `Range`/`206 Partial Content` forwarding and built a custom seekable `AudioPlayer.tsx` with play/pause, prev/next, elapsed/total time, draggable/click-to-seek bar, volume, mute, repeat, and shuffle.
  - Improved `scanner.py` with `.ogg`/`.opus` support, `total_files_discovered`, `audio_files_discovered`, `permission_errors`, and an expandable scan report + scanning progress indicator in `TrackTable.tsx`.
  - Redesigned the desktop UI with a persistent left navigation sidebar (`Home`, `My Library`, `Artists`, `Albums`, `Recently Added`, `Playlists`, `AI Assistant`, `Settings`), deep charcoal/emerald/violet theme, Lucide icons, and onboarding empty states.
  - Added restricted `openPlaylistsFolder` IPC handler and Playwright Electron E2E test (`frontend/e2e/desktop.spec.ts`), plus `docs/MANUAL_QA.md`.

### Added
- **Unified Input Architecture Prep (Stage 3A Contracts):** Added `backend/app/input_contracts.py` (`NormalizedCommand`, `AgentConversationState`, `SongRequestItem`, `normalize_text_command`) and `docs/UNIFIED_INPUT_ARCHITECTURE.md` defining interchangeable `text`, `voice`, `bulk_text`, `txt_import`, and `csv_import` input normalization and decoupled external music source adapter boundaries.

### Fixed
- **Stage 2.1 (Strict Action Parameter Schemas):** Replaced generic `parameters` dict validation with per-action Pydantic models (`extra="forbid"`, `StrictStr`, `StrictInt`, explicit boundaries) in `backend/app/llm/schemas.py`, blocking unexpected fields, wrong types, approval/replacement flags, and unhandled `TypeError` on invalid `organize_library` strategies.
- **Stage 2.1 (Provider Config Consistency):** Added shared `resolve_provider_name()` validator in `backend/app/llm/provider_factory.py` so both `get_llm_status()` and `create_provider()` reject unsupported providers without silent fallback.
- **Stage 2.1 (Frontend Async & Connection State):** Reset `aiConnectionStatus` to `"untested"` on provider or model ID changes and added request sequence guards (`testConnSeq`, `commandSeq`) in `frontend/src/App.tsx` to discard stale in-flight responses.
- **Stage 2.1 (Tests & Docs):** Added `backend/tests/test_stage2_1_regressions.py` and frontend Vitest coverage in `frontend/src/App.test.tsx`.

### Added
- **Stage 2 (LLM Providers):** Implemented `backend/app/llm/` (`base.py`, `groq_provider.py`, `nvidia_provider.py`, `provider_factory.py`, `schemas.py`, `prompts.py`) supporting Groq and NVIDIA OpenAI-compatible endpoints, Pydantic validation, timeouts, `Retry-After` rate-limit handling, and secret-free `.env` loading.
- **Stage 2 (AI Command Center & Settings):** Added `CommandCenter.tsx`, `AISettings.tsx`, backend `/api/llm/status`, `/api/llm/test-connection`, `/api/llm/command` endpoints, and Electron preload IPC bindings.
- **Stage 2 (Tests & Docs):** Added `backend/tests/test_stage2_llm.py`, `backend/tests/test_stage2_live_opt_in.py`, frontend Vitest cases in `App.test.tsx`, and `docs/LLM_INTEGRATION.md`.

### Fixed
- **Stage 1.1 Part A:** Fixed backend readiness emission race (`ReadySignalingServer` + Electron `/health` retry loop), added SHA-256 `existing_file_fingerprint` stale replacement checks + `create_playlist` operation-type enforcement, and added request sequence versioning in `App.tsx` to discard delayed stale previews.

### Added (Earlier)
- **Stage 1.1 (Overwrite Protection & Atomic Writes):** Added existing playlist conflict detection in previews and execution-time rechecks; implemented atomic M3U8 writes (`os.fsync` + `os.replace` with temp-file cleanup) so original playlists are preserved on failure.
- **Stage 1.1 (Server-Side Proposal Validation):** Added `playlist_proposals` SQLite table with unique `proposal_id`, expiration, status lifecycle (`pending`, `rejected`, `expired`, `approved_consumed`), exact parameter matching, and track-on-disk revalidation.
- **Stage 1.1 (Authorized Roots & FS Safety):** Restricted Electron IPC and backend endpoints to user-authorized library roots; added symlink/junction escape checks on `Playlists/` and target `.m3u8` files.
- **Stage 1.1 (Frontend Refactor & Invalidation):** Extracted `LibrarySelector`, `TrackTable`, `PlaylistBuilder`, `PlaylistPreview`, `SavedPlaylists`, and `AudioPlayer`; added automatic preview invalidation on input/selection changes and explicit replacement confirmation UI.
- **Stage 1.1 (Tests):** Added backend regression tests (`backend/tests/test_stage1_1_regressions.py`) and Vitest frontend component tests (`frontend/src/App.test.tsx`).

### Added (Earlier)
- **Stage 0 (GitHub Init):** Initialized `main` and `dev` branches with `.gitignore`, `.env.example`, `README.md`, `STATUS.md`, `CHANGELOG.md`, `docs/ARCHITECTURE.md`, and `docs/TESTING.md`.
- **Stage 1 (Backend & Desktop):** Implemented FastAPI backend, read-only MP3/FLAC/WAV scanner, UTF-8 M3U8 playlists, HTTP Range audio streaming, and Electron + React + TypeScript desktop shell.
