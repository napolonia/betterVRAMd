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

Implementation commits: `647d22a`, `03c4486`, `8e9d2bb`, `d39365a`, `51d092f`, `7db7b80`, `1aee1f6`, `9cd9c29`, `7870ccd`, `06ff5db`.

Focused tests are added but have not yet been run in the user's WSL environment. Suggested command:

```bash
{
.venv/bin/python -m pytest tests/test_manager_parallel_inference.py tests/test_plugin_chat_tool_loop.py tests/test_plugin_chat_continuations.py -q
.venv/bin/python -m pytest tests/test_api_server.py -k 'tool or approval or continuation' -q
} | wl-copy
```

## Scope guard

No changes to P4 calibration or inference behavior, model-family Tool parsing, authorization policy, approval scope, or plugin sandbox boundaries.
