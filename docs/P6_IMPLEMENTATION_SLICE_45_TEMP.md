# betterVRAMd P6 Implementation Slice 45: Isolated Mock-test Action Runner

> **Retired by Slice 102 (2026-12-18):** This is a historical implementation record, not current product guidance. The Mock-test Toolbox page, direct-invocation API route, hidden conversation/approval scope, and availability bypass have been removed. The harmless plugin runtime now exists only as an automated test fixture under `tests/fixtures/mock_test_tool`. Do not follow the old manual UI/API test steps below.

**Status:** Focused automated validation passed; interactive UI validation pending  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 44, Toolbox Global Settings  
**Design authority:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## Goal

Implement the direct-action testing path within the isolated Toolbox Mock-test workspace described by the approved P6 design. It tests a plugin Tool action without model inference while using the same application-owned authorization, durable event, and sandbox/runtime path as ordinary Tool calls. Mock-model route UI is not part of this slice and remains a follow-up; this slice does not invent an additional model-testing contract.

## Behavior

- The Mock-test page lists installed plugins and their declared Tool components/actions from the live installed inventory.
- The user selects a plugin, Tool component, and action, then supplies a JSON-object argument payload.
- The page checks that a saved conversation exists for durable event/approval scope, the plugin is installed and running, and the sandbox/runtime is available. It does not require global Tool enablement, per-chat activation, or declared Tool dependencies.
- Run calls the application-owned direct invocation API. The browser does not call plugin runtime processes or bypass manifest/action validation.
- Direct invocation uses the current saved conversation as the durable event and approval scope. The direct test does not invoke a model.
- Approval prompts offer Allow once, Remember for this chat, and Deny through the existing approval-resolution API.
- The result panel reports the Tool event status and keeps raw event/result detail collapsed by default.
- The direct-action test UI is isolated from Manage, Settings, and ordinary chat page markup/handlers. It is refreshed when entered. The broader mock-model route testing portion of the approved Mock-test workspace remains outstanding.
- The direct test API validates the exact request shape, JSON-object arguments, bounded argument size, and conversation identity, then delegates to `BetterVRAMdAPI.invoke_plugin_action`.

## Security and lifecycle boundaries

- Reuse `ActionAuthorizationService`, `BetterVRAMdAPI.invoke_plugin_action`, durable conversation Tool events, and `PluginRuntimeService`. Normal model-driven calls retain `ToolAvailabilityService.require_available`; the explicit direct Mock-test call skips only this availability gate.
- Do not add a mock-only authorization bypass, test scope, execution service, or separate test-session persistence model.
- The direct-test endpoint accepts action identity and arguments from the UI, but treats them only as untrusted requested values. The trusted invocation path resolves the installed manifest, validates action schema/permissions, requests approval where needed, and dispatches through the sandbox/runtime. It deliberately skips global/per-chat availability and declared Tool dependency readiness because Mock-test is the diagnostic path for testing an installed action before normal-use enablement.
- Approval identity and decisions remain bound to the existing durable Tool event and current chat scope.
- Normal model-driven Tool invocation remains available in new and existing chats according to the main P6 design. The standalone direct-test UI uses a saved conversation because its Tool event and approval must be durably associated with a conversation; this is not a restriction on normal new-chat Tool invocation.

## Implementation record

- Added `POST /v1/plugins/actions/invoke` with strict field validation and a 256 KiB serialized-arguments limit.
- Replaced the Mock-test placeholder with installed Tool/action selectors, JSON arguments, prerequisite status, direct Run, approval controls, and collapsed event/result details.
- Added client-side prerequisite checks for an active saved conversation (durable event/approval scope), installed plugin, plugin runtime state, and sandbox/runtime availability. Global Tool enablement, per-chat activation, and declared Tool dependencies are intentionally not prerequisites for Mock-test.
- Added dedicated Mock-test styling without moving the workflow into Manage or Settings.
- Added focused navigation/client-contract tests and a direct-invocation API contract test.
- Updated the main P6 design reconciliation. The main design remains authoritative; this file records only Slice 45 implementation details.

## Commits

- API direct invocation route: `9a2496a`
- Mock-test page markup: `135f2a0`
- Direct action runner and approval UI: `f5924cd`
- Mock-test styling: `bbab704`
- Frontend contract tests: `c292b61`
- API route contract test: `6bbbb78`
- Main design reconciliation: `727b4de`, `0f393c2`
- Slice record: `0e96af4`, `899a15e`

## Acceptance criteria

- Mock-test is reachable as its own Toolbox subpage and does not alter Manage/Settings.
- Installed Tool actions appear from the actual manifest inventory.
- An installed Tool action can be run even when globally disabled, dependency-unready, or inactive in the chat; an uninstalled plugin, stopped plugin process, or unavailable sandbox/runtime cannot be run.
- Direct Run bypasses model inference but not trusted authorization, approval, durable event recording, or sandbox/runtime dispatch.
- Allow once, Remember, and Deny use the existing event-bound approval resolver.
- Raw event/result details are collapsed by default.
- API rejects malformed fields and non-object arguments before dispatch.
- Focused frontend tests, API tests, and JavaScript syntax validation pass.

## Validation

User-run focused validation passed on 2026-12-16:

- `node --test tests/test_toolbox_navigation.js`: **8/8 passed**.
- `.venv/bin/python -m pytest -q tests/test_api_server.py -k 'direct_plugin_action_endpoint or plugin_action_dispatch_checks_tool_availability'`: **2 passed, 195 deselected**.
- `node --check vramd/web/app.js`: no error was reported in the submitted run.
- The API regression selection explicitly covers both the diagnostic bypass and the unchanged normal-chat availability gate.

Interactive validation in the running WebUI remains pending: select an installed Tool in an active chat, run Echo, exercise approval if the action requires it, and inspect the persisted event/result.

```bash
{
  node --test tests/test_toolbox_navigation.js
  .venv/bin/python -m pytest -q tests/test_api_server.py -k direct_plugin_action_endpoint
  node --check vramd/web/app.js
} | wl-copy
```

