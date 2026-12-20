# Integration Connections — Slice 05: Web Search Chat-Path Regression (Temporary)

**Status:** Accepted. Deterministic trusted chat-dispatch regression, configurable Web Search defaults, and installed-package behavior are user-verified. Focused acceptance: 143 tests passed; the saved max_results default was changed from 10 to 5 and confirmed to affect execution.
**Parent:** [Integration Connections and Lifecycle](TB_INTEGRATION_CONNECTIONS_TEMP.md)
**Previous slice:** [Slice 04 — Selection, leases, and adapter verification](TB_INTEGRATION_CONNECTIONS_SLICE_04_SELECTION_LEASES_AND_ADAPTER_VERIFICATION_TEMP.md)
**Branch:** `vmm-sleep-wake`

## 1. Objective

Add durable automated coverage for the installed Web Search Tool's trusted chat dispatch path, building on the real-model acceptance already recorded in Slices 03 and 04. Also make the Tool's user-configurable search defaults functional through the existing Toolbox Settings surface. Reconcile the Slice 03/04 evidence and current behavior without reopening the accepted Integration runtime or changing the model-facing action schema.

The automated regression must be deterministic. It must not require a live model, external search engine, live network, or a separately installed SearXNG runtime.

## 2. Repository audit

- `tests/test_plugin_chat_tool_loop_integration.py` exercises the full fake-model chat Tool loop, authorization, approvals, durable events, and continuation behavior. Its generated `mock-test-tool` package uses the betterVRAMd plugin JSON-RPC runtime, not MCP.
- `tests/test_plugin_integration_dispatch.py` verifies declared Tool-to-Integration dispatch, exact dependency enforcement, default instance creation, lease lifetime, and fail-closed multiple-cardinality behavior. These tests call `_invoke_declared_tool_action` directly.
- `tests/test_plugin_integration_connections.py` verifies native MCP STDIO connection lifecycle, protocol errors, connection reuse, and stop concurrency.
- Therefore, the remaining automated seam is the application-owned chat dispatch route: request-scoped model Tool binding → `dispatch_model_tool_calls` → `invoke_plugin_action` authorization/event lifecycle → declared Integration dispatch → MCP result returned as the model Tool outcome.
- The user has separately confirmed the installed package with an authenticated real-model chat request after Slice 04. That manual acceptance remains the real-model evidence. The new automated regression uses the trusted chat dispatch path with a deterministic MCP boundary and does not run a live model or external search.

## 3. Scope

### In scope

1. Add a focused regression that exercises the trusted chat Tool dispatch route for the Web Search Tool using a deterministic model Tool call and a fake MCP connection result.
2. Declare Web Search defaults in the Tool component `config_schema` and surface them through the existing Toolbox Settings UI: default engine, language, maximum results, and time range.
3. Validate saved Tool settings against the installed component schema and apply configured values only when the model omits the corresponding action argument. Explicit model arguments must win.
4. Keep the existing Tool catalogue binding, conversation scope, authorization, durable Tool-event lifecycle, declared Integration dependency check, instance selection, lease, and result correlation in the exercised path.
5. Assert the exact MCP target/tool/arguments, selected instance, active lease during invocation, lease release afterward, completed Tool outcome, and durable event, including configured defaults and model overrides.
6. Include a deterministic Integration failure case only if it can be added without duplicating existing error/lease coverage.
7. Record the existing authenticated real-model acceptance as manual end-to-end evidence, distinct from deterministic automated coverage.
8. Reconcile parent and Slice 03/04 documentation where the accepted behavior is currently repeated or incomplete.

### Out of scope

- Running or automating a live model, SearXNG engine, external search engine, or network request in pytest.
- Changing the model-facing Web Search action input schema, MCP protocol/client, Integration connection manager, sandbox, Service runtime, or package architecture.
- Expanding current single-cardinality runtime support to multiple instances.
- Search-result quality, model synthesis quality, ranking, or provider selection.
- Package update/uninstall and full shutdown/restart lifecycle work, which remain Slice 06.
- Broad test-suite cleanup or unrelated plugin chat changes.

## 4. Implementation sequence

- [x] Audit the existing chat Tool loop, trusted request-scoped Tool binding, Integration dispatch tests, and MCP connection tests.
- [x] Add deterministic chat-path regression coverage in `tests/test_plugin_chat_tool_loop_integration.py`; it uses the installed-manifest Tool catalogue, trusted request binding, `dispatch_model_tool_calls`, real `invoke_plugin_action`, declared Integration dispatch, and a deterministic MCP boundary.
- [x] Add Tool component settings schema and wire saved values into action defaults, with explicit model arguments taking precedence.
- [x] Validate settings on the plugin configuration API and cover defaults, overrides, and invalid values in focused tests.
- [x] User-run focused regression and directly affected Integration/chat modules: `.venv/bin/python -m pytest tests/test_plugin_integration_dispatch.py tests/test_plugin_manifest.py tests/test_plugin_chat_tool_loop_integration.py` (143 passed in 44.10s, 2026-12-20).
- [x] Verify user-configurable Web Search defaults through Toolbox Settings: changed max_results from 10 to 5 and confirmed the setting is accepted and affects the Web Search behavior.
- [x] Reconcile the Slice 03/04 manual acceptance records with the deterministic automated coverage; preserve live real-model acceptance as manual evidence, not as a pytest claim.
- [x] Mark Slice 05 accepted. Package lifecycle, update/uninstall, and shutdown/restart verification remain in Slice 06.

## 5. Acceptance criteria

- The test uses an application-owned model Tool binding and trusted conversation context; it does not trust model-supplied plugin/component/action identities.
- The test reaches the real `dispatch_model_tool_calls` and `invoke_plugin_action` path and the real declared Integration dispatch method.
- The MCP boundary is deterministic and local to the test; no live server or external network is required.
- The selected Integration instance is leased for the MCP operation and the lease is released after completion.
- The returned MCP result is correlated to the originating model Tool call and persisted as a completed Tool event.
- Toolbox Settings renders the declared Web Search defaults and persists them through the existing plugin configuration store.
- The application validates configured values against the Tool component schema and applies them only to omitted action arguments; explicit model arguments take precedence.
- Existing mock plugin sandbox/chat tests and Slice 04 focused tests remain unchanged in behavior.
- The prior user-confirmed authenticated real-model Web Search run remains recorded as manual acceptance, not represented as an automated model test.

## 6. References

- [Integration Connections parent task](TB_INTEGRATION_CONNECTIONS_TEMP.md)
- [Slice 03 — Direct MCP invocation and Web Search diagnostics](TB_INTEGRATION_CONNECTIONS_SLICE_03_DIRECT_MCP_INVOCATION_AND_WEB_SEARCH_DIAGNOSTICS_TEMP.md)
- [Slice 04 — Selection, leases, and adapter verification](TB_INTEGRATION_CONNECTIONS_SLICE_04_SELECTION_LEASES_AND_ADAPTER_VERIFICATION_TEMP.md)
- [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
- `vramd/api/server.py::dispatch_model_tool_calls`
- `vramd/api/server.py::invoke_plugin_action`
- `vramd/api/server.py::_invoke_declared_tool_action`
- `tests/test_plugin_chat_tool_loop_integration.py`
- `tests/test_plugin_integration_dispatch.py`
- `tests/test_plugin_integration_connections.py`


## 7. Final acceptance record

**Automated regression (user-run, 2026-12-20):**

```text
.venv/bin/python -m pytest tests/test_plugin_integration_dispatch.py tests/test_plugin_manifest.py tests/test_plugin_chat_tool_loop_integration.py
143 passed in 44.10s
```

This covers the deterministic trusted chat-dispatch path, manifest/configuration validation, and chat Tool integration. It does not launch a live model, SearXNG process, or external search engine.

**User-configurable settings (manual, 2026-12-20):**

The user changed the Web Search max_results default in Toolbox → Settings from 10 to 5 and confirmed that the setting was accepted and checked correctly. This verifies that the declared Tool configuration is not merely rendered and persisted: the saved default reaches execution. Explicit action arguments continue to take precedence over configured defaults, as covered by the deterministic regression.

**Installed real-model acceptance (manual):**

The user authenticated the Web Search Integration and ran: “Search the web for the latest developments in SearXNG and summarize the three most relevant findings. Include source links.” The model invoked web-search.search; SearXNG/MCP returned three findings, and the model completed the turn. This is the live installed-package acceptance evidence from Slice 04, retained here as confirmation of the model-facing path. It is not represented as an automated live-model test.

**Boundary:**

Slice 05 is accepted. The deterministic regression and configurable Tool defaults are complete. Remaining package lifecycle/update/uninstall, shared-provider retention, and shutdown/restart verification belong to Slice 06 and must not be pulled back into this slice.
