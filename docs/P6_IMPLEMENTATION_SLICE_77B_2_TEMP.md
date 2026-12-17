# P6 Implementation Slice 77B-2: Immediate live-turn Tool result delivery

**Status:** Implemented; user validation pending.  
**Branch:** `vmm-sleep-wake`

## Scope

Add the registry primitive for sending an immediate Toolbox result to the original live Worker turn. This covers completed and failed Tool calls that do not require user approval.

## Implementation

- Added `LiveWorkerTurnRegistry.deliver_tool_result()`.
- Delivery is correlated against the exact Scheduler request ID, native Worker turn ID, and Tool-call ID.
- The registered independent `submit_tool_result` callback receives the Worker IPC payload.
- No inference continuation request or API-owned model loop is introduced.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_worker_turn_registry.py
.venv/bin/python -m compileall -q vramd/worker/turn_registry.py
```

## Boundary

This slice does not yet dispatch native `tool_call` events from the API stream consumer, register approval requests, present approval controls, or activate native chat turns. Those remain separate follow-up work.
