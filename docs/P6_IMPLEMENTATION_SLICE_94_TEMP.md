# P6 Implementation Slice 94: Scheduler-owned Sleep for normal inference

**Status:** Validated by user.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Scope

Verify normal inference Sleep decisions for both non-native requests and native Worker logical turns.

## Review

Scheduler completion already applies its queue/Sleep policy to every completed request, not only native turns. Native turns additionally require the Worker terminal-completion handshake. Existing coverage verifies:
- Native Manager turns remain awake when same-model work is queued, then Sleep after the final turn.
- Scheduler returns `dispatch_next` for queued same-model native and non-native requests.
- Scheduler returns `sleep` when the queue is empty.
- Parallel non-native requests do not Sleep while same-model siblings remain active.

## Regression coverage added

Added `test_non_native_worker_stays_awake_for_queued_same_model_request` at the Manager boundary. It submits two ordinary inference requests for the same model, confirms the first completion receives `dispatch_next` and does not Sleep the Worker, then confirms the second completion receives `sleep` and the Worker Sleeps.

No runtime behavior change was needed: the existing Manager already follows Scheduler's `post_completion_action` for both request types.

## Focused validation

Run:

```bash
.venv/bin/python -m pytest -q tests/test_manager_parallel_inference.py -k 'non_native_worker_stays_awake or native_logical_turn_sleeps_only_after_scheduler_completion_decision or runs_same_model_requests_concurrently'
.venv/bin/python -m pytest -q tests/test_scheduler_parallel.py -k 'completion_selects_sleep_or_keep_awake or keeps_non_native_worker_awake or selects_post_completion_sleep'
.venv/bin/python -m compileall -q vramd/core/manager.py vramd/core/scheduler.py
```


## User validation result

- `tests/test_manager_parallel_inference.py` focused selection: **3 passed, 18 deselected**.
- `tests/test_scheduler_parallel.py` focused selection: **3 passed, 25 deselected**.
- `compileall -q vramd/core/manager.py vramd/core/scheduler.py` completed without errors.

Slice 94 is validated. No runtime change was required; Manager correctly follows Scheduler's post-completion directive for native and non-native inference.
