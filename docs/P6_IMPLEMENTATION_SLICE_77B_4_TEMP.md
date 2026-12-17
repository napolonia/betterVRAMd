# P6 Implementation Slice 77B-4: approval result delivery

**Status:** Implemented; user validation pending.  
**Branch:** `vmm-sleep-wake`

## Scope

Connect the existing approval-resolution endpoint to the original live native Worker turn.

## Implementation

- The live registry now keeps the originating Scheduler request identity separate from the approval request ID presented to the client.
- Pending approvals are indexed by approval request ID and Tool event ID, then resolved to the registered live turn and Tool-call ID.
- The existing approval-resolution flow forwards completed results, user denials, and execution failures through the Worker `tool_result` channel.
- Legacy approval flows without a live Worker mapping retain their existing continuation-handle behavior.
- Tests verify distinct request identities and delivery to the original paused Worker turn.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_worker_turn_registry.py tests/test_api_server.py -k 'worker_turn_registry or native_worker_tool_call'
.venv/bin/python -m compileall -q vramd/worker/turn_registry.py vramd/api/server.py
```

