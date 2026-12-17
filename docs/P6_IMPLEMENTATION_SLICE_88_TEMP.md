# P6 Implementation Slice 88: Failure and Cancellation Cleanup After Drain

**Status:** Implemented and focused user validation passed.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Correct the inference failure cleanup path so a failure in one request does not Sleep or tear down a Worker while sibling requests are still running. Once the active batch drains, leave a healthy retained Worker asleep. Use existing teardown/recovery when the Worker is unhealthy or cannot Sleep.

## Changes

- Added `InferenceScheduler.should_sleep_after_failure()`. It permits failure-path Sleep only when no same-model request remains RUNNING and no model-turn lease remains. Queued work does not keep a failed batch awake; a later dispatch can Wake the retained Worker.
- Deferred failure teardown until after the request has been terminalized in Scheduler.
- The final request in the active batch evaluates the failure cleanup decision. This works whether the final request itself failed, was cancelled, or completed after a sibling failure.
- Manager checks Worker running/quarantine state and backend readiness before Sleep.
- A healthy Worker receives `worker.sleep_model()` directly. An unhealthy/unverifiable Worker, or a Worker whose Sleep operation fails, uses the existing `LifecycleController.abort_model()` teardown path. Calibration retains its separate existing cleanup behavior.
- Failure cleanup clears Manager's active-inference tracking so queued work can be dispatched later.
- Added tests for healthy failure Sleep, unhealthy teardown, Sleep-failure fallback, sibling drain ordering, Scheduler queue/sibling decisions, and model-turn lease retention.

## Ownership

- **Scheduler:** decides whether a failed batch has fully drained and may Sleep.
- **Manager:** waits for terminal request state, checks Worker health, and forwards Sleep or invokes existing recovery.
- **Worker:** performs actual Sleep.
- **Lifecycle:** existing teardown/recovery only when the Worker is unhealthy or Sleep fails.

No new timeouts, limits, or security work were added.

## Focused validation

User validation passed: **46 tests passed** across `tests/test_manager_parallel_inference.py` and `tests/test_scheduler_parallel.py`; `compileall` completed without errors.

```bash
{
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py tests/test_scheduler_parallel.py
.venv/bin/python -m compileall -q vramd/core/manager.py vramd/core/scheduler.py
} | wl-copy
```
