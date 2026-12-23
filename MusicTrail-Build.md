# MusicTrail AI | Antigravity implementation brief

Act as the implementing engineer and a patient tutor. Build a working Windows desktop app in the open project. The owner is learning agent control, memory, human approval and goal evaluation. Complete the implementation through packaging. A plan, screenshots or simulated UI alone are insufficient.

## Working agreement

1. Inspect the workspace, existing instructions, Git status and installed runtimes. Preserve existing work. Reuse working code. In an empty folder scaffold here. Never reset the repo, publish, use paid services, change system policies or touch a personal music collection during development. Use a generated temporary library for every automated test.
2. Write STATUS.md with the stages below, assumptions, test commands, results and open issues. Keep it current so another session can resume. Explain each stage briefly in beginner terms. Implement, run checks, fix failures and rerun before advancing. Continue through all stages unless the owner explicitly limits the run. If a credential or Windows host is missing, finish all independent work and record exactly which checks remain unverified.
3. Use one agent, one local database and a small number of modules. Avoid extra infrastructure. Pin compatible dependency versions, commit lockfiles to the project tree, and document the tested runtime versions. Never invent package versions, endpoints, model IDs, successful builds or test output. Keep this brief available for future sessions.

## Stage 1 — A real disk playlist without API keys

Use Electron with React, Vite and TypeScript for Windows. Use Python, FastAPI, SQLite and Mutagen locally. Electron main starts and stops the backend. Use an ephemeral loopback port and per-launch random token, authenticated requests through narrowly scoped preload IPC, context isolation, sandboxing, no renderer Node access, no permissive CORS or arbitrary shell calls. Reject unexpected senders, navigation and IPC payloads. Keep the renderer unaware of backend secrets. Use ordinary status polling initially.

Build a native folder picker, read-only recursive scan, song table, artist filter, selection, preview and approval. Support MP3, FLAC and WAV indexing. Handle Unicode, missing tags, corrupt files and permission errors without aborting the scan. Store stable track IDs and relative paths. Exclude program files, temporary downloads and symlinks or junctions outside allowed storage. Offer local playback via a restricted track-ID handler with seeking. Show unsupported formats honestly.

First acceptance test using generated playable audio fixtures with artist tags, including Tamil characters and spaces

- Pick a temporary root with six matching songs and two others. Preview five unique tracks for Night Drive. Reject once and prove there are no playlist writes. Approve a revised selection and create Playlists/Night Drive.m3u8 under the root.
- Write UTF-8 extended M3U with relative paths from the playlist directory. Reopen and resolve each entry, check five unique existing files and test playback separately. No duplicate copies of audio. Restart and reopen the saved playlist. If only three songs match, present that shortfall and offer options.
- Prove the original files are unchanged. Provide a one-command development launcher and a repeatable smoke test before adding AI.

## Stage 2 — Command center and cloud model

Implement a shared provider adapter with Groq first and NVIDIA as a selectable alternative. Use a compatible chat client where supported. Check current official provider docs and model capabilities. Implement Settings → Test connection with a small structured action request, only when initiated by the user. Never silently switch providers. Respect quotas, timeouts and Retry-After. Avoid spinning on errors.

Provide a blank .env.example for local backend development

    LLM_PROVIDER=groq
    GROQ_API_KEY=
    GROQ_MODEL=
    NVIDIA_API_KEY=
    NVIDIA_MODEL=
    JAMENDO_CLIENT_ID=
    MUSICBRAINZ_CONTACT=

The owner supplies one provider key and a model ID privately. Never ask for secrets in chat, read out existing .env contents, bundle credentials, log tokens or expose keys to React. Ignore secrets, user DBs and media in Git. Support runtime environment variables for packaged use. Without keys the library and manual tools must work. Label any scripted test adapter clearly and keep it out of production.

Send only the command, relevant preferences and bounded metadata summaries with opaque IDs. Explain cloud data sharing before first use. Never upload audio, full paths or the entire library. Treat filenames, API results and tags as untrusted data.

## Stage 3 — Actual agent, memory and pause/resume

Use LangGraph with SQLite checkpoints keyed by thread ID and a separate logical store for durable preferences, tracks, playlists, feedback, runs and operation receipts. Use migrations. Keep state small and JSON serializable.

- Store goal, constraints, target count, candidate IDs, rejected IDs, approved IDs, last observation, plan revision, counters and status.
- Give the model typed actions to inspect preferences, search local tracks, search online, request similar tracks or top recordings, ask a question, propose a playlist/download/organization plan, or finish. Enable only available tools. Validate all actions and arguments with Pydantic and an allowlist. Never run generated code, paths, SQL or shell commands.
- Each turn feed the actual observation back to the model. The model decides the next action. Code enforces scope, approval and success. Retry malformed output once. Stop after 8 model decisions per run or 2 consecutive no-progress attempts. Support cancel and a clear partial result. Human pauses consume no turns.
- Use LangGraph interrupt and resume for feedback and approval. Separate proposal, interrupt and execution nodes. Bind approval to the displayed operation list, root, IDs, destinations and revision. Reject stale or replayed approvals. Revalidate at execution. Persist receipts for idempotent restart. Changed plans require fresh review. No LLM action can approve itself.
- Like, dislike, skip, edit or request more. Persist explicit long-term preferences with view/edit/forget. A dislike applies to the track in context. Avoid inferring a permanent artist ban. Show selected tools, counts and concise reasons, never hidden reasoning.
- Demonstrate “Create Night Drive with five tracks by my favourite artist.” Ask if the favourite is unknown. Reject a track, find a replacement, restart while paused, approve once, verify the file and count, and report the actual outcome. A model finish request alone cannot mark success.

## Stage 4 — Online discovery

Use MusicBrainz for artist, recording and album search with a meaningful application contact, caching and a shared one-request-per-second limiter. Resolve ambiguous names with user selection. Check ListenBrainz documentation for currently supported artist popularity and related recordings. Report source, metric and missing coverage. Never substitute a user's top songs for an artist's global ranking. Use available tags, artist relationships and feedback to estimate similar vibe. Explain matches and label inference. Offer more from this artist, similar vibe and top songs. Artwork is optional with a fallback.

Keep provider IDs separate. Never assume identical song titles identify the same recording. Separate online bookmarks from local playable entries. Show source links and unavailable states. Never fabricate tracks, popularity or download links.

## Stage 5 — Licensed downloads

Support single songs and whole playlist batches using Jamendo with the owner's client ID. Verify current terms, track permission, license and provider-supplied download URL. Require audiodownload_allowed explicitly true at planning and again before download. Block absent or revoked permission. Never rip streams. For unavailable tracks offer official listening links. Show eligible, skipped and unmatched items before approval. Do not silently substitute a cover or remix.

Use only trusted provider HTTPS hosts, validate redirects, bound size and time, stream to temporary files, validate actual audio, deduplicate by provider ID and content hash, then finalize without overwriting. Clean up failed partial downloads. Store license, attribution, source and receipt. Show progress, cancel, individual failures and retry only failed approved items. Keep verified successes. Distinguish “five songs saved” from “five songs recommended”.

## Stage 6 — Physical organization and library management

Use a single user-selected library root. Default to Music/Language/Artist, Playlists and Downloads. Support alternative artist or playlist-based organization. Use Unknown for uncertain tags and let the user correct them. Keep one canonical audio copy with multiple playlist references. Support playlist creation, editing, reordering, export and playback.

Preview all source and destination changes, including affected playlists. Reject traversal, Windows reserved names, unsafe characters, links escaping the root and conflicting paths. Never overwrite unrelated files or permanently delete music. Journal moves, update managed playlist references atomically where possible, verify results, and implement recovery and undo for supported moves. Refuse undo on conflicts. Detect duplicates for review only. Stop safely on lost access or low disk space.

## Stage 7 — Desktop polish and delivery

Design a dark, accessible music app with a sidebar, search, album artwork, readable lists, persistent player and command drawer. Group Library, Discover, Playlists, Downloads and Settings. Show pending approvals, progress, memory controls and task history. Handle loading, empty, offline, error and cancelled states. Connect every visible control to real behavior. Support keyboard navigation. Keep the UI responsive during scans.

Package the Python backend as a sidecar with PyInstaller and the Windows app with electron-builder or equivalent. Keep writable state under the user application data directory. Test startup and shutdown, packaged paths with spaces, backend cleanup and persistence. Never claim a Windows build passed if only tested elsewhere.

## Release checklist

- Provide README.md with exact Windows PowerShell setup, one-command launch, provider configuration, live smoke tests, troubleshooting, packaging and uninstall instructions. Include a small architecture diagram and a guided demo.
- Run backend pytest, frontend type checking, linting, component tests, production build and Electron end-to-end smoke tests. Add deterministic offline fixtures for missing keys, malformed tool output, provider quota, API timeout, prompt-like metadata, blocked download, duplicate files, stale approval, crash recovery, path escape, broken playlist links and no-progress stop.
- Run a separate opt-in real API check when configured. Record real vs simulated results separately. Verify no secrets or personal audio in build artifacts. Report files changed, commands and outcomes, known limitations and next exact launch command. Fix reproducible failures before reporting completion.

## Official references to check during implementation

- https://console.groq.com/docs/openai
- https://docs.api.nvidia.com/nim/reference/llm-apis
- https://docs.langchain.com/oss/python/langgraph/interrupts
- https://www.electronjs.org/docs/latest/tutorial/security
- https://musicbrainz.org/doc/MusicBrainz_API
- https://listenbrainz.readthedocs.io/en/latest/users/api/index.html
- https://developer.jamendo.com/v3.0/tracks
