# betterVRAMd P6 Implementation Slice 48: Chat Approval Review and Revocation

**Status:** Planned; implementation not started  
**Branch:** `vmm-sleep-wake`  
**Predecessors:** Slices 26–29 (authorization and durable Tool events), 35–36 (approval resolution and chat continuation), 42 (chat Tools selector), 46 (standalone Mock-test scope)  
**Design authority:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## Objective

Complete the user-facing management of remembered action approvals for a conversation. The backend already exposes chat-scoped approval listing and exact-scope revocation. The chat UI currently renders Tool event cards and Allow once / Always allow in this chat / Deny decisions, but does not expose a way to review and revoke remembered approvals.

This slice closes that gap without redesigning the existing Tool event renderer or changing authorization semantics.

## Existing behavior to preserve

- Tool events are rendered in conversation order and remain first-class conversation activity.
- Arguments, results, and errors stay collapsed by default.
- Approval cards identify the action and expose Allow once, Always allow in this chat, and Deny.
- Allow once and Remember resolve the exact pending request/event pair; approved chat turns resume through the existing single-use continuation endpoint.
- Deny cancels the exact event and does not resume model inference.
- Remembered approvals are scoped to the current chat. They are never global.
- The standalone Mock-test workspace keeps its separate approval scope and must not appear in chat approval review.
- Revocation removes only the exact plugin/component/action approval for the selected chat.

## Scope

1. Add an approval-review surface reachable from the existing chat Tools control or its Configure area, using the existing chat context.
2. Load remembered approvals from `GET /v1/plugins/approvals?scope_type=chat&scope_id=<conversation_id>`.
3. Display each approval with plugin, component, action, and chat-only scope.
4. Add a revoke action that submits the exact identity to `POST /v1/plugins/approvals/revoke`.
5. Refresh the list after revocation and handle empty, loading, and API-error states.
6. Keep the surface unavailable for unsaved New Chat until a conversation exists; do not create a conversation just to hold approvals.
7. Add focused frontend/API tests for listing, exact-scope revocation, empty state, and isolation between two chats.

## Explicit non-goals

- No changes to the authorization store, permission fingerprinting, or remembered-approval semantics unless a test reveals a concrete defect.
- No global approvals or Toolbox-wide approval settings.
- No agent approval UI.
- No change to Tool event rendering, action dispatch, model continuation, or Mock-test behavior.
- No new permission prompt types and no broad visual redesign.

## Acceptance

- [ ] A saved chat can list its remembered approvals.
- [ ] Revoking one entry removes only that exact action approval in that chat.
- [ ] Another chat's approval remains unaffected.
- [ ] The standalone Mock-test approval scope is not listed.
- [ ] Empty and error states are understandable.
- [ ] Existing Tool event and approval continuation tests remain green.

## Validation

Focused commands will be recorded after implementation. User validation remains separate from automated implementation tests.
