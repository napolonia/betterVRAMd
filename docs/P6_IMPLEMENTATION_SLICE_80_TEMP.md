# P6 Implementation Slice 80: Worker Turn Dispatch Boundary

## Scope

Introduce an explicit logical-turn dispatch surface on the model-owned `WorkerProcess`, and route Manager's native Worker-turn operations through that owner.

## Changes

- `WorkerProcess.run_model_turn()` forwards a complete logical-turn request to its owned backend after confirming the Worker is active and ready.
- `WorkerProcess.submit_tool_result()` delivers Toolbox outcomes through the same owned Worker and backend.
- Manager's native-turn path uses the model's `WorkerProcess` as its dispatch surface when the lifecycle exposes it. Compatibility fallback remains for test doubles and legacy lifecycle implementations.
- Added focused tests for turn dispatch, Tool-result delivery, and inactive-Worker rejection.

## Validation

Awaiting user-run focused tests.

```bash
.venv/bin/python -m pytest -q tests/test_worker_turn_dispatch.py tests/test_manager_parallel_inference.py
.venv/bin/python -m compileall -q vramd/worker/process.py vramd/core/manager.py
```

## Remaining architecture work

This slice does not complete Scheduler-owned dispatch. The API queue thread still calls `Manager.execute_next()`, which claims Scheduler work and coordinates the request lifecycle. The next slice must move request selection/dispatch ownership to the Scheduler without changing the agreed Worker-owned logical-turn and Toolbox continuation behavior.
