# MusicTrail AI — LLM Integration Guide (Stage 2)

This document explains how Stage 2 connects MusicTrail AI to **Groq** and **NVIDIA** models while keeping credentials secure and preventing unapproved file modifications.

## 1. How the Provider Interface Works

All cloud LLM calls go through a common abstract interface (`LLMProvider` in `backend/app/llm/base.py`):

- `GroqProvider` (`backend/app/llm/groq_provider.py`) targets Groq's OpenAI-compatible endpoint (`https://api.groq.com/openai/v1/chat/completions`).
- `NvidiaProvider` (`backend/app/llm/nvidia_provider.py`) targets NVIDIA NIM's OpenAI-compatible endpoint (`https://integrate.api.nvidia.com/v1/chat/completions`).
- `provider_factory.py` reads `.env` and environment variables server-side, selects the requested provider without silently falling back to another provider, and never exposes API keys to React or Electron's renderer.
- `GET /api/llm/models` queries the selected provider's `/models` endpoint (e.g. `https://api.groq.com/openai/v1/models`) so users can discover models their account has access to, filter chat candidates, or enter a manual model ID fallback. Non-secret provider/model preferences can be saved in SQLite (`app_preferences`).

## 2. How an LLM Converts Text into Structured Actions

When you type a natural-language command (e.g., *"Find five songs by A. R. Rahman"*), `build_decision_messages()` sends:
1. A strict system prompt (`backend/app/llm/prompts.py`) listing the 8 allowed actions and their parameter shapes.
2. A bounded, secret-free context summary (`library_scanned`, `track_count`, and up to 15 sample artist names — never full file paths or audio).
3. Your command text.

The model responds with a single JSON object containing `user_intent`, `selected_action`, `parameters`, `goal_description`, `target_count`, and `explanation`.

## 3. How Pydantic Validates AI Output

Raw text from an LLM is untrusted. `parse_structured_decision()` strips any accidental markdown code fences, parses JSON, and validates it with `StructuredDecision` (`backend/app/llm/schemas.py`):
- Unknown fields (`extra="forbid"`) and unknown `selected_action` names are rejected with `LLMResponseError` (HTTP `422`).
- Each of the 8 actions has its own strict Pydantic parameter model (`ACTION_PARAM_MODELS`) using `extra="forbid"`, `StrictStr`, and `StrictInt`.
- Unexpected fields (such as LLM-supplied `allow_replace`, `approved`, or `file_path`), wrong types (such as `artist: 123` or `strategy: []`), and out-of-range counts are rejected with controlled validation errors.
- Action-specific rules (such as `validate_playlist_name` for `create_playlist`) run automatically.

## 4. How the Application Controls LLM Permissions

The LLM **never** decides whether an action is safe to run without approval:
- `compute_action_metadata()` in `backend/app/llm/schemas.py` checks `selected_action in FILE_CHANGING_ACTIONS` (`{"create_playlist", "organize_library"}`) and sets `requires_human_approval` in Python code.
- Planned actions (`search_online_music`, `find_similar_music`, `organize_library`) are marked `is_implemented: false` and `action_status: "planned_not_implemented"`.
- In Stage 2, the Command Center only previews the structured decision — it never executes file-changing operations automatically.

## 5. How This Connects to LangGraph in Stage 3

In Stage 3, `LLMProvider` will serve as the decision-making model inside a **LangGraph** state machine backed by SQLite checkpoints:
- Each Stage 2 action (`search_local_tracks`, `list_playlists`, `create_playlist`, etc.) maps directly to a typed tool/node.
- File-changing nodes will route through LangGraph `interrupt()` and resume only after explicit human approval bound to a server-side `proposal_id` (already built in Stage 1.1).
