# P6 Implementation Slice 95: Scheduler-to-Worker inference handoff

**Status:** Validated by user.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Continue Section B by verifying that a native logical model turn starts on the Worker selected by Scheduler dispatch.

## Verified execution path

1. The API queue consumer enters `VRAMDManager.dispatch_next()`.
2. Manager delegates request claiming and dispatch to `InferenceScheduler.dispatch_next()`.
3. Scheduler claims the request and resolves the model-owned `WorkerProcess` through Lifecycle.
4. Scheduler hands the claimed request and selected Worker to Manager's execution callback.
5. Manager performs model admission/preparation. This is necessary because the selected Worker may be newly created and not yet have a loaded model.
6. Manager invokes `run_model_turn()` on that same selected Worker. WorkerProcess wakes its retained model when needed and dispatches the logical turn to its owned backend.

Manager remains responsible for model preparation and application coordination. It does not replace the Worker as the inference executor. The API remains the stream/Tool transport boundary.

## Regression coverage

Expanded `test_scheduler_selected_worker_receives_native_model_turn` to record the exact handoff order:

- `scheduler_select`
- `manager_prepare`
- `worker_start`

The test also confirms the selected Worker receives the request's turn ID and request tag, and the fallback backend is not used for inference.

No runtime behavior change was required.

## Focused validation

Run:

```bash
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py -k 'scheduler_selected_worker_receives_native_model_turn'
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py -k 'resolves_model_worker_before_dispatch_handoff or dispatches_claimed_request_to_registered_execution_owner'
.venv/bin/python -m compileall -q vramd/core/manager.py vramd/core/scheduler.py vramd/worker/process.py
```


## User validation result

- `tests/test_manager_parallel_inference.py -k 'scheduler_selected_worker_receives_native_model_turn'`: **1 passed, 20 deselected**.
- `tests/test_scheduler_parallel.py -k 'resolves_model_worker_before_dispatch_handoff or dispatches_claimed_request_to_registered_execution_owner'`: **2 passed, 26 deselected**.
- `compileall -q vramd/core/manager.py vramd/core/scheduler.py vramd/worker/process.py` completed without errors.

Slice 95 is validated. Section B's Scheduler-to-Worker dispatch handoff item is complete. End-to-end real-model acceptance remains in Section E.
