# P6 Implementation Slice 55: Demo functional dispatch without chat security gates

## Goal

Make the built-in Demo Model useful for testing the actual installed Tool runtime and model/tool/model round-trip without requiring a saved conversation, chat-scoped authorization state, approval records, or durable Tool-event storage.

## Change

- `_run_queued_stream` now records an explicit `functional_test_mode` marker in the request-private context for Demo requests, even when no persistent conversation context exists.
- `dispatch_model_tool_calls` recognizes that application-owned marker. It still validates the request ID, request-private Tool catalogue, batch shape, call IDs, function names, and JSON arguments.
- In Demo functional-test mode, the application invokes the already-running installed Tool through `plugin_runtime_service.invoke_action` directly. This deliberately bypasses chat availability rechecks, approval policy, saved-conversation lookup, and durable Tool-event persistence.
- Normal model-driven chat dispatch remains on the existing authorization, approval, availability, and durable-event path.
- Demo still uses the same structured Tool-call interception, Tool-result message construction, follow-up inference, and final-answer streaming loop. It does not submit work to VRAMDManager or load/wake/sleep a registered model.

## Scope and deferred work

This is a development/test-mode bypass, not a production security design. The Demo functional path is intentionally permissive so application functionality can be exercised without approval/persistence prerequisites. Security policy, remembered approvals, durable event lifecycle, and sandbox hardening remain separate follow-up work. The plugin runtime still requires the installed plugin process to be running and invokes its declared action through the application runtime service.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop.py -k 'demo_dispatch_uses_installed_runtime_without_saved_chat_or_approval'
.venv/bin/python -m pytest -q tests/test_plugin_chat_tool_loop_integration.py -k 'demo_tool_round_trip_through_real_chat_stream_endpoint'
```

User manually validated the real WebUI Demo round-trip on 2026-12-16: the structured call was dispatched, the Tool returned its result, and the Demo Model generated the follow-up answer. No GPU model request or Sleep was involved.

## Validation reconciliation

The existing HTTP endpoint regression originally asserted that Demo dispatch wrote a durable Tool event. That assertion belongs to the pre-Slice-55 persistent-chat path and contradicted the explicitly deferred persistence requirement. It now asserts that the Demo functional path leaves the conversation's durable Tool-event list empty, while retaining the meaningful checks: structured Tool execution, returned result in the final answer, submitted Demo request event, and no VRAMDManager requests or Sleep calls.

- The current branch's endpoint regression has now been corrected to assert no durable Demo Tool events and no remembered-approval prerequisite (commit `7e6ac2c`).
- Focused pytest rerun remains pending.
