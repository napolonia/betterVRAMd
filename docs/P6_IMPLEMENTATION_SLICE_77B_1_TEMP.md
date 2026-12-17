# P6 Implementation Slice 77B-1: Live Worker-turn registration

## Scope

Connect Manager's native-turn start to the API-owned LiveWorkerTurnRegistry, without moving inference or Tool-result continuation into the API.

## Implementation

- Manager accepts an optional on_turn_started callback for native turns.
- Before invoking run_model_turn, Manager supplies the turn ID and the backend's independent submit_tool_result operation.
- The API queue worker registers the live turn using the originating scheduler request ID.
- The request stream unregisters the live turn when the original request ends.
- Non-API Manager callers remain compatible because the callback is optional.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py
.venv/bin/python -m compileall -q vramd/core/manager.py vramd/api/server.py
```

## Deliberate boundary

This slice establishes the live destination only. Native Tool-call dispatch, approval presentation, and delivery of resolved approval outcomes are not yet connected. Native chat activation remains disabled until those paths are complete.
