# P6 Implementation Slice 39: WebUI Model State and Unload Reliability

**Status:** Planned  
**Branch:** `vmm-sleep-wake`  
**Scope:** Model state visibility and unload controls in the WebUI, including behaviour with application debug logging enabled.

## Problem statement

During model-driven Tool integration testing with application debug logging enabled, the user observed that:

- The topbar did not appear to update model state.
- Model state icons did not update in either **Model → Manage → List** or the **Chat → Models** list.
- The WebUI unload action did not successfully unload the active worker.
- Ctrl+C in the API terminal still shut the worker down safely.

The successful terminal shutdown is evidence that the application shutdown cleanup path can stop the worker. It does **not** establish that the WebUI unload endpoint or its client-side state refresh is working.

Treat these as related symptoms to investigate, not as a confirmed single root cause. Do not assume debug logging itself is responsible until reproduced and traced.

## Goals

1. Make model residency state in the topbar update reliably.
2. Keep the model status icons consistent in both model lists.
3. Make the WebUI unload action reliably request and complete the intended worker unload.
4. Ensure debug logging does not make these operations appear frozen or prevent them from completing.
5. Preserve the existing worker lifecycle and safe shutdown behaviour.

## Out of scope

- Changes to VMM sleep/wake implementation or worker shutdown semantics.
- Changes to model admission, scheduling, or queue policy.
- Changes to plugin/Tool integration, model Tool-call policy, or chat templates.
- A redesign of the model list or topbar.
- Treating Ctrl+C/API shutdown as a substitute for a working WebUI unload action.

## Investigation plan

### 1. Reproduce and capture the symptoms

Run the same sequence with debug disabled and enabled:

1. Start the API and open the WebUI.
2. Load a model and confirm the worker is awake.
3. Observe the topbar and both model lists.
4. Attempt to unload the model using the WebUI.
5. Record whether the UI changes, whether an API request is sent, and whether the worker actually changes state.
6. Repeat with debug logging enabled.

Capture browser console errors and the API log around the unload attempt. Do not include rendered prompts or private chat contents in shared diagnostic output.

### 2. Trace the unload action end to end

Inspect and verify:

- The unload button's event handler and selected model identity.
- The exact HTTP method, endpoint, payload, and response handling.
- Whether the request reaches the API.
- API validation and lifecycle/scheduler path for the requested model.
- Whether the operation is rejected, blocked, delayed, or completed.
- Whether the client disables/re-enables the button and reports failures.
- Whether a successful unload is followed by a state refresh.

Do not change lifecycle behaviour merely to make the UI appear responsive. Preserve safe handling of active inference, queued work, retained workers, and cleanup-required states.

### 3. Trace model-state refresh paths

The current frontend has separate refresh paths:

- `refreshTopbar()` polls status, queue, and conversation activity.
- `performRefresh()` refreshes the full operational snapshot, including models.
- The full model snapshot is passed to `renderModels()` and `renderRegisteredModels()`.
- Topbar status updates call `renderStatus()` and `updateModelResidencyIndicators()`.

Investigate:

- Poll intervals and whether refresh-in-progress guards can suppress later polls.
- Requests that remain pending or time out, especially status requests during model lifecycle operations.
- Whether debug logging changes request latency enough to expose a race or overlapping-refresh issue.
- Whether one failed endpoint prevents unrelated UI regions from updating.
- Whether the topbar and both lists derive residency from the same authoritative fields.
- Whether stale asynchronous responses can overwrite newer model state.
- Whether the Chat model list has an independent refresh path or relies on cached model data.

Avoid speculative timeout increases or removing concurrency guards without evidence. If one endpoint stalls, keep independent state surfaces updating where possible.

### 4. Correct the smallest confirmed causes

Implement targeted fixes only after the failing path is identified. Prefer:

- Reliable completion/cleanup of refresh-in-progress guards.
- Independent handling of status, queue, and activity refresh failures.
- Consistent derivation of model residency indicators from authoritative status/model snapshots.
- Explicit error feedback for failed unload requests.
- A post-operation refresh that confirms the resulting worker state.

Do not report unload success until the API confirms the operation. Do not optimistically mark a model unloaded.

## Acceptance criteria

- [ ] With debug disabled, the topbar and both model lists reflect model load, awake, sleep, and unload transitions.
- [ ] With debug enabled, the same state transitions remain visible and responsive.
- [ ] A WebUI unload request reaches the API with the correct model identity.
- [ ] Successful unload is reflected in the topbar and both model lists without a page reload.
- [ ] Failed or rejected unload displays a useful error and does not falsely mark the worker unloaded.
- [ ] A slow or failed status/queue/activity request does not indefinitely block unrelated state updates.
- [ ] Refresh guards always clear after success, failure, timeout, or cancellation.
- [ ] Active inference and queued-work safety rules remain intact.
- [ ] API Ctrl+C shutdown continues to clean up workers safely.

## Focused validation

After implementation, validate only the affected paths first:

1. Frontend syntax check.
2. Focused WebUI tests for model refresh, status indicators, and unload controls.
3. Focused API/lifecycle tests for the unload route and its active/queued-work safeguards.
4. Manual browser check with debug disabled.
5. Repeat the same manual check with debug enabled.
6. Confirm the topbar, **Model → Manage → List**, and **Chat → Models** all agree after each transition.

Do not run the full project suite unless a targeted change warrants broader regression coverage.

## Diagnostic note

Application debug logging can include rendered prompts and other conversation content. Disable debug logging after the investigation is complete, and avoid sharing prompt-bearing logs when only lifecycle/request diagnostics are needed.

## Completion record

Record the confirmed root cause(s), changed files, focused test results, and manual checks here when the slice is implemented. Keep this slice open until both debug-on and debug-off behaviour are validated.
