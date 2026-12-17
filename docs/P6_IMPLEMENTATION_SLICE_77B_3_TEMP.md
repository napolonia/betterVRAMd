# P6 Implementation Slice 77B-3: API stream-consumer Toolbox dispatch

**Status:** Implemented; user validation pending.  
**Branch:** `vmm-sleep-wake`

## Scope

Consume native Worker `tool_call` events on the queued stream-consumer thread, dispatch through the existing request-scoped Toolbox path, and return immediate outcomes to the original live Worker turn.

## Implementation

- Added `_handle_native_worker_tool_call()` to validate the event, create the existing `InferenceToolCall` value, and call `dispatch_model_tool_calls()`.
- Completed and failed outcomes are delivered through `LiveWorkerTurnRegistry.deliver_tool_result()`.
- Approval-required outcomes are registered against the original request, turn, Tool event, and Tool-call identity, then emitted as `tool_activity` data with the approval request.
- The IPC callback still only publishes an event snapshot to the stream queue. Toolbox work occurs only after the stream consumer dequeues it.
- Native chat activation remains disabled pending the client approval presentation and resolution bridge.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_api_server.py -k 'native_worker_tool_call'
.venv/bin/python -m compileall -q vramd/api/server.py
```

## Boundary

This slice does not yet add live approval controls to the WebUI or route approval resolution into the registry. It does not activate native chat turns.
