# betterVRAMd P6 Implementation Slice 33: Trusted Model Tool-call Dispatch

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 32 Chat-Turn Tool Catalog Delivery

## Goal

Bridge untrusted model-returned Tool calls to the existing application-owned action invocation path. Resolve every model-facing function name against the exact private catalog snapshot owned by the originating scheduler request, then invoke only the resolved installed action through `BetterVRAMdAPI.invoke_plugin_action`.

This slice establishes the secure execution boundary. It does not yet implement the iterative model → Tool → model loop.

## Scope

1. Recover the exact request-owned catalog and trusted conversation context using the scheduler request ID associated with the completed inference.
2. Resolve every returned function name against that catalog. Never interpret a model-provided name as a plugin, component, or action ID.
3. Validate the complete returned call batch before dispatch: bounded count, unique/nonempty call IDs, valid function names, object arguments, and no unresolved names. Reject the batch before any side effect if structural validation fails.
4. Construct `ActionExecutionContext` only from application-owned conversation context and current effective Tool settings. Never derive scope identity or availability flags from model output or HTTP fields.
5. Dispatch resolved calls in deterministic model-returned order through `BetterVRAMdAPI.invoke_plugin_action`, passing the scheduler request ID for durable event correlation.
6. Preserve approval-required outcomes and Tool event IDs as structured orchestration results. If an action requires approval, stop the remaining batch so later calls do not run past an unresolved approval.
7. Keep authorization, current availability, dependency readiness, runtime state, and durable event recording enforced by the existing invocation entrypoint.
8. Bound orchestration work and returned payload sizes. Fail closed if request context, catalog snapshot, conversation, or event persistence is unavailable.

## Implementation

- Added `BetterVRAMdAPI.dispatch_model_tool_calls` as the trusted orchestration boundary.
- The dispatcher accepts only an integer scheduler request ID, retrieves the exact private catalog and conversation context under the application lock, and fails closed if either snapshot or the persistent conversation is unavailable.
- It validates the whole batch before dispatch: 1–16 calls, unique bounded call IDs, object arguments, finite JSON serialization, a 256 KiB argument limit, and exact catalog name resolution. Any malformed or unknown call rejects the batch before the first side effect.
- Resolved bindings supply plugin/component/action identity. The model-facing name is never parsed for identity. The dispatcher constructs chat execution context only from the private request conversation ID.
- Calls are invoked in model-returned order through `invoke_plugin_action`, with scheduler request correlation. That existing path rechecks current availability and authorization and records durable events.
- Results are returned as bounded per-call outcomes. An approval-required result includes its approval request and event ID and stops the remaining batch. Runtime exceptions are logged internally and returned with a safe generic error.
- The scheduler-backed chat SSE completion now includes `tool_results` alongside the original structured `tool_calls`. This is a one-pass dispatch only; there is no Tool-result follow-up inference loop.
- Added `tests/test_plugin_model_tool_dispatch.py` for ordered trusted resolution, all-before-any validation, approval stop behavior, duplicate call rejection, and missing-snapshot failure.

## Security constraints

- The catalog is selected only by the trusted scheduler request ID, never by a model-facing function name or client-supplied identity.
- All names in a batch are resolved before the first action is invoked. One unknown, stale, or foreign name rejects the batch without partial execution.
- Each binding is an exact installed `(plugin_id, component_id, action_id)` tuple from that request's immutable catalog snapshot.
- The existing invocation entrypoint rechecks availability and authorization and records the Tool event before runtime dispatch.
- Model arguments remain untrusted. Existing manifest input-schema validation at the runtime boundary remains authoritative.
- Missing/evicted request context or catalog means no execution. There is no fallback to current catalog state or name parsing.
- No approval is inferred from model intent, prior model calls, or the presence of a Tool definition.

## Explicit non-goals

- No automatic second inference turn after Tool execution.
- No Tool result injection into a follow-up model prompt.
- No automatic continuation after approval. Existing trusted approval continuation remains a separate operation until a later slice connects it to orchestration.
- No new public model-facing dispatch endpoint.
- No agent-scoped execution.
- No Toolbox or chat activity/approval UI.

## Expected behavior

- A valid call batch is resolved atomically, then actions execute sequentially.
- Completed and failed actions retain their durable conversation Tool events.
- An approval-required action creates/retains its `awaiting_approval` event and returns the approval request plus event ID. Remaining calls in that batch are not dispatched.
- A structurally invalid batch creates no Tool events and invokes no plugin.
- A runtime/authorization failure is represented safely; raw plugin exception text is not exposed.
- Tool-call output remains data until this trusted dispatch step. The model cannot select arbitrary installed actions outside its request snapshot.

## Focused validation

Add focused tests for:
- request-ID ownership and rejection of missing/foreign/evicted catalog snapshots;
- unknown or mixed-validity batches rejected before any action runs;
- exact binding resolution and model-provided identity spoofing;
- trusted conversation-context construction;
- ordered dispatch and request correlation on Tool events;
- approval-required action stopping subsequent calls;
- availability/authorization failures and runtime failures remaining fail-closed;
- bounded call count and malformed argument handling.

User-run validation on 2026-12-15:
- `tests/test_plugin_model_tool_dispatch.py -q` — **5 passed in 0.52s**.
- `tests/test_plugin_invocation_events.py -q` — **5 passed in 0.81s**.

The requested compileall command was not included in the reported results.

## Exit criteria

A model-returned call can invoke only an action represented by the exact catalog snapshot attached to its originating scheduler request, through the existing trusted invocation entrypoint. No client or model input can choose an arbitrary installed action. The iterative Tool-result/follow-up model loop remains a later slice.
