# P6 Implementation Slice 83: Worker logical-turn completion signal

**Status:** Implemented and user-validated.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Give Scheduler an explicit, correlated terminal signal from the model-owning Worker. Scheduler must not treat an intermediate inference round or Tool wait as completion of the logical model turn.

## Changes

- Added `worker_turn_completed` state to scheduled requests.
- Added `InferenceScheduler.report_worker_turn_completed()`. It accepts only a terminal `completed` response for the request's exact turn ID and requires a final assistant message.
- Native model-turn completion is now rejected by `InferenceScheduler.complete()` until that Worker completion report has been recorded.
- Manager forwards the final response returned by the selected model Worker to Scheduler after validating the final assistant message.
- Added Scheduler tests proving that completion is required, intermediate states are rejected, and turn-ID mismatches are rejected.
- Extended the Manager native-turn test to assert the Scheduler completion signal was recorded.
- Non-native inference completion is unchanged.

## Boundary remaining

This establishes the Worker → Manager → Scheduler completion signal and enforces it at Scheduler completion. Manager still records terminal request state, performs the current post-completion queue/Sleep decision flow, and executes Sleep. Scheduler does not yet autonomously inspect the queue and dispatch the next request or request Worker Sleep. Those remain open.

No timeouts, new limits, or security work were added.

## Focused validation

```bash
{
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py tests/test_manager_parallel_inference.py
.venv/bin/python -m compileall -q vramd/core/scheduler.py vramd/core/manager.py
} | wl-copy
```

User validation passed: **34 tests passed** in the focused Scheduler and Manager suites.
