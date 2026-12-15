# betterVRAMd P6 Implementation Slice 35: Approval-Gated Tool Continuation

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 34 Iterative Chat Tool Loop

## Goal

Turn the existing approval response into a complete, explicit user decision for the exact pending Tool action. When a user chooses Allow once or Remember, betterVRAMd must bind that decision to the approval request and its durable `awaiting_approval` Tool event, revalidate current availability and authorization, and execute the exact stored action once. Denial must close the pending event without executing it.

This slice completes the action-level approval gate. Resuming the model's multi-round conversation after the action, and rendering the approval/activity UI, remain separate slices.

## Scope

1. Add an application-owned approval decision/continuation API that accepts the approval request identity and durable Tool event identity. The client cannot supply plugin/component/action identities or action arguments.
2. Resolve the conversation, event, plugin/component/action, and arguments exclusively from the persistent Tool event and trusted conversation record.
3. Before consuming an approval request, verify that it matches the event's exact action and chat scope. A request for another action or conversation must not authorize or remember this event.
4. Support explicit decisions:
   - **Allow once:** consume the one-time approval and execute the exact event action once.
   - **Remember:** persist the existing scoped permission-fingerprint approval, then execute this exact pending action once.
   - **Deny:** consume/reject the pending approval and transition its Tool event to `cancelled`; never invoke the runtime.
5. Recheck Tool availability immediately before execution. Disabled, uninstalled, changed, or otherwise unavailable actions fail closed and must not reach the runtime.
6. Reuse `BetterVRAMdAPI.invoke_plugin_action` with the original event ID, stored arguments, trusted chat context, and one-time token where applicable. This preserves the durable lifecycle and prevents duplicate event creation.
7. Make decisions single-use and idempotency-safe. Repeated, expired, mismatched, or already-resolved requests return a stable conflict/not-found response and never invoke twice.
8. Return a bounded safe action outcome and the updated Tool event. Never expose approval tokens, credentials, raw runtime exceptions, or internal pending state.
9. Keep remembered approvals scoped to the existing chat/action/permission fingerprint model. No global Always Allow.

## Security and lifecycle constraints

- The browser supplies only approval request ID, Tool event ID, and the explicit decision.
- Verify request/event pairing before calling `approve_once` or `remember`; add a narrow authorization-service inspection/claim operation if needed rather than exposing pending records.
- Derive all execution identity and arguments from the durable event. The request payload is never an execution source.
- Validate the event belongs to the supplied conversation and is still `awaiting_approval`.
- Bind the approval request to the exact plugin, component, action, scope, and permission fingerprint.
- Ensure an approval request cannot be reused for a different event, even when the action identity happens to match.
- Denial and unavailable actions must leave a terminal durable event and must not call plugin runtime.
- A runtime action may execute at most once for one event. A retry after a terminal transition must not dispatch again.
- Do not persist one-time tokens. They remain memory-only and expiring.

## Implementation delivered

- Extended trusted `ActionExecutionContext` with an optional durable Tool event ID. The authorization service binds each pending approval and one-time token to that exact event, in addition to action identity, scope, and permission fingerprint.
- Added atomic context-bound `approve_once_for_context`, `remember_for_context`, and `deny_for_context` operations. A mismatched event cannot consume, remember, or deny another pending approval.
- `BetterVRAMdAPI.invoke_plugin_action` now passes an event-bound context to the authorization layer after creating or validating the durable event.
- Added `BetterVRAMdAPI.resolve_plugin_approval` and `POST /v1/plugins/approvals/resolve`. The client supplies only request ID, event ID, and decision. The action identity and arguments are loaded from the durable event.
- Allow once and Remember recheck current Tool availability, then continue the same event through `invoke_plugin_action`. Deny consumes the exact pending request and marks the event cancelled without runtime dispatch.
- Added `ConversationDatabase.get_tool_event` and the `awaiting_approval` to `cancelled` lifecycle transition.
- Outcomes omit approval tokens and internal pending state. Plugin-controlled failure messages are replaced with a safe generic message while preserving a bounded error code. Existing remembered approval scope and permission fingerprint behavior are retained.

## Focused tests

Added `tests/test_plugin_approval_resolution.py` covering:
- Allow once executes the exact stored action once and completes the same event.
- Remember stores the scoped approval and executes the current event once.
- Deny cancels the event without runtime invocation.
- mismatched approval request/event pairing is rejected before approval consumption or persistence, for all three decisions.
- unavailable Tool fails closed, including an availability change at the final invocation gate.
- expired, repeated, and terminal-event decisions do not execute.
- malformed client payload cannot override action identity or arguments.
- runtime failure is safely recorded and returned without exposing plugin-controlled error text. The API rejects client-supplied action identity or argument overrides.
- existing invocation-event and action-authorization behavior remains intact.

Run focused validation:
```bash
.venv/bin/python -m pytest \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_action_authorization.py \
  tests/test_plugin_invocation_events.py \
  tests/test_conversation_tool_events.py -q
.venv/bin/python -m pytest tests/test_api_server.py -k plugin -q
.venv/bin/python -m compileall -q \
  vramd/plugins/action_authorization.py \
  vramd/db/database.py \
  vramd/api/server.py
```

**Validation status:** User-run approval-resolution and action-authorization suites: 24 passed in 1.00s; plugin API tests: 21 passed, 174 deselected in 11.46s. The chat-scoped revoke UUID validation regression was fixed in commit `a3111080`. Compileall was not reported.

## Explicit non-goals

- Resuming the model loop with the completed Tool result.
- Streaming a follow-up model response after approval.
- Approval cards, activity timeline, or WebUI work.
- Agent approvals or Integration/MCP flows.
- Global approval policies or global Always Allow.

## Exit criteria

A user's explicit Allow once, Remember, or Deny decision resolves only its exact pending chat Tool event. Allow/Remember execute at most once through the existing trusted invocation path; Deny never invokes. Every outcome is durably recorded and safe to expose. The model loop remains paused after the action until a later slice implements conversation resumption.
