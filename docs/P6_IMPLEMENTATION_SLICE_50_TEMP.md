# betterVRAMd P6 Implementation Slice 50: First-turn New Chat Tool Dispatch

**Status:** Implemented; focused user validation pending  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 49, New-chat Tool availability clarification  
**Design authority:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## Observed failure

Real-model acceptance on 2026-12-16 confirmed that the first New Chat request:

- Loaded the enabled Tool schemas into llama.cpp.
- Produced a valid structured Echo Tool call.
- Parsed the returned function name and arguments into `InferenceToolCall`.

The request then completed without a visible Tool result or follow-up model response.

## Root cause

The streamed chat path built its initial Tool catalogue from the conversation created for the first message, but only attached the trusted `conversation_context` to the scheduler request when `context_client_message_ids` was non-null.

That value represents optional selection of prior-message context. It is normally absent for a brand-new chat. Consequently, the Tool catalogue reached the model while the request-scoped conversation context did not reach `dispatch_model_tool_calls`. The dispatcher therefore had no trusted conversation scope for availability checks and durable Tool-event recording, and rejected the call before runtime dispatch.

The same condition was repeated when constructing the Tool-loop context after the initial model response.

## Implementation

- Added `BetterVRAMdAPI._persistent_chat_tool_context` as the single builder for trusted first-turn conversation context.
- It derives the conversation ID and current client-message ID only from the server-created persistent conversation turn.
- It normalizes absent history-context IDs to an empty list and preserves optional image-context attachment IDs.
- The initial streamed scheduler request now receives this context whenever a persistent conversation turn exists, regardless of whether prior-message context was selected.
- The Tool orchestration loop uses the same builder, ensuring the dispatch request snapshot receives the same trusted scope.
- No client-supplied conversation ID, plugin identity, component/action identity, or authorization state was introduced.
- Existing global/per-chat availability checks, action authorization, approval handling, sandbox dispatch, durable Tool-event lifecycle, bounds, and model follow-up behavior remain unchanged.

## Regression coverage

Added `test_first_turn_new_chat_tool_call_does_not_require_history_context_ids` to `tests/test_plugin_chat_tool_loop_integration.py`.

The test creates a fresh conversation, constructs its first-turn context with no prior-message context IDs, then exercises the deterministic fake model through the real mock Tool runtime and the application Tool loop. It asserts:

- The request receives a trusted conversation scope despite absent history-context IDs.
- The model's Echo call executes and returns to the model.
- A follow-up model request is submitted.
- The final assistant response includes the Tool result.
- A completed durable Tool event is recorded against the new conversation.

## Focused validation

Run after pulling:

```bash
{
  .venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py -k 'first_turn_new_chat_tool_call or fake_model_round_trip'
  .venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop.py tests/test_plugin_model_tool_dispatch.py
  .venv/bin/python -m compileall -q vramd/api/server.py
} | wl-copy
```

## Real-model acceptance remains required

After focused tests pass, repeat the first-message New Chat test with the real llama.cpp backend and an enabled Echo Tool. Success requires:

1. Structured Tool call parsed.
2. Tool event created and dispatched through the trusted runtime.
3. Tool result returned to the model.
4. Follow-up inference request submitted.
5. Final assistant response returned in the same chat turn.

The model worker may sleep between scheduler requests under the existing Sleep/Wake lifecycle. That alone is not a failure; the follow-up request must wake it and continue the turn.

## Implementation commits

- Server context fix: `e2e75df5dccc0847f1efc291df1985abde10f99e`
- Deterministic first-turn regression: `e77a3ab586382ff947726b8223c28266d3857ca0`
- Main design reconciliation: `e2ddffdfad9c78644384192c8aaf76232dd33f08`
