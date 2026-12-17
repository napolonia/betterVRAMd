# P6 Implementation Slice 93: Prevent intermediate Worker Sleep

**Status:** Implemented; focused user validation pending.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Verify that no independent Sleep path releases a Worker while a logical inference turn is still active.

## Review

Reviewed the Manager, Scheduler, Lifecycle, Worker, and API Sleep call sites.

- Successful inference Sleep is selected by Scheduler completion directives.
- The API's legacy Tool-turn lease keeps a paused continuation awake. Releasing it asks Scheduler for a decision, and Scheduler refuses Sleep while any same-model request remains RUNNING.
- The idle-drain path runs only after Scheduler has no request to dispatch and no active inference remains.
- Failure cleanup first terminalizes the failed request and waits for running siblings to drain before asking Scheduler whether a healthy Worker may Sleep.
- Calibration, explicit user-requested Sleep, startup retention, and application shutdown are separate lifecycle operations, not intermediate inference-turn cleanup.
- Lifecycle model switching Sleeps the previous Worker as part of preparing the Scheduler-selected next model; it does not independently end a still-running request.

## Regression test

Added `test_releasing_tool_turn_lease_cannot_sleep_worker_while_request_is_running`. It holds inference inside the backend, releases the application-owned Tool-turn lease, and verifies that the Scheduler's RUNNING request keeps the Worker awake. Once inference completes, normal Scheduler completion selects Sleep.

## Focused validation

User to run:

```bash
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py -k 'releasing_tool_turn_lease or model_turn_lease'
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py -k 'approval_pauses_then_resumes or denied_approval'
.venv/bin/python -m compileall -q vramd/core/manager.py
```

No new timeout, execution limit, or security behavior was added.
