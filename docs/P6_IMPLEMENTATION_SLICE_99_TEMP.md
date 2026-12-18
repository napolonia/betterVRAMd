# P6 Implementation Slice 99: Live native Tool activity lifecycle

**Status:** Validated by focused user tests.  
**Branch:** `vmm-sleep-wake`  
**Architecture reference:** `docs/P6_ARCHITECTURE_ADDENDUM_TEMP.md`

## Section C item

Preserve conversation history, event correlation, and visible Tool status across the complete Worker-owned turn.

## Existing behavior reviewed

- Conversation database persists Tool events and includes them in restored conversation history.
- Native Worker Tool requests are correlated by request ID, Worker turn ID, Tool-call ID, and durable Tool-event ID.
- Approval resolution maps the durable event back to the original live Worker turn and Tool-call ID.
- WebUI restores saved Tool events in chat and History preview, and updates live activity cards by stable activity ID.
- Existing integration and WebUI tests cover completed/failed event persistence, approval continuation, multi-round Tool history, restored activity, and visible approval controls.

## Gap corrected

The native API handler previously emitted a live Tool activity only after Toolbox dispatch returned. A long-running action therefore appeared in the chat only after it had finished, despite the UI supporting a running state.

The handler now emits a `running` activity immediately before dispatch, including request, turn, and Tool-call correlation. It then emits the terminal or approval-waiting state using the same `activity_id`, allowing the WebUI to update the existing card. Regression tests cover both the completed and approval-waiting paths.

## Focused validation

```bash
.venv/bin/python -m pytest -q tests/test_api_server.py -k 'native_worker_tool_call_dispatches_and_delivers_result or native_worker_tool_call_registers_pending_approval or native_worker_approval_resolution_reports_live_turn_resume'
.venv/bin/python -m pytest -q tests/test_conversation_tool_events.py
node --test tests/test_webui_chat_interactions.js
.venv/bin/python -m compileall -q vramd/api/server.py
```

User-run focused validation completed: 3 native API Tool-call/approval tests, 8 conversation Tool-event tests, and 64 WebUI interaction tests passed; `compileall` for `vramd/api/server.py` succeeded. The Section C item is validated and closed.
