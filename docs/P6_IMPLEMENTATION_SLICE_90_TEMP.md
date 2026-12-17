# P6 Implementation Slice 90: Sleep retained Workers on orderly exit

**Status:** Validated by user.  
**Branch:** `vmm-sleep-wake`

## Scope

Complete Section D's application-exit Sleep requirement using the existing `sleep_before_unload` setting. Do not add a new setting.

## Implementation

- Lifecycle shutdown now uses a shutdown-specific Sleep helper when `sleep_before_unload` is enabled.
- Every healthy, awake retained Worker is asked to Sleep before WorkerPool teardown, including CPU-only and GPU-backed models.
- Workers already asleep, stopped, or quarantined are not sent a Sleep command; shutdown continues through the existing WorkerPool teardown path.
- If a healthy Worker's Sleep operation fails, shutdown stops before tearing down the pool, preserving the existing retryable cleanup behavior.
- When `sleep_before_unload` is disabled, shutdown does not issue Sleep and retains the existing teardown behavior.
- The existing unload helper remains unchanged, so this does not alter ordinary explicit unload behavior.

## Focused tests

Added tests for enabled shutdown across CPU/GPU, already-asleep, quarantined, and stopped Workers, plus disabled-setting behavior.

Run:

```bash
{
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py -k 'shutdown_sleeps_every_healthy_retained_worker or shutdown_preserves_configured_behavior'
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py
.venv/bin/python -m compileall -q vramd/core/lifecycle.py
} | wl-copy
```

## Validation result

User ran the focused shutdown tests: **2 passed**. The complete `tests/test_sleep_wake_lifecycle.py` suite passed: **67 passed**. The user also ran `compileall` successfully. Section D's orderly-exit checklist item is complete.
