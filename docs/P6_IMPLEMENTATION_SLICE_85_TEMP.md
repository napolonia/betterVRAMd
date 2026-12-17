# P6 Implementation Slice 85: Worker-Owned Wake at Turn Dispatch

**Status:** Implemented and user-validated.  
**Branch:** `vmm-sleep-wake`

## Scope

Make the model-owning `WorkerProcess` responsible for restoring its own retained sleeping state before it accepts a logical model turn. Preserve Scheduler queue and post-completion decisions from Slice 84.

## Implementation

- `WorkerProcess.run_model_turn()` now calls its own `wake_model()` when the Worker is running but asleep, then dispatches the logical turn through its owned backend.
- An already-awake Worker proceeds directly to dispatch.
- The existing WorkerProcess Sleep and Wake methods continue to own the native IPC commands and worker-state transitions.
- Lifecycle model admission, load/rebuild decisions, and recovery remain unchanged.
- Scheduler remains the sole owner of the post-completion Sleep/continue decision. Manager continues forwarding the selected action through the lifecycle cleanup path.

## Focused tests

Added to `tests/test_worker_turn_dispatch.py`:

- A sleeping Worker wakes before its logical turn is dispatched.
- An already-awake Worker does not receive an unnecessary Wake.

## User validation

Passed: **5 tests** in `tests/test_worker_turn_dispatch.py`, **65 tests** in the focused Sleep/Wake lifecycle selection, and `compileall` completed without errors. The commands used were:

```bash
{
.venv/bin/python -m pytest -q tests/test_worker_turn_dispatch.py
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py -k 'worker_process or wake or sleep'
.venv/bin/python -m compileall -q vramd/worker/process.py
} | wl-copy
```

No timeout, security, or additional limit behavior was introduced.