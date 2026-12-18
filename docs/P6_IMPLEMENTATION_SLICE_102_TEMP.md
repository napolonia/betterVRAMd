# P6 Implementation Slice 102: Mock-test Surface Cleanup

**Status:** Implemented, focused validation passed, and slice closed.  
**Branch:** `vmm-sleep-wake`  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`, post-acceptance Toolbox improvements, item 5

## Goal

Retire the dedicated Mock-test product surface after its development purpose has been served, without losing useful automated runtime coverage.

## Changes

- Removed the Mock-test Toolbox navigation item and page.
- Removed the dedicated frontend action runner and its CSS.
- Removed the direct plugin invocation API endpoint and the hidden Mock-test conversation/approval scope.
- Removed the availability bypass that existed only for direct Mock-test invocation. All action invocations and approval resumes now recheck current Tool availability.
- Removed the manual Mock-test installer and activation scripts and the user-facing example README.
- Moved the harmless plugin manifest and JSON-RPC runtime into `tests/fixtures/mock_test_tool`.
- Kept the deterministic fake-model + actual sandbox/runtime integration tests and the manifest-settings regression coverage. The fixture is test-only and is no longer presented as an installable example.
- Added cleanup regressions asserting the Toolbox page, frontend code, styles, direct-invocation endpoint, hidden scope, installer/activation scripts, and example files are absent. Added an API check that the retired direct-invocation endpoint returns 404.
- Updated direct-call integration tests to persist their synthetic user turns before queue execution, matching the production API's durable-message-before-scheduling contract. This preserves strict selected-context ownership validation.

## Focused validation

User validation completed successfully:

- `.venv/bin/python -m pytest tests/test_plugin_chat_tool_loop_integration.py -q`: **11 passed**.
- `node --test tests/test_toolbox_navigation.js`: **19/19 passed**.
- `node --check vramd/web/app.js`: passed with no syntax errors.
- `.venv/bin/python -m pytest tests/test_api_server.py -k "retired_direct_plugin_invocation_endpoint or plugin_action_dispatch_checks_tool_availability_before_approval or toolbox_auto_start_settings_api or tool_auto_start_is_registered_as_manager_owned_startup_component" -q`: **4 passed, 206 deselected**.

## Exit criteria

- [x] No Mock-test page, navigation, frontend runner, or dedicated styles remain.
- [x] No Mock-test-only direct invocation endpoint or hidden conversation/approval bypass remains.
- [x] Manual fixture installer/activation scripts and user-facing example documentation are removed.
- [x] Real runtime integration fixture remains available to automated tests under `tests/fixtures`.
- [x] User ran all focused validation commands successfully.

## Scope boundary

This slice does not change Toolbox Manage, Toolbox Settings, global/per-Tool Auto-start, normal chat Tool selection, normal Tool authorization, plugin package lifecycle, or the plugin runtime contract.
