# WebUI Follow-up Fixes (Temporary Working Notes)

**Branch:** `vmm-sleep-wake`  
**Repository:** `napolonia/betterVRAMd`  
**Status:** Requirements captured; implementation not started.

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

- [ ] Top bar updates when model awake/asleep state changes.
- [ ] Top bar updates queue state from queued to running and through terminal states.
- [ ] Resource Preflight close button remains clickable after model loading.
- [ ] Inspect close button is also verified and remains clickable after model loading.
- [ ] Closing either panel does not affect model lifecycle.
- [ ] A second model can be loaded while the first remains resident but asleep.
- [ ] Loading a second model does not incorrectly unload the first.
- [ ] Only one model can be awake at a time.
- [ ] UI labels/actions distinguish loaded from awake.
- [ ] Relevant automated tests pass; user performs local visual/runtime validation.

