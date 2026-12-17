# P6 Implementation Slice 81: Scheduler dispatch handoff

**Status:** Implemented and focused user-validated.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Move queued request selection and the dispatch handoff behind an explicit Scheduler-owned entry point. The API queue consumer should no longer directly call `Manager.execute_next()` for production Manager instances.

## Changes

- Added `InferenceScheduler.dispatch_next()`. It claims a request using the Scheduler's existing model-selection and queue policy, then invokes the execution callback with the already-claimed RUNNING request.
- Added `VRAMdManager.dispatch_next()` as the application entry point. Manager supplies the model-specific execution callback; the existing execution path now accepts a Scheduler-claimed request and does not claim it again.
- Updated the API queue consumer to use `Manager.dispatch_next()`. A compatibility fallback remains for lightweight manager doubles and older integrations.
- Added focused tests for the Scheduler callback contract and Manager dispatch handoff.
- Updated the architecture addendum and marked only the Manager-to-Scheduler submission item complete.

## Important remaining boundary

This is the first dispatch handoff, not completion of Section D. Manager still prepares the model and resolves the model-owned Worker before invoking its native turn. The Scheduler does not yet select/hold the Worker directly, receive a direct Worker logical-turn completion signal, or own the complete completion → inspect queue → dispatch next / request Sleep lifecycle. Those remain unfinished.

No timeouts, new limits, or security work were added.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py tests/test_manager_parallel_inference.py
.venv/bin/python -m pytest -q tests/test_api_server.py -k 'queue_worker or queued_chat'
.venv/bin/python -m compileall -q vramd/core/scheduler.py vramd/core/manager.py vramd/api/server.py
```

User validation: Scheduler and Manager focused tests passed (29 passed). The API queue-worker tests then exposed a compatibility issue: the fallback passed Worker-turn-only callbacks to legacy `execute_next()` implementations. The fallback was corrected to preserve the legacy callback signature, and both API regression tests passed (2 passed). Total focused validation: 31 passed.
