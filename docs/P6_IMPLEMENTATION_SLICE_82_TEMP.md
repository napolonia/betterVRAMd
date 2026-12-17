# P6 Implementation Slice 82: Scheduler-selected model Worker

**Status:** Implemented and user-validated.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Move model Worker selection into the Scheduler dispatch operation. The Scheduler selects and claims the queued request, resolves the Worker belonging to that request's model, and passes both to the execution handoff.

## Changes

- Added an optional Scheduler Worker resolver to `InferenceScheduler.dispatch_next()`. When configured, the Scheduler resolves the target model's Worker and supplies it with the claimed request to the dispatcher.
- Added `LifecycleController.get_worker_for_model()` as the public Worker lookup used by Scheduler dispatch.
- Updated `VRAMDManager.dispatch_next()` to provide the lifecycle Worker resolver and pass the Scheduler-selected Worker into the existing execution path.
- Updated native model-turn dispatch to use the Worker selected by Scheduler, rather than independently looking it up during execution. The lifecycle still performs model preparation and Wake; the selected Worker remains the owner of the native model turn.
- Added claim rollback when a dispatch callback declines handoff or raises before the request is terminalized. The request returns to QUEUED rather than being stranded RUNNING.
- Added focused tests for Scheduler Worker resolution, declined-handoff rollback, and native-turn dispatch through the selected Worker.

## Boundary remaining

This slice makes Worker selection part of Scheduler dispatch, but Manager still owns model preparation, Wake coordination, request accounting, and the synchronous execution callback. Scheduler does not yet receive a direct Worker logical-turn completion notification or itself run the complete completion → inspect queue → dispatch next / request Sleep lifecycle. Those remain open.

No timeouts, new limits, or security work were added.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py tests/test_manager_parallel_inference.py
.venv/bin/python -m compileall -q vramd/core/scheduler.py vramd/core/manager.py vramd/core/lifecycle.py
```

User validation passed: **32 tests passed** in the focused Scheduler and Manager suites.
