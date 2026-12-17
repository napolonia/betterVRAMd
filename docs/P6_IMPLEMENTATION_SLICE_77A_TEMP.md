# P6 Implementation Slice 77A: non-blocking Worker turn-event transport

**Status:** Implemented; user validation pending.  
**Architecture authority:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`  
**Branch:** `vmm-sleep-wake`

## Scope

Establish the transport boundary for typed Worker-turn events without running Toolbox or approval work on the IPC reader thread.

## Changes

- Manager accepts an optional `on_turn_event` callback and forwards typed Worker events to it.
- API queue workers use that callback only to enqueue a detached event snapshot into the request stream queue.
- The request stream consumer forwards the queued event on the `worker_turn_event` stream channel.
- Existing text/reasoning/status behavior remains intact.

## Deliberate boundary

Native chat submission is not activated yet. Tool-call events are transported but not dispatched in this sub-step. The next sub-step must consume them, dispatch through the existing Toolbox service, register pending approval against `LiveWorkerTurnRegistry`, and deliver completed/denied/failed outcomes through Manager's backend-facing Tool-result method. Only after that path is connected should chat requests be marked as native Worker turns.

No timeout, new limit, or security behavior is added.

## Validation

```bash
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py
.venv/bin/python -m compileall -q vramd/core/manager.py vramd/api/server.py
```

## Follow-up fixture correction

The native-turn event regression test uses a lightweight manager built with `VRAMdManager.__new__()`. Its shared fixture now initializes `_tool_call_observed_models`, matching the field initialized by the production constructor. This keeps the test focused on typed event relay rather than failing on incomplete mock-manager state.
