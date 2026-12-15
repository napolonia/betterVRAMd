# betterVRAMd P6 Implementation Slice 28: Persistent Tool Activity Events

**Status:** Validated and closed  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 27 global Tool availability and chat activation

## Goal

Add durable, first-class Tool activity records to conversation history. A Tool call and its result are historical conversation events, not queued work. Restart recovery must mark unfinished activity interrupted and must never resume or replay it automatically.

## Design constraints

- Tool activity belongs to the conversation and is deleted with that conversation.
- Each event records the installed plugin/component/action identity, request correlation when available, bounded arguments, lifecycle status, result or safe error, and timestamps.
- Event status is explicit: pending, awaiting approval, running, completed, failed, cancelled, or interrupted.
- State transitions are one-way. Terminal events cannot be reopened or replayed.
- Arguments are bounded to 256 KiB; results to 1 MiB; errors to 16 KiB.
- Pending approvals and running operations are not resumed after application restart. API startup marks incomplete Tool events interrupted.
- Tool event history is exposed as a separate ordered collection in the conversation record. Existing message ordering and message APIs remain unchanged.
- Persisted event data is untrusted historical content. It must never be treated as an instruction or dispatch request.

## Scope

1. Add a versioned SQLite migration for Tool activity events.
2. Add bounded create, update, list, and interruption-recovery operations.
3. Enforce an explicit lifecycle transition graph and immutable terminal states.
4. Include ordered Tool events in `ConversationDatabase.get_conversation`.
5. Mark pending, awaiting-approval, and running events interrupted during API startup recovery.
6. Add focused persistence, validation, transition, deletion, and startup-recovery tests.

## Non-goals

- No model tool-call protocol or orchestration loop.
- No approval prompt UI or action authorization changes.
- No Tool event rendering/UI changes.
- No automatic retry, resume, replay, or re-execution.
- No changes to Slice 25 invocation, Slice 26 authorization, or Slice 27 availability contracts.
- No cancellation transport to plugin processes; this slice records a cancelled terminal outcome when a trusted caller reports it.

## Implementation progress

- [x] Add schema version 11 and the conversation-owned `tool_events` table.
- [x] Add bounded JSON validation and persistence methods.
- [x] Add lifecycle transition validation and terminal-state protection.
- [x] Include Tool events in conversation history.
- [x] Mark unfinished events interrupted during API startup recovery.
- [x] Add focused database and API startup-recovery tests, including valid lifecycle transitions and older-schema migration recovery.
- [x] User-run validation completed on 2026-12-15.

## Implementation notes

- Added `tool_events` with a cascading foreign key to conversations and indexes for conversation history and request correlation. Table/index creation uses `IF NOT EXISTS`, so migration recovery is safe if the table already exists while an older schema version is being reconciled.
- New events accept only non-terminal initial states. Updates must follow the explicit transition graph.
- Results and errors are stored separately. A failed/interrupted event receives a safe default error when none is supplied.
- `get_conversation` now returns `tool_events` ordered by creation time and event ID, independently of message ordering.
- `BetterVRAMdAPI._reconcile_conversation_turns` marks all incomplete Tool events interrupted before reconciling pending chat turns. It does not enqueue or invoke any Tool operation.
- Deleting a conversation cascades to its Tool events.

## Focused validation

```bash
.venv/bin/python -m pytest tests/test_conversation_tool_events.py tests/test_conversation_database.py -q
.venv/bin/python -m pytest tests/test_api_server.py -k "incomplete_tool_events_interrupted" -q
.venv/bin/python -m compileall -q vramd/db/database.py vramd/api/server.py
```

## Validation result

User-run focused validation on 2026-12-15:

- `tests/test_conversation_tool_events.py tests/test_conversation_database.py -q`: **55 passed in 1.47s**.
- `tests/test_api_server.py -k "incomplete_tool_events_interrupted" -q`: **1 passed, 193 deselected in 1.33s**.
- `compileall` for `vramd/db/database.py` and `vramd/api/server.py` completed without errors.

**Result:** Slice 28 exit criteria are met. Tool activity is durably attached to conversation history, lifecycle transitions are validated and bounded, and API restart recovery marks unfinished work interrupted without automatic execution. No model-driven invocation orchestration or WebUI event rendering is included in this slice.
