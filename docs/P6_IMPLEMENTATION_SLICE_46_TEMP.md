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

## Validation

Pending implementation and focused test results.

## Scope guard

No changes to P4 calibration or inference behavior, model-family Tool parsing, authorization policy, approval scope, or plugin sandbox boundaries.
