# Integration Connections — Slice 06: Package Lifecycle and Recovery Verification (Temporary)

**Status:** Ready for implementation. Slice 05 is accepted; this checkpoint owns the remaining installed-package lifecycle and permanent documentation reconciliation.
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

- [ ] Audit current package/provider/Service/Integration lifecycle code and the relevant test inventory.
- [ ] Write down the observed lifecycle state transitions and ownership/retention boundaries before modifying implementation.
- [ ] Run focused baseline tests for package install, provider publication, Service activation, Integration connection lifecycle, and startup/shutdown.
- [ ] Verify Service → Integration → Tool activation and readiness ordering on the installed Web Search package.
- [ ] Verify update staging, successful publication, failure rollback, and preservation of the prior working installation.
- [ ] Verify shared-provider consumer retention and active-lease blocking.
- [ ] Verify uninstall cleanup versus retained Service data/configuration/credentials.
- [ ] Verify restart recovery and shutdown/reaping behavior.
- [ ] Fix only concrete failures found by these checks and add focused regression coverage.
- [ ] Run the focused acceptance suite and record exact commands/results supplied by the user.
- [ ] Reconcile permanent Toolbox documentation and update the parent task index/progress.
- [ ] Mark Slice 06 accepted, then retire the parent and temporary slice documents when their useful evidence is reconciled.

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
