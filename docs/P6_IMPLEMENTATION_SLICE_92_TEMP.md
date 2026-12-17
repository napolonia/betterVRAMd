# P6 Implementation Slice 92: Keep native turns active during approval and Tool execution

**Status:** Implemented; focused user validation pending.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Verify the Section D requirement that Scheduler must not report logical-turn completion while approval is pending or a Tool is executing.

## Architecture review

The native Worker `run_model_turn()` call remains synchronous for the entire logical turn. Worker emits Tool-call events while retaining the original turn; it only returns a terminal response after receiving the Tool outcome and continuing inference.

The API stream consumer dispatches the Tool request. For an approval-required action, it registers the exact approval/event identity against the still-live Worker turn and returns without sending a Tool result. Approval resolution later sends the outcome through the registered turn's independent `submit_tool_result` channel. For immediate Tool execution, the API dispatches the action and returns its outcome through the same channel.

The Scheduler's completion handshake accepts only a response with status `completed`, the matching turn ID, and a final assistant message. Thus pending approval and Tool execution cannot satisfy the completion handshake. Slice 91 additionally rejects completed responses that still contain assistant `tool_calls`.

## Test change

Expanded the Scheduler intermediate-state regression test to cover:
- `waiting_for_tool`
- `awaiting_approval`
- `tool_executing`

Each state must leave `worker_turn_completed` false, and Scheduler `complete()` must continue to reject the request.

Existing API coverage in `tests/test_api_server.py` verifies that approval-required Tool calls are registered against the live Worker turn and that resolving approval delivers the result to that same turn. Existing Worker IPC tests verify the original turn remains pending while an independent Tool-result request is exchanged.

## Focused validation

User to run:

```bash
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py -k 'intermediate_or_mismatched_worker_turn_signals or worker_turn_completion'
.venv/bin/python -m pytest -q tests/test_api_server.py -k 'native_worker_tool_call_registers_pending_approval or native_worker_approval_resolution_reports_live_turn_resume'
.venv/bin/python -m compileall -q vramd/core/scheduler.py
```

No timeout, execution limit, or security behavior was added.
