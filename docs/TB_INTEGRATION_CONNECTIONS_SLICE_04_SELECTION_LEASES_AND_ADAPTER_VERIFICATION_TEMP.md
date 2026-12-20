# Integration Connections — Slice 04: Selection, Leases, and Adapter Verification (Temporary)

**Status:** Accepted. Application dispatch resolves and leases the current single-cardinality Integration instance. Focused acceptance passed: 57 tests; chat Tool regression passed: 14 tests; authenticated real-model Web Search regression passed end to end.
**Parent:** [Integration Connections and Lifecycle](TB_INTEGRATION_CONNECTIONS_TEMP.md)
**Previous slice:** [Slice 03 — Direct MCP invocation and Web Search diagnostics](TB_INTEGRATION_CONNECTIONS_SLICE_03_DIRECT_MCP_INVOCATION_AND_WEB_SEARCH_DIAGNOSTICS_TEMP.md)
**Branch:** `vmm-sleep-wake`

## 1. Objective

Connect the existing Integration instance-selection and active-use lease foundations to the real, authorized Tool invocation path for the current single-cardinality Web Search Integration. Verify that a Tool uses the configured instance selected for its conversation, that shared use is safe under concurrent operations, and that adapter/connection lifecycle cannot invalidate an in-flight call.

This slice is backend integration and verification. It does not add the Integration configuration UI or redesign the established manifest/provider model.

## 2. Settled contracts

Preserve the permanent Toolbox Architecture:

- A Tool may invoke only an Integration component it declares as a dependency.
- Instance selection precedence is chat-specific override, then global default, then automatic selection only when exactly one enabled and dependency-ready instance exists.
- Multiple eligible instances without an explicit selection remain unresolved. Invalid, stale, disabled, or unavailable explicit selections fail closed; never silently fall back.
- Shared Integration instances remain available until their final active-use lease is released. Normal removal is blocked while leases remain.
- The Integration adapter translates the declared Integration capability; it does not replace Tool authorization, approval, durable events, or the model-facing Tool contract.
- The model-facing Tool action remains the declared betterVRAMd action. Raw MCP capabilities are not exposed to the model.

## 3. Initial repository audit

### Existing foundations

- `vramd/plugins/integrations.py` implements `IntegrationInstance`, stable `IntegrationInstanceRef`, deterministic selection, enabled/dependency-ready candidate filtering, and a reference-counted `IntegrationUsageTracker`.
- `vramd/plugins/integration_config.py` implements persistent instance configuration, global defaults, chat overrides, schema validation/migration, credential bindings, and lease-aware removal. Credential resolution acquires/releases a usage lease.
- `tests/test_plugin_integrations.py` covers deterministic selection and tracker behavior.
- `tests/test_plugin_integration_config.py` covers persistent configuration, selection, credential binding, and removal behavior.
- `vramd/plugins/integration_connections.py` owns one reusable MCP connection per `(plugin_id, component_id)`. The connection lock serializes protocol operations and prevents close from racing an in-progress MCP request.

### Confirmed dispatch gap

- Before this slice, `BetterVRAMdAPI` created `IntegrationConnectionManager` but did not use `IntegrationConfigStore` or connect the usage tracker to Tool dispatch.
- Before this slice, `_invoke_declared_tool_action` called `integration_connections.call_tool(...)` directly and bypassed deterministic instance selection and active-use leases.
- The connection manager remains keyed by Integration component. The current Web Search manifest declares single cardinality, so this slice preserves that supported path and explicitly rejects multiple-cardinality components rather than accidentally sharing one connection. General per-instance process/configuration handoff remains deferred.
- The Web Search manifest declares the Integration component as a Tool dependency and maps the action to its MCP tool. Its provider declaration has single cardinality. The generic architecture permits multiple configured instances, but the current connection launcher/manager is component-scoped and does not yet carry per-instance launch configuration.

These were real dispatch-wiring gaps, not evidence that the standalone selection/tracker foundations were absent. The current slice wires those foundations into dispatch without changing the accepted Slice 03 chat path.

## 4. Scope

### In scope

1. Trace how installed component manifests are converted into the authoritative `ComponentCatalog` used for Tool readiness and Integration selection.
2. Trace how Integration instance records are created, persisted, enabled/disabled, and associated with component configuration; determine the smallest application-owned provisioning seam needed by the current package and future multiple-instance components.
3. Wire global and conversation-specific selection resolution into the existing authorized declared-action dispatch path.
4. Ensure the action's mapped Integration target is an exact declared dependency of the Tool component. Preserve fail-closed behavior for missing, invalid, stale, disabled, or ambiguous selection.
5. Acquire an Integration usage lease for the selected instance before connection use and release it on every success, MCP error, validation error after acquisition, and exception path.
6. Preserve the current component-scoped connection manager for the Web Search Integration, whose declared instance cardinality is single. Fail closed for a component declaring multiple instances rather than routing distinct instances through one connection.
7. Verify concurrent calls, connection reuse, and stop behavior. An in-flight call must not lose its connection or instance lease; normal instance removal must not race a new acquisition.
8. Verify MCP adapter behavior against the existing declared Tool/action contract. Keep schema validation and normalized result/error behavior at the application boundary.
9. Add focused regression tests for dispatch selection, lease lifecycle, concurrent invocation/stop, and adapter error propagation.

### Out of scope

- Integration settings UI or chat selection UI.
- General multi-instance Integration process launch/configuration handoff. Components declaring multiple instances must fail closed until the connection runtime is instance-aware; the current Web Search component declares single cardinality.
- Chat-specific configuration-value overlays, which remain separately deferred in the permanent architecture.
- New Integration strategies or MCP transports.
- Changing the Web Search model-facing Tool/action schema or the accepted SearXNG package architecture.
- Package update/uninstall transactions, full API shutdown/restart hardening, or permanent documentation retirement; those remain Slice 06.
- Reworking unrelated plugin runtime, authorization, approval, event persistence, or Worker/Scheduler behavior.

## 5. Implementation sequence

- [x] Audit the selection/tracker/config-store foundations and the current API dispatch/connection-manager call path.
- [x] Build an application component catalogue using installed component declarations and live managed-Service readiness.
- [x] Persist/resolve the current single-cardinality Integration instance; create its `default` instance record on first authorized invocation when absent.
- [x] Resolve the declared Tool dependency using chat override → global default → exactly-one automatic selection.
- [x] Acquire/release the selected instance lease around the complete MCP action invocation, including MCP error and exception paths.
- [x] Preserve the component-scoped connection for the current single-cardinality Web Search Integration and fail closed for multiple-cardinality or missing-cardinality declarations.
- [x] Make instance creation/reconfiguration use the same tracker→store lock order as leases/removal, preventing mutation/removal races.
- [x] Make normal connection stop consult the active-use tracker for the exact instance bound to the connection; it refuses to stop while that selected instance is leased.
- [x] Add focused dispatch, lease/reconfiguration, lease-aware stop (including a non-default instance ID), and in-flight connection-stop concurrency tests.
- [x] User-run focused tests: 57 passed across four focused Integration modules.
- [x] Chat Tool integration regression: 14 passed in `tests/test_plugin_chat_tool_loop_integration.py`.
- [x] Re-ran installed Web Search through an authenticated real-model chat request after dispatch changes; `web-search.search` completed successfully, SearXNG returned three findings, and the model completed the turn.

## 6. Acceptance criteria

- The real Tool invocation path uses the same deterministic selection rules already defined and tested by the Integration domain for the current single-cardinality Web Search component.
- An action cannot invoke an Integration component that is not an exact declared dependency of its Tool.
- Chat override wins over global default; global default wins over automatic selection.
- Exactly one eligible instance is selected automatically; zero is unavailable; multiple require explicit selection.
- Invalid explicit selection fails closed and never falls back to another instance.
- A lease is held for the complete operation and released exactly once on all terminal paths.
- Concurrent operations maintain correct usage counts; normal instance removal and reconfiguration are blocked while an operation is active and cannot race a new acquisition.
- A connection is not closed while one of its calls is in flight. A component declaring multiple instances is rejected rather than silently sharing the current component-scoped connection.
- Existing MCP protocol errors, `isError` content, Tool result normalization, authorization, approval, and durable event behavior remain intact.
- The existing one-instance Web Search package continues to work through real chat Tool invocation.
- Focused tests cover the application wiring and concurrency behavior; no unrelated broad test-suite cleanup is included.
- Post-dispatch real-model acceptance confirms the model-facing Tool call, authorized instance resolution, active-use lease, MCP/SearXNG result return, and completed chat turn.

## 7. References

- [Integration Connections parent task](TB_INTEGRATION_CONNECTIONS_TEMP.md)
- [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md), especially Integration components/instances and Tool invocation
- `vramd/plugins/integrations.py`
- `vramd/plugins/integration_config.py`
- `vramd/plugins/integration_connections.py`
- `vramd/api/server.py::_invoke_declared_tool_action`
- `tests/test_plugin_integrations.py`
- `tests/test_plugin_integration_config.py`
- `tests/test_plugin_integration_connections.py`
- `tests/test_plugin_chat_tool_loop_integration.py`


## 8. Implementation notes

- API dispatch now builds a component catalogue from installed manifests. Service components count as ready only when their committed managed Service provider has a live endpoint.
- For a single-cardinality Integration with no saved instance record, the application persists a `default` instance record. The selected instance is then resolved with the existing chat/global/automatic precedence.
- The selected instance lease spans the MCP call and is released on success, `isError`, or exception. The `IntegrationConfigStore` exposes component-scoped inventory and a lease context manager; unrelated unavailable Integration components no longer invalidate selection for the target component.
- Instance writes now coordinate through the usage tracker before the store lock, matching lease/removal lock order. Reconfiguration is blocked during active use.
- The MCP connection manager is bound to the selected instance reference and consults the same usage tracker before normal stop, so an operation that has acquired its instance lease cannot lose its process before or during MCP dispatch. The connection's own lock also makes close wait for an in-flight protocol call.
- The MCP connection manager remains component-scoped because the current Web Search Integration declares `cardinality: single`. Multiple-cardinality integrations fail closed until process launch and configuration are instance-aware; no false support is claimed.
- Focused tests added: `tests/test_plugin_integration_dispatch.py`, lease/reconfiguration coverage in `tests/test_plugin_integration_config.py`, and in-flight connection-stop coverage in `tests/test_plugin_integration_connections.py`.


## 9. Final acceptance record

The user authenticated the Web Search Integration and submitted a fresh real-model chat request: “Search the web for the latest developments in SearXNG and summarize the three most relevant findings. Include source links.” The `web-search.search` action completed successfully with `query="SearXNG"`, `engines=["google"]`, and `language="en"`. SearXNG/MCP returned three findings, including the upstream GitHub project, SearXNG documentation, and a Wikipedia overview; the model received the result and completed the turn. This verifies the Slice 04 dispatch changes on the installed real-model path. The quality/depth of the model's summary is not an Integration dispatch acceptance criterion.
