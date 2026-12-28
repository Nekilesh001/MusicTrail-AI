# MusicTrail AI — LangGraph Workflow (Stage 3A.2)

## StateGraph Topology

```mermaid
flowchart LR
    START([User Command]) --> decide[decide_node: LLM Structured Decision + JSON Recovery]
    decide --> execute[execute_node: Local Tool Execution & Memory Update]
    execute --> evaluate[evaluate_node: Goal & Budget Evaluation]
    evaluate -->|needs_followup_turn AND budget < 8 AND no_progress < 2| decide
    evaluate -->|goal satisfied / awaiting ack / shortfall / stop| END([Return Response])
```

## Guardrails & Termination Conditions

- **Maximum Model Decisions:** `MAX_MODEL_DECISIONS = 8` per run (including any 1-time corrective JSON recovery retry).
- **No-Progress Stop:** `MAX_CONSECUTIVE_NO_PROGRESS = 2` consecutive steps with zero progress terminates the loop cleanly.
- **Cancellation:** `cancelled=True` stops execution before calling the model.
- **Insufficient Results:** When `matched_count < requested_count`, `goal_satisfied` remains `False`, `remaining_count = requested_count - matched_count` is recorded, and `clarification_options` are surfaced to the user without silently relaxing artist/language constraints.
- **JSON Error Recovery:** Provider-side JSON generation errors (`HTTP 400 json_validate_failed`) and malformed/invalid Pydantic outputs retry at most once with a corrective instruction (omitting `response_format` on provider JSON mode failure). Auth (`401`/`403`), invalid model (`404`), and rate-limit (`429`) errors are never retried.


## Milestone A Interrupt & Resume Topology
```
decide --> execute --(create_playlist proposal ready)--> approval_gate [interrupt]
   ^          |                                               |
   |          v                                    Command(resume=...)
   +------ evaluate                                           v
                                                        apply_proposal --> END
```
- `approval_gate` pauses execution in SQLite (`musictrail_checkpoints.sqlite`) without consuming LLM tokens.
- `apply_proposal` verifies `execution_receipts` before writing any file so duplicate resumes cannot create duplicate playlists.
