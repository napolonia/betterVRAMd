# Context Manager Implementation Map

This document maps the current design to the implementation. It is a navigation aid, not a second specification.

## Main runtime path

| Concern | Current implementation |
|---|---|
| Worker configuration and Context session construction | `vramd/worker/process.py` |
| Per-message summary generation for current user and final assistant response | `vramd/worker/process.py` |
| Managed stage preparation, historical summary lookup, Strategy 3 aggregation, candidate revisions, and diagnostics | `vramd/worker/context_session.py` |
| Usable input budget and oldest eligible message selection | `vramd/worker/context_policy.py` |
| Parsing saved summary sections and building the deterministic aggregate | `vramd/context/message_summary_aggregation.py` |
| Summary prompt construction, parsing, and output validation | `vramd/context/summarization.py` |
| Per-message summary storage, fingerprint validation, and canonical source snapshots | `vramd/db/database.py` |
| Request-time canonical source refresh and assistant summary publication | `vramd/api/server.py` |
| Context configuration model and settings mapping | `vramd/core/config.py` |
| Native ↔ Worker wire contract | [IPC.md](IPC.md) |

## Important runtime boundaries

- Manager and Scheduler retain their existing request and Worker lifecycle responsibilities. Context Management does not load, sleep, or wake a model.
- The native dispatcher owns the stage gate and the native route owns template/media processing and authoritative model-position measurement.
- The Worker-owned Context session prepares and revises structured candidates and decides accept/revise/fail from native measurements.
- Strategy 1 uses the already-awake selected Worker model for its bounded one-message summary generation.
- Strategy 3 is deterministic application code. It does not invoke a model.
- ConversationDatabase owns canonical messages and the separate per-message summary records.
- Strategy 0 and Strategy 3 only change the inference candidate. Neither mutates persisted conversation history.

## Useful diagnostics

The Worker emits `[CONTEXT_TRACE]` records. The per-message path has distinct diagnostics for summary lookup, aggregation, the exact representations in the accepted inference candidate, and oldest-first trimming. The read-only summary viewer reports persistence state only; it does not prove that a saved summary was used in a particular inference.

Relevant trace phases include:

- `per_message_summary_lookup`
- `message_summary_aggregation`
- `inference_context_ready`
- `history_trim_oldest_message`
- `validate_start` and `decision`

## Focused test locations

- `tests/test_context_session.py`
- `tests/test_context_policy.py`
- `tests/test_context_summarization.py`
- `tests/test_context_summary_persistence.py`
- `tests/test_worker_message_summaries.py`
- `tests/test_worker_turn_dispatch.py`
- `tests/test_context_ipc_transport.py`
- `tests/test_llama_cpp_ipc.py`
- `tests/test_conversation_database.py`
- `tests/test_conversation_api.py`
- `tests/test_api_server.py`
