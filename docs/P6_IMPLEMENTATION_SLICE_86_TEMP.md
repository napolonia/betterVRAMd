# P6 Implementation Slice 86: Scheduler-Directed Sleep at Worker

**Status:** Implemented and user-validated.  
**Branch:** `vmm-sleep-wake`

## Scope

Make the Scheduler's post-completion Sleep directive execute at the selected model Worker. Keep queue policy in Scheduler and keep LifecycleController's non-native and model-management responsibilities intact.

## Implementation

- After Scheduler completion returns `sleep` or `sleep_then_dispatch`, Manager resolves/uses the selected model Worker and forwards the instruction by calling `WorkerProcess.sleep_model()`.
- The native logical-turn completion path no longer routes Scheduler-directed Sleep through `LifecycleController.sleep_model()`.
- The Worker remains responsible for the actual CPU/GPU Sleep operation, backend IPC, and Worker state transition.
- LifecycleController's wrapper remains for explicit model-management, non-native inference, calibration, and recovery paths.
- Scheduler's queue inspection and action selection are unchanged.

## Focused tests

Updated `tests/test_manager_parallel_inference.py`:

- The standard native-turn path resolves the model Worker and verifies its Sleep operation is called when Scheduler selects Sleep.
- The Scheduler-selected Worker test verifies the exact selected Worker receives the Sleep instruction.
- The LifecycleController test double retains its wrapper for non-native paths, ensuring those paths remain unchanged.

## User validation

Passed: `tests/test_manager_parallel_inference.py` **14 passed**. Suggested additional targeted verification (if not already run):

```bash
{
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py tests/test_worker_turn_dispatch.py
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py
.venv/bin/python -m compileall -q vramd/core/manager.py vramd/worker/process.py
} | wl-copy
```

No new timeout, security, or resource-limit behavior was introduced.
