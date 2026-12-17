# P6 Implementation Slice 87: Scheduler-Owned Sleep for All Normal Inference

**Status:** Implemented and focused user validation passed.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Unify successful normal-inference completion so Scheduler decides whether the model Worker should Sleep or remain awake for queued work, regardless of whether the request uses the native logical-turn protocol.

## Changes

- Scheduler `complete()` now calculates the post-completion action for native and non-native requests.
- Native logical turns still require the Worker's explicit terminal-turn completion signal before Scheduler accepts completion.
- Manager retains the Worker through successful request cleanup and waits for Scheduler completion/queue inspection before requesting Sleep.
- Manager forwards Scheduler's Sleep directive directly to the selected model Worker. Successful normal inference no longer uses the Lifecycle Sleep wrapper.
- Queue continuation remains awake when same-model work is queued under the active drain policy. When policy requires releasing the current model before dispatching queued work, Scheduler returns `sleep_then_dispatch`.
- Calibration, explicit model management, application shutdown, and failure cleanup remain separate lifecycle paths.
- Added Scheduler tests for non-native Sleep and same-model queue continuation, and a Manager test for Worker-executed Scheduler-directed Sleep.

## Ownership after this slice

- **Scheduler:** successful normal-request completion policy and queue inspection.
- **Manager:** request/lifecycle coordination and forwarding the Scheduler's action.
- **Worker:** actual VRAM → RAM Sleep and RAM → VRAM Wake operations.

This does not yet complete autonomous Scheduler dispatch of the next request, failure-path Sleep reconciliation, or the remaining end-to-end acceptance criteria.

## Focused validation

User validation passed: **40 tests passed** across `tests/test_manager_parallel_inference.py` and `tests/test_scheduler_parallel.py`; `compileall` completed without errors.

```bash
{
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py tests/test_manager_parallel_inference.py
.venv/bin/python -m compileall -q vramd/core/scheduler.py vramd/core/manager.py
} | wl-copy
```

No timeouts, new limits, or security changes were added.

## Follow-up: terminal cancellation and interruption

KeyboardInterrupt and explicit cancellation terminalize their Scheduler request before applying the same no-remaining-work Sleep decision. Manager forwards Sleep to the selected Worker only when Scheduler reports no active/queued work or retained model-turn lease. This closes the regression where an interrupted final request left a healthy Worker awake. Focused validation passed: the same **40 tests passed** after the cancellation/interruption follow-up.
