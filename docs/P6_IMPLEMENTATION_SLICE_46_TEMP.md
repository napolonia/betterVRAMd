# betterVRAMd P6 Implementation Slice 46: Standalone Mock-test Execution Scope

> **Retired by Slice 102 (2026-12-18):** This is a historical implementation record, not current product guidance. The Mock-test Toolbox page, direct-invocation API route, hidden conversation/approval scope, and availability bypass have been removed. The harmless plugin runtime now exists only as an automated test fixture under `tests/fixtures/mock_test_tool`. Do not follow the old manual UI/API test steps below.

**Status:** Implemented; focused automated validation pending user execution  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 45, Isolated Mock-test Action Runner  
**Design authority:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## Problem corrected

Slice 45 incorrectly required an active saved conversation before the Mock-test Run button became available and required the browser to submit that conversation ID. This contradicted the agreed design: Mock-test is a standalone Toolbox workspace, not a chat feature. Users must not open a saved chat or toggle a Tool in chat settings to run a direct diagnostic action.

## Agreed behavior implemented

- Mock-test Run is independent of whichever chat is open, and works when no chat is active.
- The browser submits only `plugin_id`, `component_id`, `action_id`, and the JSON-object `arguments`. It cannot choose an event/approval scope.
- The backend creates or reuses a dedicated internal event scope named `toolbox-mock-test-workspace`. Its backing conversation record is an implementation detail for reusing the existing durable Tool-event and approval stores; it is excluded from normal conversation listings and is not opened or selected by the user.
- The direct test path does not require global Tool enablement, per-chat Tool activation, or declared Tool dependency readiness.
- Approval continuation for this dedicated workspace also skips the normal chat/global availability recheck. Allow once, Remember for Mock-test, and Deny remain bound to the exact durable Tool event.
- Ordinary model-driven chat invocation and approval continue to enforce normal global/chat availability.
- Actual execution prerequisites remain: installed plugin/action, running plugin process, and available sandbox/runtime. Manifest/action schema validation, authorization, approval, event recording, and sandbox dispatch remain in place.
- The Mock-test UI no longer requests the chat-scoped Tool availability inventory merely to determine whether Run is enabled.

## Implementation record

- `vramd/web/app.js`: removed active-conversation gating and client-supplied conversation identity; Mock-test readiness now depends only on the installed action, running plugin, and sandbox/runtime.
- `vramd/api/server.py`: direct invocation request no longer accepts `conversation_id`; the server creates/reuses the dedicated internal workspace and supplies its trusted context.
- `vramd/api/server.py`: approval continuation recognizes the dedicated Mock-test scope and preserves the availability bypass only for that scope.
- `vramd/db/database.py`: conversation listing accepts explicit excluded IDs so the internal workspace is not shown in chat history.
- `vramd/api/server.py`: normal conversation listing excludes the internal Mock-test workspace.
- Approval UI label changed to “Remember for Mock-test”.
- Focused tests cover invocation without a saved chat, internal event scope creation, chat-list exclusion, and frontend independence from active chat state.

## Validation

User should run:

```bash
{
  git pull
  node --test tests/test_toolbox_navigation.js
  .venv/bin/python -m pytest -q tests/test_api_server.py -k 'direct_plugin_action_endpoint or plugin_action_dispatch_checks_tool_availability'
  node --check vramd/web/app.js
  .venv/bin/python -m compileall -q vramd/api/server.py vramd/db/database.py
} | wl-copy
```

Interactive acceptance:
1. Close or leave all chats so no saved conversation is active.
2. Keep the Test Tool globally disabled and do not activate it in any chat.
3. Open Toolbox → Mock-test and run Echo.
4. Confirm it completes without opening/toggling a chat.
5. Confirm no “Toolbox Mock-test” entry appears in chat history.
6. If an action requests approval, verify Allow once and Remember for Mock-test complete without chat availability being enabled.
7. Confirm ordinary model-driven chat Tools still require their normal global and per-chat availability.

## Implementation commits

- API dedicated workspace scope and direct endpoint: `a6e6e83`, `785346e`
- Approval continuation bypass: `ade456e`, `899209f`
- Hidden workspace conversation listing: `2084901`, `24c0314`
- Frontend standalone behavior: `783baba`, `ab7a077`
- Focused tests: `d35feae`, `32bffc4`, `9ae43df`, `7b1e7d2`
- Design reconciliation: recorded in the main P6 design document
