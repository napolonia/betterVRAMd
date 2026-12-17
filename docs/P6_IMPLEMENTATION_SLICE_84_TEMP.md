# P6 Implementation Slice 84: Scheduler post-completion directive

**Status:** Implemented and user-validated.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Move the successful native logical-turn queue inspection and next-action decision into Scheduler. Manager should perform the requested Worker Sleep, not independently decide whether the queue warrants it.

## Changes

- Added `post_completion_action` to completed request snapshots.
- Scheduler `complete()` now inspects queued work after recording native logical-turn completion.
- Scheduler returns `dispatch_next` when queued work can continue without releasing the current Worker.
- Scheduler returns `sleep_then_dispatch` when the queue has work but the current model should be released under the configured model-selection policy.
- Scheduler returns `sleep` when no queued work or active model-turn lease/sibling requires keeping the Worker awake; it returns `keep_awake` when an active sibling or lease still needs it.
- Manager passes the current model-turn lease state into Scheduler completion and performs Worker Sleep only for the Scheduler's `sleep` or `sleep_then_dispatch` directives.
- The API queue consumer already loops back through Scheduler dispatch after a completed request, so `dispatch_next` continues on the same awake Worker without an extra Sleep/Wake cycle.
- Non-native inference and calibration cleanup paths retain their existing behavior.
- Added focused Scheduler and Manager assertions for dispatch, sleep, and keep-awake outcomes.

## Boundary remaining

Scheduler now owns the post-completion queue inspection and next-action directive. Manager still coordinates model preparation/Wake and performs the Worker Sleep operation when instructed. The queue consumer still invokes Scheduler dispatch on its next loop iteration rather than Scheduler calling the execution callback recursively. Worker Sleep/Wake mechanism ownership and end-to-end acceptance remain open.

No timeouts, new limits, or security work were added.

## Focused validation

```bash
{
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py tests/test_manager_parallel_inference.py
.venv/bin/python -m compileall -q vramd/core/scheduler.py vramd/core/manager.py
} | wl-copy
```

User validation passed: **37 tests passed** in the focused Scheduler and Manager suites.
