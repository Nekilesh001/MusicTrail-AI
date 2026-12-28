# MusicTrail AI — Academic & Architectural Presentation Guide

This document explains MusicTrail AI's autonomous agent architecture in clear, structured terms for project demonstration and academic review.

## 1. Problem Statement & Design Philosophy

MusicTrail AI is a **local-first, Human-in-the-Loop (HITL) autonomous desktop agent** for managing, analyzing, discovering, and organizing a personal music library. Unlike cloud-only chatbots or stateless scripts, MusicTrail AI separates:

1. **LLM Reasoning** (Groq / NVIDIA via a unified provider interface) — decides *what* action to take and *how* to parameterize it.
2. **Deterministic Validation & Guardrails** (Pydantic v2 + SQLite state) — strictly forbids arbitrary code/shell execution, path traversal, or silent file mutations.
3. **Human-in-the-Loop Approval** (LangGraph `interrupt` + persistent `pending_approvals`) — pauses any state-mutating or file-writing operation until the user explicitly approves, modifies, or rejects it.

## 2. End-to-End System Architecture

```mermaid
flowchart LR
    UI["React 19 UI (Command Center, Library, Player)"] <-->|Preload contextBridge IPC| Electron["Electron Main Process (Media Stream 206, Dialogs, Spawner)"]
    Electron <-->|"HTTP + X-MusicTrail-Token (127.0.0.1)"| FastAPI["FastAPI Backend"]
    FastAPI --> Agent["LangGraph Bounded Agent Loop (max 8 decisions)"]
    Agent --> LLM["Groq / NVIDIA Provider Abstraction"]
    Agent --> Intel["Music Intelligence (Librosa + Mutagen + Similarity)"]
    Agent --> Store["SQLite (Memory, Tracks, Moods, Approvals)"]
    Agent --> Files["Authorized Local Filesystem (M3U8 & Physical Folders)"]
```

## 3. Autonomous Agent Loop (LangGraph)

```mermaid
flowchart TD
    Start([Normalized User Input]) --> Decide["decide_action Node (LLM + Working Memory)"]
    Decide -->|Validated Tool| Execute["execute_tool Node"]
    Execute --> Observe["observe_and_evaluate Node"]
    Observe -->|Goal Met| Done([Completed])
    Observe -->|Insufficient Results| Options["Clarification / Continuation Options"]
    Observe -->|Candidates Ready| Rank["rank_candidates Node"]
    Rank --> Observe
    Observe -->|Mutating Operation| HITL["Human Approval Interrupt (pending_approvals)"]
    HITL -->|Approve / Modify| Apply["apply_proposal Node + Receipt"]
    HITL -->|Reject| Cancel([Preserved / Cancelled])
    Apply --> Done
    Observe -->|Budget = 8 or 2 No-Progress| Stop([Bounded Stop])
```

## 4. Key Agentic AI Concepts Implemented

1. **LLM-Controlled Decision Making & Structured Output**: Prompts constrain the LLM to emit strict Pydantic-validated JSON (`AgentDecision`), with automatic single-retry recovery on malformed JSON.
2. **Dynamic Tool Selection**: The agent dynamically selects among local search, multi-feature similarity (`find_similar_local_tracks`), mood search (`search_by_mood`), memory recall, playback control, online discovery (`MusicBrainz`/`ListenBrainz`), playlist creation, preference memory, and file organization.
3. **Short-Term & Long-Term Memory**:
   - *Short-term*: Conversation threads, `search_history`, `playback_history`, `last_search_results`, and `agent_search_contexts`.
   - *Long-term*: `user_preferences` (preferred/excluded artists, moods, genres, storage mode) and `track_feedback` persisted in SQLite across restarts.
4. **Human-in-the-Loop (HITL) Safety**: Playlist writes, mood/language overrides, and physical file organization create server-side proposals bound to `thread_id`, `run_id`, `proposal_id`, and file fingerprints, surviving app restarts without bypassing approval.
5. **Goal Evaluation & Bounded Execution**: Every search tracks `requested_count`, `matched_count`, and `remaining_count`. A maximum of 8 model decisions and 2 consecutive no-progress checks prevent infinite loops.
6. **Multi-Feature Music Intelligence**: Librosa extracts BPM, RMS energy, spectral centroid/rolloff, onset strength, dynamic range, chroma, and MFCCs. Similarity ranking combines weighted audio features (35%), mood overlap (25%), energy/valence (15%), half/double-time-aware tempo (10%), genre (10%), and user preference (5%), renormalizing weights when features are absent.

## 5. Known Limitations & Future Work

- **Limitations**: Free public metadata APIs (MusicBrainz/ListenBrainz) enforce rate limits and do not provide copyrighted audio downloads; Faster-Whisper voice transcription requires downloading a local model on first use; Windows NSIS `.exe` installer packaging requires `pyinstaller` and `electron-builder` on the build host.
- **Future Work**: Optional neural audio embeddings (CLAP/Essentia), full Telegram bot daemon service, and code-signed Windows auto-updates.
