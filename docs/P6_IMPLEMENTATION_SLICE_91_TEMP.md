# P6 Implementation Slice 91: Reject Tool-call responses as logical-turn completion

**Status:** Validated by user.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Close the Section D gap: the Scheduler must not accept an intermediate Tool-call response as the terminal completion of a native logical model turn.

## Review and change

The existing Scheduler completion handshake already rejected non-terminal Worker statuses such as `waiting_for_tool`, mismatched turn IDs, and responses without a final assistant message. However, it still accepted a malformed response marked `completed` if its assistant message contained a non-empty `tool_calls` collection.

The terminal-response validator now rejects assistant messages that still contain Tool calls. This ensures that a Tool-call round cannot satisfy the Worker's logical-turn completion handshake, even if the response status is incorrectly marked `completed`. The request remains incomplete and `complete()` continues to reject it until the Worker reports a genuine final assistant response.

## Tests

Added a regression test that submits a native turn, attempts to report a `completed` response containing an assistant Tool call, verifies that the Scheduler rejects it, and verifies that the request cannot then be completed.

## User validation

- `tests/test_scheduler_parallel.py -k 'worker_turn or native_turn_completion'`: **5 passed, 23 deselected**.
- `compileall -q vramd/core/scheduler.py`: succeeded (no errors).

No timeout, execution limit, or security behavior was added.
