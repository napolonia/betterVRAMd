# P6 Implementation Slice 79: Scheduler-owned logical-turn completion and Sleep decision

**Status:** Implemented and focused user-validated.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Move the queue-based Sleep decision into the Scheduler and ensure a successful native Worker-owned logical turn is recorded as completed before that decision is applied.

## Changes

- Added `InferenceScheduler.should_sleep_model()` as the single queue-policy decision for releasing a model Worker.
- The decision accounts for same-model queued requests, competing models under the configured fair policy, active sibling requests, and a model-turn lease. During pre-terminal cleanup it excludes the request currently completing, while retaining the Worker for any other running same-model request.
- Manager now delegates its idle-model release decision to the Scheduler.
- For successful native logical turns, Manager defers Sleep until after `scheduler.complete()`, then performs the Worker-side Sleep only when the Scheduler requests it.
- Same-model queued work continues on the already-awake Worker without an unnecessary Sleep/Wake cycle.
- Added Scheduler policy tests and a Manager regression test covering two consecutive native logical turns.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py tests/test_manager_parallel_inference.py
.venv/bin/python -m compileall -q vramd/core/scheduler.py vramd/core/manager.py
```

## Boundary

The Scheduler decides whether to Sleep; the model-owning Worker still performs the actual Sleep. This slice does not add timeouts, execution limits, or security behavior. Real native Worker acceptance remains part of the wider architecture validation.


## User validation

Focused user validation completed successfully after the final test-fixture correction:

- `tests/test_scheduler_parallel.py`
- `tests/test_manager_parallel_inference.py`
- Result: **27 passed**.
