# WebUI Follow-up Fixes (Temporary Working Notes)

**Branch:** `vmm-sleep-wake`  
**Repository:** `napolonia/betterVRAMd`  
**Status:** The original follow-up fixes and the later New Chat model-selection fix have passed focused local automated validation. The user confirmed JavaScript syntax checks, **5/5** model-selection tests, and **97/97** focused Python regression tests. Live browser validation continues for queue/concurrency behavior; current blockers are recorded in `docs/WEBUI_FOLLOWUP_ISSUES_TEMP.md`.

This file is a temporary handoff/checkpoint so the WebUI follow-up work can resume without losing the agreed behavior. Remove or reconcile it into the permanent project documentation once the fixes are implemented.

## Scope

Three WebUI issues were reported after the recent CLI and WebUI redesign.

### 1. Top-bar runtime status does not stay current

The top bar is not updating when runtime state changes. It must reflect live backend state, including:

- Model transitions to asleep and awake.
- Model loading / completion of loading, where relevant to the displayed status.
- Queue items transitioning between **queued** and **running**.
- Request completion, failure, and cancellation.

Inspect the existing status/event/polling mechanism first. Keep the top bar synchronized with authoritative backend state; do not introduce a competing or UI-only lifecycle state.

### 2. Inspect / Resource Preflight overlay cannot be closed

In **Models → Manage**, opening **Estimate** creates the resource preflight table. After loading a model, its close button can no longer be clicked.

The user has only reproduced this with Resource Preflight. They expect **Inspect** may have the same issue, so investigate both panels/overlays and fix the shared cause if they share the same component or interaction layer.

Expected behavior:

- Estimate / Resource Preflight opens normally.
- Inspect opens normally.
- Close remains clickable regardless of whether a model is registered, loaded, awake, or asleep.
- Loading a model must not disable, cover, or intercept pointer input intended for the close control.
- Closing either panel must not cancel or alter model loading/runtime state.

Potential areas to inspect (hypotheses, not conclusions): stacking contexts / z-index, overlay hit-testing, pointer-events, modal/backdrop layers, and component state/rendering after model load. Confirm the actual cause before changing CSS or component structure.

### 3. Correct model actions: multiple loaded models, at most one awake

The intended architecture is **one model awake at a time**, not **one model loaded at a time**. The backend already supports multiple loaded/resident models while keeping them asleep; this behavior has previously been tested.

Expected state combinations:

| Model A | Model B | Valid? |
|---|---|---|
| Loaded + awake | Registered / not loaded | Yes |
| Loaded + asleep | Loaded + asleep | Yes |
| Loaded + awake | Loaded + asleep | Yes |
| Loaded + asleep | Loaded + awake | Yes |
| Loaded + awake | Loaded + awake | No |

UI behavior:

- A model's Load action must be determined by that model's own loaded/residency state, not merely by the existence of another loaded model.
- If Model A is loaded but asleep, Model B's action should still be **Load** (or equivalent), not a misleading **Change to this model** action that implies A must be unloaded/replaced.
- Loading Model B must not evict/unload Model A merely because A is resident.
- Waking a different model should follow the backend's one-awake-model policy: at most one model awake at any moment, with the previous awake model sleeping as appropriate.
- Keep registration, loading/residency, and awake/asleep as distinct concepts in the UI.
- Do not regress or redesign the backend lifecycle to accommodate an incorrect UI assumption.

## Implementation approach

1. Trace the existing WebUI status refresh and its backend data source; correct stale top-bar state.
2. Trace the Estimate/Resource Preflight and Inspect overlays, including behavior after a model load; fix the shared interaction issue if confirmed.
3. Trace model-row action labels and handlers. Base them on each model's actual state and the one-awake constraint, not a one-loaded-model constraint.
4. Add or adjust focused regression tests where practical, especially for model action selection/state mapping and shared panel behavior.
5. Review the changes against existing backend lifecycle semantics and project docs.

## Workflow constraints / decisions

- Work on the existing `vmm-sleep-wake` branch.
- Use GitHub only for repository work in this workflow. The user will handle their local PC and visual/runtime testing.
- Do not use Desktop Commander or access the user's PC.
- Do not assume visual testing has been performed. Ask the user to validate the WebUI look and feel and interactive behavior locally after implementation.
- Avoid unrelated redesign or backend changes.
- The user prefers explicit, focused checkpoints and commands/instructions when local testing is needed.

## Acceptance checklist

- [x] Top bar displays awake/asleep state from per-worker status on the full operational refresh.
- [x] Top bar queue counts refresh independently through `/v1/queue`, so synchronous inference cannot block the queue poll.
- [x] Resource Preflight close remains enabled during model operations.
- [x] Inspect uses the same details panel and close-button fix.
- [x] Closing either panel is handled as presentation-only, even during model operations.
- [x] A registered model can show Load while another retained worker is asleep.
- [x] Loading a second model does not introduce a UI-side unload; backend lifecycle behavior is unchanged.
- [x] Sleeping resident models show **Awake**, independently of `active_model` selection.
- [x] Awake retained GPU models show **Sleep**; CPU-only models show **Unload** because the backend cannot retain them asleep.
- [x] UI distinguishes loaded/resident from awake state.
- [x] User confirmed Resource Preflight can now be closed after a model is loaded.
- [x] Focused manual-Sleep API and WebUI action regression tests are covered by the full suite (929 passed, including these tests).
- [ ] User performs local visual/runtime validation of Sleep/Awake behaviour with a model running.

### Additional live browser finding (2026-12-10)

- After unloading one of two retained models, the user observed that New Chat did not select the model that remained loaded. The WebUI had preserved the previous registered model selection instead of resolving the current resident worker.
- Fixed in `vramd/web/app.js` with the shared `model-selection.js` helper. New Chat now prefers an awake worker, then the active retained worker, then another retained worker, and finally the registered default. The helper is covered by `tests/test_model_selection.js`.
- Local validation of this latest change passed: `node --check vramd/web/app.js`, `node --check vramd/web/model-selection.js`, `node --test tests/test_model_selection.js` (**5/5**), and focused Python tests for manager lifecycle, scheduler parallelism, and conversation persistence (**97/97**).
- In subsequent live browser testing, two same-model inferences ran simultaneously at configured capacity 2. Queueing beyond capacity and submitting/switching chats during model wake-up remain blocked/unverified. The user also observed that selecting a chat moves it to the top of Current chats; the desired behavior is stable list order. These follow-up issues and the planned app-style confirmation dialog are tracked in `docs/WEBUI_FOLLOWUP_ISSUES_TEMP.md`.

## Implementation notes

- `vramd/web/app.js`: added `getAwakeModelName()`, using per-worker `running` / `sleeping` flags instead of treating `status.active_model` as proof that a model is awake. The backend can retain `active_model` as a selected worker while it sleeps; that was the reason the old UI incorrectly offered **Switch to this** for a new model.
- `vramd/web/app.js`: added a lightweight two-second `/v1/queue` poll. It does not wait for `/v1/status`, because synchronous inference holds the manager operation lock; the full operational refresh remains at five seconds.
- `vramd/web/app.js`: model-row action disabling is now scoped to the model table. Details-panel Close controls are not disabled and can close while a model action is in progress.
- `vramd/web/app.js`: the Manage row action now toggles between **Sleep** for an awake retained GPU worker and **Awake** for a sleeping worker. CPU-only workers expose **Unload**, since they cannot use retained CUDA sleep.
- `vramd/api/server.py` and `vramd/core/manager.py`: added `POST /v1/models/sleep`, routed through the manager operation lock to the existing lifecycle sleep implementation. The underlying lifecycle policy was not changed; if sleep cannot be retained, its existing fallback unload behavior is reported to the UI.
- `tests/test_api_server.py`: added API coverage for the sleep endpoint and static regression assertions for the new row actions, alongside the existing status/queue and close-button checks.
- The full suite subsequently passed **929 tests** in 114.06 seconds. This includes the manual-Sleep endpoint tests and WebUI action assertions, so the automated-test checkpoint is complete. Browser/runtime behaviour remains pending because loading a model previously froze the user's PC; the user will perform this acceptance when the environment is ready.

