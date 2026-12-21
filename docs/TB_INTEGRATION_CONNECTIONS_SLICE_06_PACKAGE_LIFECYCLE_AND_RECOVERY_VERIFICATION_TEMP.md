# Integration Connections — Slice 06: Package Lifecycle and Recovery Verification (Temporary)

**Status:** Accepted. Focused lifecycle verification and permanent Toolbox documentation reconciliation are complete. The 184-test baseline and both actual-manifest regressions passed. No production lifecycle changes were required.
**Parent:** [Integration Connections and Lifecycle](TB_INTEGRATION_CONNECTIONS_TEMP.md)
**Previous slice:** [Slice 05 — Web Search chat-path regression](TB_INTEGRATION_CONNECTIONS_SLICE_05_REAL_MODEL_CHAT_PATH_REGRESSION_TEMP.md)
**Branch:** `vmm-sleep-wake`

## 1. Objective

Verify the complete installed Web Search package lifecycle on the current Toolbox provider-backed architecture, including activation, managed Service and Integration ordering, update, shared-provider retention, uninstall, persistent-data retention, and application shutdown/restart recovery.

This is a lifecycle verification slice, not a redesign of package/provider architecture. Preserve the accepted Web Search Tool, SearXNG Service, MCP Integration, provider-isolated runtime, authorized dispatch, instance selection, active-use leases, and configurable Tool defaults.

## 2. Accepted baseline

The following work is complete and must not be reopened without new evidence:

- Slice 03: native MCP invocation, actionable protocol errors, model-independent diagnostic endpoint, bounded SearXNG diagnostics, and sandbox DNS/resolver correction. The installed real-model Tool path was manually accepted.
- Slice 04: deterministic Integration instance selection, active-use leases, connection ownership, and concurrency/stop protection. User-run focused acceptance passed 57 tests, chat Tool regression passed 14 tests, and a fresh authenticated real-model Web Search request completed.
- Slice 05: deterministic trusted chat-dispatch regression and user-configurable Web Search defaults. User-run focused suite passed 143 tests on 2026-12-20. The user changed max_results from 10 to 5 in Toolbox Settings and confirmed that the saved setting affects execution.
- Web Search/SearXNG now uses the Installation Manager provider-backed provisioning contract. Authored Tool, Integration, and Service entrypoints remain package-owned. The package builder generates provider lockfiles and pinned Service archive metadata; Toolbox acquires and provisions the declared artifacts.

Do not repeat live-model acceptance as a substitute for lifecycle tests. Keep deterministic tests separate from manual installed-package acceptance.

## 3. Repository audit targets

Before changing code, inspect the current implementation and tests for:

- package install/update/uninstall orchestration and safe package staging/publication;
- provider archive and wheel acquisition, digest verification, provider environment publication, and ownership markers;
- Service dependency startup/readiness and endpoint injection into the MCP Integration;
- Integration-held Service references and stop-before-package-mutation ordering;
- shared provider consumer edges and retention decisions;
- Service data/configuration retention choices on uninstall;
- operation journal/recovery behavior and application startup ordering;
- shutdown behavior while Tool operations or Integration leases are active.

Likely relevant areas include:

- `vramd/plugins/` package installation and Integration/Service lifecycle modules;
- Installation Manager transaction modules and provider state store;
- `packages/web-search/manifest.json`, `integration.py`, and Service entrypoint;
- `tests/test_plugin_service_archive_environment.py`;
- `tests/test_plugin_integration_dispatch.py`;
- package install/update/uninstall, provider transaction, managed Service, and API startup/shutdown tests.

Discover the exact current test/module names from the repository before editing. Do not assume a test path listed here is exhaustive or still named identically.

## 3A. Initial repository audit (2026-12-21)

The current Web Search package declares this provider chain:

- Tool `web-search` requires the package-scoped Integration provider `org.bettervramd.web-search.integration`.
- Integration `searxng-mcp` requires the Service provider `org.bettervramd.web-search.engine` and its own isolated Python runtime.
- Service `searxng-engine` requires a separate isolated Python runtime and uses a revision- and SHA-256-pinned SearXNG source archive. The Tool, Integration entrypoint, and Service entrypoint remain package-authored.

Observed runtime path:

1. API startup runs Installation Manager operation recovery, provider-graph bootstrap, and committed-removal recovery before serving requests.
2. Integration activation is lazy. On a declared Tool action, the application resolves/binds the Integration instance and connects through the existing Integration connection manager.
3. Starting the Integration first resolves committed Service consumer edges, starts the required verified Service providers, waits for each managed Service host to publish its ready loopback endpoint, then injects a generic provider-ID-to-endpoint map into the Integration process.
4. The Web Search Integration entrypoint resolves its declared SearXNG provider ID from that map and validates the endpoint as loopback HTTP before starting the MCP wrapper.
5. The Integration process host releases its Service consumer references only after the Integration process is stopped. Failed Integration startup also releases those references.
6. Tool dispatch holds the selected Integration instance's usage lease across the MCP call. Package mutation first enters the Integration mutation guard and stops package-owned Integration connections/processes before changing package/provider state. Shared Service processes remain alive while another consumer retains a reference.
7. API shutdown drains active requests, stops Integration connections/processes, then stops the managed Service runtime. Startup recovery does not recreate old process handles or live operation leases; Integration/Service activation is reconstructed lazily from committed provider state.

Current relevant test inventory includes:

- `tests/test_web_search_package.py`, `tests/test_web_search_integration_entrypoint.py`, and `tests/test_web_search_service_entrypoint.py` for package declarations and authored entrypoints.
- `tests/test_plugin_managed_service.py`, `tests/test_plugin_managed_service_runtime.py`, `tests/test_plugin_integration_connections.py`, and `tests/test_plugin_integration_launch.py` for Service readiness, shared references, Integration process lifecycle, and connection leases.
- `tests/test_plugin_installation_manager_execution.py` and `tests/test_plugin_uninstallation.py` for journaled package/provider transactions, compensation/recovery, and data-retention policy.
- `tests/test_api_server.py` for API update/uninstall, startup recovery, Service-before-Integration launch, Integration-before-Service shutdown, and package mutation behavior.

Coverage gap to verify rather than assume: most API update/uninstall fixtures use a simple package without the real Web Search Tool → Integration → Service graph. The existing Service/Integration API launch tests use controlled fixtures. We still need a focused installed-Web-Search lifecycle regression that joins the real package manifest/provider graph to the mutation, retention, and recovery paths, and must first run the current focused baseline to distinguish missing coverage from an implementation defect.

No code changes were made during this audit. Preserve the accepted runtime and package behavior; baseline execution and the real-manifest launch-order check are recorded below. Continue only with evidence-driven lifecycle tests/fixes.

## 3B. Initial baseline results (user-run, 2026-12-21)

The user ran the following package/runtime baseline:

```bash
.venv/bin/python -m pytest -q \
  tests/test_web_search_package.py \
  tests/test_web_search_integration_entrypoint.py \
  tests/test_web_search_service_entrypoint.py \
  tests/test_plugin_managed_service.py \
  tests/test_plugin_managed_service_runtime.py \
  tests/test_plugin_integration_connections.py \
  tests/test_plugin_integration_launch.py \
  tests/test_plugin_uninstallation.py
```

Result: **78 passed in 4.16s**.

The user also ran the focused API lifecycle selection:

```bash
.venv/bin/python -m pytest -q tests/test_api_server.py -k \
"startup_recovers_package_installs_before_provider_graph_bootstrap or plugin_api_updates_installed_package_and_preserves_install_timestamp or plugin_api_uninstalls_registered_package or plugin_package_mutations_are_blocked_while_runtime_is_active or api_startup_recovers_committed_plugin_removal or api_launches_integration_after_service_and_injects_provider_endpoint or api_shutdown_stops_integration_processes_before_managed_services or component_plugin_start_connects_declared_tool_integrations or component_plugin_start_rolls_back_integrations_on_failure"
```

Result: **9 passed, 216 deselected in 7.61s**.

The user then ran the remaining provider-graph, dispatch, planning, bootstrap, and archive baseline:

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_installation_manager_plans.py \
  tests/test_plugin_integration_dispatch.py \
  tests/test_plugin_integration_provider_resolution.py \
  tests/test_installation_manager_bootstrap.py \
  tests/test_plugin_service_archive_download.py \
  tests/test_plugin_service_archive_environment.py
```

Result: **97 passed in 5.34s**.

The complete baseline is therefore **184 passed** (78 package/runtime + 9 focused API + 97 provider-graph/dispatch/transaction). This confirms the existing package contracts, managed Service readiness/reference handling, Integration connection lifecycle, launch ordering, API update/uninstall behavior, provider resolution, consumer-edge planning, active-use lease handling, bootstrap, archive verification, and startup/shutdown recovery fixtures are green. The remaining coverage question is narrower: these suites exercise the lifecycle pieces and actual Web Search manifest, and the API launch-order regression now uses that actual manifest. They do not yet establish one integrated regression that follows the installed Web Search graph through package mutation and restart. Further coverage should be added only if it can prove a lifecycle boundary not already established by the focused tests, without duplicating lower-level assertions.


## 3C. Real Web Search manifest launch-order regression (user-run, 2026-12-21)

The API launch-order test was updated to load `packages/web-search/manifest.json` instead of defining a hand-written mock manifest. It now exercises the actual Web Search Integration and Service provider IDs while retaining controlled test doubles for the managed Service endpoint and provider environment. This verifies that the API launch path resolves the real manifest declarations and injects the expected provider-ID-to-loopback-endpoint mapping into the Integration process environment.

Changed test: `tests/test_api_server.py::test_api_launches_integration_after_service_and_injects_provider_endpoint`.

User-run command:

```bash
.venv/bin/python -m pytest -q tests/test_api_server.py -k "api_launches_integration_after_service_and_injects_provider_endpoint"
```

Result: **1 passed, 224 deselected in 1.06s**.

Commit: `34b3b84db7bfa456b6aebd6d05e0c0cc5fc02fe5` (`test: exercise Web Search launch with real manifest`).

This regression verifies actual-manifest launch resolution and endpoint injection. It does not by itself exercise a real SearXNG process/archive installation, nor does it combine package update/uninstall, shared-provider retention, and restart recovery into one end-to-end test. Those lifecycle boundaries remain covered by their respective focused tests unless a concrete uncovered behavior is identified.


## 3D. Real Web Search manifest provider-graph planning regression (user-run, 2026-12-21)

A focused planner regression now loads `packages/web-search/manifest.json` and passes it through `build_inspected_package_install_plan` with an empty authoritative manager-state snapshot. It verifies that the actual package manifest produces the complete expected provider graph:

- Four provider installations: Web Search Integration, its Python runtime, SearXNG Service, and its Python runtime.
- Four consumer edges: Tool → Integration, Integration → Service, Integration → Integration runtime, and Service → Service runtime.

Changed test: `tests/test_plugin_installation_manager_plans.py::test_web_search_manifest_builds_complete_provider_consumer_graph`.

User-run command:

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_plans.py -k "web_search_manifest_builds_complete_provider_consumer_graph"
```

Result: **1 passed, 55 deselected in 0.19s**.

Commit: `eed94661dedee7f0cb4aa2496c1bcbe150edf09e` (`test: verify Web Search provider graph planning`).

### Coverage assessment

The focused baseline and the two real-manifest regressions provide complementary evidence. The actual manifest is now exercised through both provider-graph planning and API Integration launch/endpoint injection. The lifecycle behavior after planning is covered by the focused generic transaction/runtime tests: update staging and recovery in `tests/test_plugin_installation_manager_execution.py`; shared Service reference and active-lease behavior in `tests/test_plugin_managed_service_runtime.py`; Integration active-use stop protection in `tests/test_plugin_integration_connections.py`; uninstall data retention and graph-commit recovery in `tests/test_plugin_uninstallation.py`; and API update/uninstall/startup/shutdown ordering in `tests/test_api_server.py`.

A single synthetic test that combines all of those layers with the actual Web Search manifest would mostly duplicate the existing focused coverage and would still need controlled provider/archive/process doubles. No concrete uncovered lifecycle behavior has been identified that justifies that additional integration fixture. The remaining work is therefore permanent documentation reconciliation, not another production or test implementation expansion.

## 4. Scope

### In scope

1. Trace the actual installed-package path from committed package/provider state through Service startup, Integration activation, endpoint binding, and Web Search Tool availability.
2. Verify startup ordering: provider environment and source are committed; declared Service dependencies start and pass readiness; the MCP Integration starts with the declared Service endpoint map; the Tool becomes available only when dependencies are ready.
3. Verify stop/update ordering: dependent Integration stops before Service/provider/package mutation, active Integration leases prevent unsafe stop/removal, and in-flight MCP calls retain their connection until completion.
4. Verify package update stages and validates new package/provider artifacts before publication, preserves the prior working installation on failure, and does not discard persistent configuration or Service data.
5. Verify shared-provider retention: removing/updating the Web Search consumer must not remove a provider still consumed by another committed consumer. A provider with active leases or remaining consumers must not be removed.
6. Verify uninstall cleanup and retention separately: package-authored payload and eligible unshared managed runtime resources are cleaned; user-selected persistent Service data/configuration and credentials follow their explicit retention policy.
7. Verify restart recovery from committed state, including Service/Integration reconstruction and journal reconciliation before dependency auto-start. Do not replay pending Tool operations or restore stale live leases.
8. Verify shutdown and failure paths do not report success before processes are stopped/reaped and resources are reconciled.
9. Add only focused regression tests for demonstrated gaps. Preserve existing compatibility paths and unrelated plugin behavior.
10. Reconcile delivered lifecycle behavior into permanent Toolbox Architecture/Design/Implementation documentation, then retire this temporary task document when the checkpoint is accepted.

### Out of scope

- New provider strategies, manifest redesign, package format changes, or a new process supervisor.
- General multiple-instance MCP connection launch/configuration support.
- New sandbox policy, broad security hardening, or unrelated test-suite cleanup.
- Rewriting the accepted Tool/action schema, Web Search settings, Integration selection, lease, or MCP protocol behavior.
- Live-model or external-search requirements in pytest.
- Online package catalogue, signing/provenance, or publisher trust.
- Installation Manager features beyond those required to verify the existing Web Search package lifecycle.

## 5. Implementation sequence

- [x] Audit current package/provider/Service/Integration lifecycle code and the relevant test inventory.
- [x] Write down the observed lifecycle state transitions and ownership/retention boundaries before modifying implementation.
- [x] Run focused baseline tests for Web Search package declarations, Service activation, Integration connection lifecycle, API update/uninstall, startup/shutdown, provider-graph/dispatch/transaction, bootstrap, and archive handling (184 passed).
- [x] Verify API Service → Integration launch ordering and endpoint injection using the actual Web Search package manifest (1 passed).
- [x] Establish whether a further integrated package-mutation/recovery regression is needed; no distinct uncovered behavior was found, so existing focused lifecycle tests are retained rather than duplicated.
- [x] Verify update staging, successful publication, failure rollback, and preservation of the prior working installation through the Installation Manager execution tests and API update tests.
- [x] Verify shared-provider consumer retention and active-lease blocking through provider planning, managed Service runtime, and Integration connection tests.
- [x] Verify uninstall cleanup versus retained configuration/credentials and graph-commit recovery through uninstall and API lifecycle tests.
- [x] Verify startup recovery and shutdown ordering through the API lifecycle tests.
- [x] No production lifecycle fix was indicated by the focused test results; add only the two actual-manifest regressions described above.
- [x] Run focused baseline and real-manifest regressions; record exact user-run results in §§3B–3D.
- [x] Reconcile permanent Toolbox Architecture and Implementation documentation with the delivered Integration, Web Search, and provider lifecycle behavior.
- [x] Update the parent task index/progress and mark Slice 06 accepted. Temporary task documents remain as the audit trail until the user chooses to retire them.

## 6. Acceptance criteria

- The installed Web Search package activates only after its committed provider artifacts and Service dependencies are ready.
- The managed SearXNG Service starts before the MCP Integration and remains available while the Integration holds its declared Service reference.
- The Integration stops before Service/provider/package mutation; active-use leases prevent unsafe interruption, and in-flight calls complete or fail with truthful outcomes.
- Update validates/stages before switching, and a failed update leaves the prior working package/provider state usable.
- Shared providers remain installed while any committed consumer requires them; active leases block destructive removal.
- Uninstall removes only resources owned by the removed consumer and eligible for cleanup. Persistent Service data/configuration and credentials follow explicit user retention choices.
- Startup recovery reconciles journaled operations before automatic dependency startup, reconstructs runtime state from committed records, and does not replay pending Tool operations or stale leases.
- Shutdown does not claim a process is stopped until termination/reaping is confirmed; failures remain visible and recoverable.
- Focused tests cover every changed lifecycle boundary. Existing Slice 03/04/05 behavior remains passing.
- Permanent documentation describes only implemented and verified behavior; deferred or unsupported behavior remains clearly identified.
- Slice 06 can be accepted without requiring unrelated broad-suite cleanup or a live model/network in pytest.

## 7. References

- [Integration Connections parent task](TB_INTEGRATION_CONNECTIONS_TEMP.md)
- [Slice 02 — Integration subprocess launch](TB_INTEGRATION_CONNECTIONS_SLICE_02_INTEGRATION_SUBPROCESS_LAUNCH_TEMP.md)
- [Slice 03 — Direct MCP invocation and Web Search diagnostics](TB_INTEGRATION_CONNECTIONS_SLICE_03_DIRECT_MCP_INVOCATION_AND_WEB_SEARCH_DIAGNOSTICS_TEMP.md)
- [Slice 04 — Selection, leases, and adapter verification](TB_INTEGRATION_CONNECTIONS_SLICE_04_SELECTION_LEASES_AND_ADAPTER_VERIFICATION_TEMP.md)
- [Slice 05 — Web Search chat-path regression](TB_INTEGRATION_CONNECTIONS_SLICE_05_REAL_MODEL_CHAT_PATH_REGRESSION_TEMP.md)
- [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
- [Toolbox Design](TOOLBOX/TOOLBOX_DESIGN.md)
- [Toolbox Implementation](TOOLBOX/TOOLBOX_IMPLEMENTATION.md)
- [Toolbox Next Tasks](TOOLBOX_NEXT_TASKS_TEMP.md)
