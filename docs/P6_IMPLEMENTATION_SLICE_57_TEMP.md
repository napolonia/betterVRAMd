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

## Implementation status

Initial implementation is committed on `vmm-sleep-wake`:

- The shared chat Tool loop emits a request-scoped `tool_activity` event before dispatch (status `running`) and a second event after dispatch (completed, failed, or awaiting approval).
- Activity identity is stable for the originating request and Tool call. The displayed action name is taken from the trusted request-catalogue definition, not the model's arguments or free-form output.
- The SSE encoder and browser parser forward this event independently of ordinary assistant text.
- The chat UI creates a separate activity card, updates its status in place, and exposes completed results or safe errors in an expandable detail section. Multiple calls and rounds retain their own activity IDs and chronological placement.
- Demo dispatch remains transient: no durable Tool-event write, saved approval, or manager/Sleep operation was added.
- When the normal path produces a durable Tool event, the live card carries that event ID and is replaced by the existing durable card after the response, preserving approval controls without duplicate activity. Demo has no durable event ID, so its transient card remains in the chat.

## Validation

Implementation and regression tests have been committed, but have **not yet been run by the user**. Focused user validation:

```bash
{
node --test tests/test_streaming.js tests/test_toolbox_navigation.js
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop.py tests/test_plugin_chat_tool_loop_integration.py -k 'demo_tool_round_trip_through_real_chat_stream_endpoint or new_chat_discovers_global_tools_before_first_message or tool_result_is_returned_to_model_before_final_answer or approval_pauses_without_followup_inference'
} | wl-copy
```

The HTTP integration regression now asserts that the Demo endpoint emits the distinct `running` and `completed` activity events with the same activity ID, the trusted Echo action name, and the Tool result, while preserving the no-durable-event assertion. If the tests pass, verify the WebUI visually: the activity card should appear between the user prompt and the Demo Model's separate follow-up answer.

## Validation reconciliation

- The first user run passed all 24 focused JavaScript tests. The Demo HTTP integration test reached the completed Tool activity and correctly echoed the full prompt, but its final assertion expected semantic extraction of only `hello`.
- This was a stale test expectation, not a dispatch or SSE regression. The deterministic Demo Model intentionally fills free-form string arguments with the full prompt; `tests/test_demo_model_tools.py` already locks in that behavior. Only a real model is expected to infer that `say hello` means the argument `hello`.
- Updated the endpoint regression to assert the full prompt is echoed. No Demo runtime behavior or real-model behavior was changed.
- Focused validation rerun pending.
