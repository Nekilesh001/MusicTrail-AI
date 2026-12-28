# MusicTrail AI — Testing Strategy

## Overview

Every stage of MusicTrail AI is verified with automated tests using generated temporary fixtures (never touching any personal music library) and manual verification steps.

## Stage 1 & 1.1 Testing

### Backend Automated Tests (`backend/tests/`)
- `test_stage1_acceptance.py`:
  - Generates a temporary library with 6 matching tracks (including Tamil characters and spaces) and 2 non-matching tracks, plus unsupported/corrupt/temp-download files.
  - Verifies `401` auth enforcement, read-only scan, stable `track_id`s, preview & reject with zero disk writes, approved UTF-8 `.m3u8` creation with relative paths, reopening & resolving entries, HTTP `206` Range seeking, SHA-256 unchanged originals, simulated backend restart persistence, and shortfall reporting.
- `test_security_and_edge_cases.py`:
  - Missing tags fallback, unsafe/reserved playlist name rejection, `.m3u8` path-escape blocking, and ephemeral port subprocess startup.
- `test_stage1_1_regressions.py`:
  - Duplicate playlist conflict detection and cancelled replacement.
  - Explicitly approved replacement (`allow_replace=True`).
  - Original playlist preservation on atomic write failure (`os.replace` failure).
  - Server-side proposal validation: invalid proposal ID, rejected approval, replayed approval, changed song selection, and changed playlist name.
  - Missing tracks between preview and execution.
  - Invalid playlist destination and unauthorized library root rejection.
  - `Playlists` directory outside authorized root (junction/symlink escape).

### Frontend Component Tests (`frontend/src/App.test.tsx`)
- Preview invalidation when playlist name, track selection, or target count changes.
- Conflict warning and disabled approval button until explicit replacement confirmation is checked.
- Delayed stale preview response discarded when inputs change in-flight.
- AI Command Center submission, loading state, structured decision preview, clear button, error display, and Settings Test Connection.

### Stage 2 & 2.1 Backend Tests (`backend/tests/test_stage2_llm.py`, `test_stage2_1_regressions.py`, `test_stage2_live_opt_in.py`)
- Provider selection, no silent fallback, shared provider validation (`get_llm_status` & `create_provider` both reject unsupported providers), missing/invalid credentials, invalid model config, timeouts, HTTP 429 `Retry-After`, malformed JSON, unknown actions, strict per-action parameter validation (`list_playlists`, `search_local_tracks`, `create_playlist`, `organize_library`, etc.), and no auto-execution of file-changing actions.
- Opt-in live provider test (`RUN_LIVE_LLM_TESTS=1`).

### Stage 3A & 3A.2 Agent Tests (`backend/tests/test_stage3a_agent.py`, `test_stage3a_2_regressions.py`)
- LangGraph `StateGraph` loop (`decide` -> `execute` -> `evaluate`), max 8 model decisions, 2 consecutive no-progress stop, cancellation.
- Playback acknowledgement (`playing`, `paused`, `failed`, stale `request_id` rejection, false success prevention, repeated playback of same track).
- Chronological `search_history` & `last_searched_artist` retrieval, insufficient results (`requested_count`, `matched_count`, `remaining_count`, `clarification_options`).
- Provider-side JSON error recovery (`HTTP 400 json_validate_failed`) and malformed JSON 1-retry recovery.
- Metadata-assisted mood candidate ranking with strict `track_id` validation.

### Milestone A Tests (`backend/tests/test_milestone_a.py` & `frontend/src/App.test.tsx`)
- Local audio feature extraction (Librosa/SoundFile/NumPy/SciPy), file-change cache invalidation, and graceful corrupt-file handling.
- Scenarios 1–5 end-to-end:
  1. Analyze temporary library -> mood recommendation -> human mood override -> survives re-analysis.
  2. Multi-step mood playlist creation -> LangGraph `interrupt()` -> `Command(resume="approve")` -> M3U8 written.
  3. Interrupted approval persisted in SQLite across restart -> approved once -> `execution_receipts` idempotency.
  4. Rejected recommendation excluded from subsequent recommendation calls.
  5. Shortfall reporting (`requested_count`, `matched_count`, `remaining_count`) & rejection writing no files.
- Playback `recently_played` resume deduplication (`playback_session_id` + `is_resume`) and `good_match`/`not_a_match` + learned preference reset APIs.
- Frontend Vitest coverage for mood/activity filters, Music Analysis controls, and HITL pending approval resume.

### Desktop & Build Checks
- `npm --prefix frontend test` (Vitest component tests)
- `npm --prefix frontend run test:e2e` (Playwright Electron E2E: 10 generated WAV fixtures, scan, filter, play, seek at 25%/50%/90%, 1-song playlist reject/approve, conflict detection, responsive viewports, restart persistence)
- `npm --prefix frontend run typecheck`
- `npm --prefix frontend run build`
- `npm --prefix frontend run dev:desktop`
- Manual QA checklist: [docs/MANUAL_QA.md](MANUAL_QA.md)


### Milestone B.1 Regression Tests (`backend/tests/test_milestone_b1.py` & `frontend/src/App.test.tsx`)
- English track without `"English"` in path, `Unknown` language separation, `include_unknown_language`, Emotional/Romantic English search.
- Mood/activity synonym normalization, zero-evidence `0.0` confidence (no 5% floor), human exclusions enforcement.
- Contextual continuation (`relax_constraints`, `change_search_criteria`) preserving criteria and rejecting stale continuations.
- Partial-title resolution, `get_track_intelligence`, HITL `update_track_mood` approve/reject, `reset_auto_classifications`, `undo_human_correction`, duplicate classification caching, offline LLM fallback, and Telegram `poll_once`.
- Frontend Vitest test verifying clarification buttons dispatch `continueAgentRun` instead of raw text prompts.

### Milestone B.1.1 Regression & E2E Tests
- Preserved `requested_count`, `matched_count`, and `remaining_count` across multi-step `continue_agent_search` calls; verified `relax_constraints` presents explicit choices without silently relaxing multiple constraints; verified `include_unknown_language=True` works independently of `include_related_moods`.
- Verified `search_local_tracks` insufficient-result context persistence, `accept_available_results`, and separate local audio vs `cloud_enriched` caching.
- Added 4th Electron E2E test in `frontend/e2e/desktop.spec.ts` covering insufficient artist search, `Relax constraints`, continuation rendering, stale continuation rejection, partial accept, and persistent human mood correction.


## Final Integration & Release Verification

- **Backend pytest (`108 passed, 1 skipped`):** Added `backend/tests/test_release_integration.py` covering online search candidate cards, empty `get_artist_top_tracks` goal evaluation, true playlist append (`10 + 2 = 12`), duplicate skipping, rejection preservation, authorized download + blocked streaming domain rejection, Recently Added sync, bulk import partial failure, persistent mood modification, restart recovery, and search-to-playlist E2E.
- **Frontend Vitest (`13 passed`) & TypeScript:** Added regression test in `frontend/src/App.test.tsx` for interactive `assistant-online-candidates` and the `Music Inbox` authorized download preview/approval flow.
- **Electron Playwright E2E (`5 passed`):** Verified `window.musictrail.downloadAuthorizedAudio` / `cancelAuthorizedDownload` / `getAuthorizedDownloadStatus` runtime availability and Music Inbox domain-blocking via real Electron IPC -> FastAPI.
- **Windows Packaging Verification:** Built `frontend/release/MusicTrail AI-Setup-0.1.0.exe` via `scripts/build_windows.ps1` and verified standalone `musictrail-backend.exe` + `MusicTrail AI.exe` startup, SQLite DB initialization, zero bundled `.env` files, scanning, playback, and shutdown in an isolated temp `userData` directory.
