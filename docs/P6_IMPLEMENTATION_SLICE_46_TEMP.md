# P6 Implementation Slice 46 — keep model awake across Tool turns

## Decision

Tool calling is part of one inference turn. The model remains Awake across initial inference, Tool dispatch, approval waits, Tool execution, follow-up inference, and the final assistant answer. Ordinary Tools, including the mock echo fixture, do not trigger Sleep and do not require generic KV-cache or graph teardown.

A separate model-residency hold must protect the model while the scheduler has no active inference request but the trusted Tool continuation is pending. It must not be implemented by falsifying the active-inference count.

A future Tool that genuinely needs Sleep owns that Tool-specific requirement. The generic Tool runtime must not infer Sleep from approval or execution.

## Implementation scope

1. Add a manager-owned, model-scoped awake hold with thread-safe acquire/release semantics.
2. Prevent post-request cleanup and idle-drain/model-switch logic from sleeping or replacing a held model.
3. Acquire the hold before the first Tool-enabled chat inference can finish, avoiding a race with request cleanup.
4. Retain the hold while approval is pending and associate it with the server-owned continuation.
5. Release it on final completion or terminal cancellation/denial/invalidation/expiry, and ensure normal sleep resumes afterward.
6. Keep ordinary non-Tool inference behavior unchanged.
7. Add focused manager, chat-loop, and approval-continuation regression tests.

## Implementation

- Added `VRAMDManager.acquire_model_awake_hold` / `release_model_awake_hold`, with a bounded TTL and independent bookkeeping from active inference requests.
- Post-request cleanup now skips automatic Sleep while the current model has an awake hold and retains the active model identity.
- Idle-drain scheduling also respects the hold, so another model cannot replace the held model during an approval pause.
- The API acquires the hold before submitting the first Tool-enabled inference request. The opaque hold ID is included only in the server-owned continuation snapshot.
- Approval continuation binding carries the hold across the HTTP approval pause. Denial and expired bindings release it; successful continuation claim retains it until the resumed Tool loop reaches a terminal state.
- Releasing a hold wakes the queue workers so the manager can apply its normal idle-sleep policy promptly.
- Added regression tests for manager sleep/model-switch prevention, approval continuation transfer, and hold release on denial/expiry.

## Validation

Implementation is committed directly to the existing `vmm-sleep-wake` branch; see the branch history for the individual commits.

Focused tests have not yet been rerun after the validation corrections below. Suggested command:

```bash
{
.venv/bin/python -m pytest tests/test_manager_parallel_inference.py tests/test_plugin_chat_tool_loop.py tests/test_plugin_chat_continuations.py -q
.venv/bin/python -m pytest tests/test_api_server.py -k 'tool or approval or continuation' -q
} | wl-copy
```

## Scope guard

No changes to P4 calibration or inference behavior, model-family Tool parsing, authorization policy, approval scope, or plugin sandbox boundaries.


## Slice 46 validation corrections — 2026-12-16

The first focused run reported 9 failures / 26 passes in the combined manager, Tool-loop, and continuation tests. The API-focused selection passed 9 tests. The failures exposed three compatibility defects and one lease-expiry edge case:

- Lightweight manager test fixtures can omit runtime-only Tool capability storage. `_refresh_tool_capabilities` now initializes the map lazily before use; production managers continue to initialize it normally.
- Serialized approval requests may expose their identifier as either `request_id` or `id`. Continuation binding now accepts either server-generated field while preserving exact approval/event pairing.
- `_run_chat_tool_loop` now treats the token callback as optional for existing internal callers. The regular streaming chat path still supplies it, preserving follow-up token delivery.
- When an approval continuation is claimed, the API renews the same server-owned awake-hold ID for the saved model before resuming inference. If renewal fails, the continuation is rejected rather than resuming without residency protection.

These fixes are committed; validation remains pending until the focused suites are rerun in the user's WSL environment.


## Follow-up validation note — 2026-12-16

The awake-hold regression test used a backend fixture whose first generation waits on a two-thread barrier. This test intentionally runs one request before pausing for a Tool result, so it now releases the fixture's generation event before executing. The real runtime failure reported after the mock echo Tool completed still needs one diagnostic reproduction: the Tool follow-up now logs whether the model returned empty text, a finish reason, or another Tool call, including token counts. This distinguishes a model/template response issue from an SSE delivery issue without logging prompt or Tool-result contents.
