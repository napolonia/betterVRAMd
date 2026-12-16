# P6 Implementation Slice 56: New-chat first-turn Tool discovery integration regression

## Goal

Verify the complete first-message path for a genuinely new chat, including Tool inventory discovery before a conversation ID exists. A pre-existing chat or preconfigured per-chat Tool state must not be a prerequisite.

## Covered flow

1. Query `GET /v1/plugins/tools` without a `conversation_id`, matching the New Chat selector before the user sends a message.
2. Confirm a globally enabled, dependency-ready installed Tool appears in that inventory. In this response, availability is represented by `global_enabled` plus `dependencies_ready`; chat-specific `available` is only returned after a conversation ID is supplied.
3. Create a conversation through the API, matching the WebUI's first-message creation flow.
4. Submit the first streamed Demo chat turn with no history-context IDs and no remembered approval setup.
5. Verify the structured Tool call is dispatched to the installed runtime, the result returns to the Demo Model, and the final follow-up answer is streamed.
6. Verify no VRAMDManager inference request or Sleep occurs and Demo functional dispatch does not write durable Tool events.

## Changes

- Added `test_new_chat_discovers_global_tools_before_first_message_and_completes_demo_round_trip` to `tests/test_plugin_chat_tool_loop_integration.py`.
- Corrected the existing Demo endpoint regression to match Slice 55's functional-test contract: it no longer pre-creates a remembered approval and expects an empty durable Tool-event list.
- The existing `tests/test_toolbox_navigation.js` regression continues to cover pre-conversation local deselection overrides and applying them when the first message creates the chat.

## Focused validation

Run after pulling:

```bash
{
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop.py -k 'demo_dispatch_uses_installed_runtime_without_saved_chat_or_approval'
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py -k 'demo_tool_round_trip_through_real_chat_stream_endpoint or new_chat_discovers_global_tools_before_first_message'
node --test tests/test_toolbox_navigation.js
node --check vramd/web/app.js
} | wl-copy
```

User-run validation pending.

## Acceptance

- The inventory request succeeds without a conversation ID.
- The Tool is globally enabled and dependency-ready before chat creation.
- The first message creates a new chat and immediately gets the correct Tool catalogue.
- Tool result is returned to the model and a final answer is streamed.
- The flow does not require history-context IDs or a pre-existing remembered approval.
- Demo remains GPU-free and does not Sleep a registered model.
