# P6 Implementation Slice 57: Live chat Tool activity presentation

## Problem

The model can emit a structured Tool call and the backend can dispatch it, but the WebUI currently displays no independent Tool activity for the Demo functional path. The user sees only the assistant's final answer (which may mention the Tool result). API logs prove dispatch, but the conversation does not show what Tool was used or when.

The old approval UI made Tool usage visible as a side effect of durable Tool-event creation. Approval and visibility are separate concerns and must no longer be coupled.

## Intended UX

Each structured Tool call gets its own activity card in the conversation:

1. **Using Tool**: show a clear activity entry as soon as the structured call is accepted. Identify the declared Tool/action using trusted catalogue metadata, not model-supplied display identity.
2. **Running**: show execution in progress.
3. **Completed** or **Failed**: show final status, with an expandable result or safe error details.
4. The model's follow-up response remains a separate assistant message after the Tool activity.

Approval controls (Allow once, Remember, Deny) are shown only when the action is actually awaiting approval. They are not required for a Tool activity card.

## Architecture

- Add request-scoped Tool activity events to the existing streamed chat event path.
- Emit lifecycle updates from the shared model/Tool orchestration loop around each validated structured Tool call and its dispatch outcome.
- Include a stable per-call activity ID, safe Tool identity, status, and bounded/sanitized result or error.
- Render/update activity cards live in the WebUI as SSE events arrive.
- Keep the event transient for Demo functional-test mode. Do not require durable Tool-event storage, saved approval state, or an approval decision to display it.
- Preserve the existing durable event and approval UI path for normal model-driven calls. Reconcile live activity with durable records when available to avoid duplicate cards.
- Support multiple calls in a batch and multiple Tool rounds.

## Tests

- API tests verify event lifecycle ordering and stable IDs for success and failure.
- API tests verify payload bounds and that display identity comes from the trusted request catalogue.
- WebUI tests verify immediate running state, terminal completed/failed state, and result expansion.
- WebUI tests verify approval controls are absent for direct completed/failed calls and present only for awaiting-approval events.
- Integration test verifies the Demo HTTP round-trip emits visible Tool activity while remaining GPU-free, making no manager/Sleep calls, and creating no durable Demo Tool events.

## Dependencies / boundaries

- Slice 55 Demo functional dispatch remains permissive and GPU-free.
- Slice 56 new-chat inventory/first-turn regression remains independent.
- This slice does not re-enable security/approval gates or durable persistence for Demo.
- Real-model adapter compatibility is a separate later concern.

## Validation

Focused commands will be added after implementation. No implementation or validation has been completed for Slice 57 yet.
