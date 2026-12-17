# P6 Implementation Slice 89: Explicit WebUI/API Sleep and Wake ownership

## Goal

Verify explicit WebUI/API model Sleep and Wake are coordinated by Manager and executed by the model-owning Worker, independently of automatic Scheduler decisions.

## Findings

- Explicit Sleep enters VRAMDManager.sleep_model(), which resolves the registered model and delegates to LifecycleController's explicit Sleep/recovery service. Lifecycle resolves the model-owning Worker and invokes WorkerProcess.sleep_model().
- Explicit Wake enters the existing model-load endpoint and VRAMDManager.load_model(). Manager coordinates model resolution, active-model switching, resource budgeting, and Lifecycle model admission. Lifecycle reuses a compatible retained Worker and invokes WorkerProcess.wake_model(); otherwise it follows the existing load/recovery path.
- The API server does not call Worker operations directly.
- Explicit model-management actions do not consult Scheduler queue policy. Scheduler remains responsible for automatic inference dispatch and post-completion Sleep decisions.
- Lifecycle remains Manager's implementation service for explicit management, admission, and recovery. No duplicate direct Worker path was introduced.

## Changes

- Added Manager tests for explicit Sleep delegation and explicit Wake/model admission.
- Tests assert neither explicit action consults Scheduler policy.
- Existing API endpoint tests cover WebUI/API routing.
- Existing Lifecycle/Worker tests cover actual Worker Sleep/Wake operations and recovery.
- Updated Section D checklist in the architecture addendum.

## Ownership

- **WebUI/API:** submits the explicit model action.
- **Manager:** coordinates the explicit action and model admission.
- **Lifecycle:** resolves the model Worker and retains existing admission/recovery behavior.
- **Worker:** performs the actual Sleep/Wake operation.
- **Scheduler:** makes automatic inference queue and post-completion decisions only.

## Focused validation

User validation pending.

```bash
{
.venv/bin/python -m pytest -q tests/test_manager_module_lifecycle.py -k 'explicit_manager_sleep or explicit_manager_wake'
.venv/bin/python -m pytest -q tests/test_api_server.py -k 'model_sleep_endpoint or model_load_endpoint'
.venv/bin/python -m pytest -q tests/test_sleep_wake_lifecycle.py -k 'explicit_sleep or sleep_success_retains_worker or worker_sleep_transitions or worker_wake_transitions or prepare_same_retained_model_wakes_worker'
.venv/bin/python -m compileall -q vramd/core/manager.py vramd/core/lifecycle.py vramd/api/server.py
} | wl-copy
```
