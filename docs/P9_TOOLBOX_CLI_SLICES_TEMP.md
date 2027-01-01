# P9 — Full Toolbox CLI parity slices

**Branch:** `vmm-sleep-wake`  
**Status:** ARCHITECTURE CORRECTION REQUIRED · STANDALONE CLI IMPLEMENTATION IN PROGRESS  
**Purpose:** Make `vramd toolbox` the terminal administration interface for the existing WebUI Toolbox. P9 must be completed before resuming P6 Slice C3 Tool activation/invocation work.

This is a standalone CLI application surface over shared Toolbox domain services and persistent stores. The CLI and WebUI are independent applications: neither may require the other process, its HTTP API, or its UI to be running. They must reuse the same domain rules and persistence without routing CLI operations through the WebUI API or duplicating business logic. Runtime ownership and cross-process coordination must be explicit and safe.

## 0. Standalone application architecture (blocking prerequisite)

The current P9.1/P9.2 implementation violated the required separation: CLI inventory/runtime status queried the configured WebUI API, while install/update/uninstall sent mutations to that API. This made the CLI unusable for live Toolbox operations when the WebUI application/API was stopped. The CLI command dispatcher already supports standalone Toolbox commands; the service adapter was the wrong part.

**Required architecture:**
- `vramd toolbox` must execute locally in the CLI process. It must not send requests to `api_host`, require `api_enabled`, use the WebUI API key, or require the WebUI/API process.
- Extract Toolbox domain operations from `BetterVRAMdAPI` into reusable application services. The API becomes an HTTP adapter over those services; the CLI calls the same services directly. Neither interface calls the other.
- Both interfaces continue to use the same registries, package roots, Installation Manager journal, Integration configuration, Tool settings, and sandbox-policy stores. No parallel CLI-only configuration or transaction format.
- Package install/update/uninstall planning, provider resolution, journaled transactions, rollback, recovery, cleanup, runtime mutation guards, Integration leases/barriers, and credential/configuration retention must remain in shared domain services. Do not copy route logic into CLI handlers.
- Runtime ownership must not be inferred from a missing HTTP response or fabricated from persisted settings. Define an explicit local runtime owner and cross-process coordination so concurrent CLI/WebUI use cannot start duplicate package hosts or mutate a package while another owner is using it. Preserve package-level dependency lifecycle and Force Shutdown guarantees.
- One-shot CLI commands must have truthful lifecycle semantics. In particular, a successful `manage start` cannot be immediately undone merely because the command process exits. Runtime owner lifetime/reattachment and shutdown behavior must be designed and tested before exposing persistent Start/Stop as complete.
- The CLI may still offer offline package build/inspection and read-only persisted inventory when no runtime owner is active. Runtime state that cannot be observed locally must be labelled unknown, never fetched from the WebUI API.

**Implementation sequence:**
1. P9.0.1: extract shared Toolbox package-management domain service and remove CLI HTTP dependency for install.
2. P9.0.2: extract update/uninstall transaction planning, dependency graph changes, journaling, and data cleanup into the shared local service. API and CLI adapters must supply lifecycle safety guards; do not bypass them during extraction.
3. P9.0.3: establish standalone runtime ownership and cross-process coordination for Plugin, Integration, and Managed Service processes, then connect CLI update/uninstall to the local service without the WebUI API.
4. P9.0.4: route API and CLI adapters through the shared services; remove Toolbox CLI API clients and API preflights.
5. Revalidate P9.1 inventory/readiness and all P9.2 lifecycle commands without starting the WebUI.

### P9.0.1 — Shared local package installation service
<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added `vramd/plugins/package_management.py` as the shared package-install domain service. It owns package inspection, dependency/provider planning, journal creation, transaction execution, recovery and provider-graph bootstrap.
- Added `installation_manager_lock.py`, using an OS-level advisory lock beside the canonical Installation Manager state file. API startup recovery/bootstrap and package installation use the same lock, preventing two independent processes from concurrently running the install transaction or its startup recovery.
- The API install endpoint is now an HTTP adapter over this service. The CLI calls the service directly and does not read API host/auth settings, send HTTP requests, or require the WebUI/API process for installation.
- The CLI's read-only inventory, `manage list/show/components`, and Integration list/show no longer query the WebUI API. Runtime state and live component readiness are explicitly unknown in this offline inventory view; persisted Integration enabled state remains distinct from process readiness.
- Removed the CLI's obsolete SSE install client. API SSE remains only the WebUI transport; the shared service reports progress through a callback.
- Added `tests/test_package_management_service.py` for local transaction orchestration, blocked dependency plans, recovery/bootstrap, and symlink rejection. Updated CLI tests to assert no WebUI API request is made by inventory or install.
- User validation: `.venv/bin/python -m pytest tests/test_package_management_service.py tests/test_cli_toolbox_inventory.py tests/test_cli_toolbox_package.py tests/test_api_server.py` → **316 passed in 292.49s** (Python 3.14.4, pytest 9.2.0).
- P9.0.1 acceptance is complete. P9.0.2.1 has moved package update planning and execution into the shared service; CLI update remains API-backed until P9.0.3 provides standalone lifecycle guards. Uninstall extraction is next in P9.0.2.2.
### P9.0.2.2 — Shared uninstall transaction and dependency-graph removal
<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added `PackageManagementService.prepare_package_removal()` to own removal preview planning, provider ownership resolution, dependency/active-reference checks, durable operation creation, and the transition to `applying`.
- Added `PackageManagementService.commit_package_removal_graph()` to own the atomic graph-removal commit, including consumer-edge release, provider/resource cleanup decisions, retained-resource detachment, user-intent cleanup, expected graph digest validation, and quarantine path/identity journaling.
- The API's `_prepare_plugin_removal()` and `_commit_plugin_removal_graph()` are now thin adapters over the shared service. Removed the duplicate API-owned provider-ownership resolver.
- Added `PackageManagementService.uninstall_package()` to own the complete journaled uninstall orchestration: recovery/bootstrap, removal planning, dependency graph commit, quarantine/registry removal through the existing safe uninstaller, configuration/credential cleanup, Managed Service dependency release callback, and complete versus cleanup-pending journal outcomes.
- The API DELETE route now delegates the transaction to this shared service. It retains the live Plugin `mutation_guard` and Integration mutation barrier around the call, and supplies active Managed Service references plus the dependency-release callback. The CLI is not connected yet because it still needs the P9.0.3 cross-process runtime guard.
- The service takes the canonical Installation Manager advisory lock across the full uninstall orchestration, in addition to the package-root lock used by the low-level quarantine transaction.
- Added service tests for successful orchestration, graph commit callback, Managed Service release, and committed-failure cleanup-pending reconciliation. Existing API uninstall integration tests exercise the new service-backed route.
- **User validation pending.** Next: implement P9.0.3 runtime ownership and cross-process safety before CLI update/uninstall are switched to local execution.

### P9.0.2.1 — Shared package update transaction service
<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added `PackageManagementService.update_package()`. It validates the replacement package source, recovers/bootstrap the canonical Installation Manager state, validates the installed package and strictly newer matching replacement, resolves provider ownership, previews removal against active Managed Service references, builds the immutable replacement plan, journals it, and executes the existing journaled update transaction.
- Moved the provider-ownership snapshot logic from the API facade into the shared package-management service so update planning is not dependent on `BetterVRAMdAPI`.
- The WebUI API update handler now delegates planning and transaction execution to the shared service. It still owns the active Plugin runtime mutation guard and Integration mutation barrier around the operation; these guards are not bypassed.
- Added service tests for successful update orchestration, dependency/active-use blocking, and replacement-plan blocking.
- CLI update remains API-backed for now. It must not be switched to the local service until P9.0.3 provides a standalone runtime/lifecycle guard with cross-process coordination. This avoids silently updating package files while a separate WebUI-owned Plugin/Integration/Service process may still be using them.
- User validation: `.venv/bin/python -m pytest tests/test_package_management_service.py tests/test_api_server.py` → **294 passed in 277.98s** (Python 3.14.4, pytest 9.2.0). The user also completed a live CLI installation of `mock.integration.tool` v0.1.0 through provider resolution, staging, publishing, and registration.
- P9.0.2.1 acceptance is complete. P9.0.2.2 is now extracting shared uninstall planning and dependency-graph removal.

## 1. WebUI and backend audit

The WebUI Toolbox has three administration areas:

- **Manage:** installed package inventory, package runtime state and lifecycle, package installation/update/uninstall, component disclosure, per-Tool Auto-start, and package Force Shutdown.
- **Settings:** global Auto-start master; per-Tool global availability, per-Tool Auto-start, any-chat authorization, Tool-result summarisation preference, and manifest-declared Tool configuration; plus global and per-plugin package-runtime sandbox policy.
- **Integrations:** installed Integration component readiness, named connection/instance management, schema-driven non-secret configuration, enabled state, cardinality, and global Tool → Integration connection defaults.

The existing API/domain surface is sufficient for these capabilities. Principal implementation locations:

| Responsibility | Existing owner |
|---|---|
| CLI entry point and current package builder | `vramd/cli/toolbox.py` |
| WebUI Toolbox presentation | `vramd/web/app.js`, page/navigation shells in `vramd/web/index.html` |
| API integration/facade | `BetterVRAMdAPI` in `vramd/api/server.py` |
| Package build/inspection | `vramd/plugins/package_builder.py`, `package.py` |
| Package discovery/registry/lifecycle | `discovery.py`, `registry.py`, `installation.py`, `transaction.py`, `updates.py`, `uninstallation.py` |
| Package runtime and component readiness | `runtime_service.py`, component catalogue/readiness in `components.py` and API |
| Tool settings and availability | `tool_availability.py`, `configuration.py`, `config_schema.py`, `tool_summary_preferences.py` |
| Integration instances, configuration, and selection | `integrations.py`, `integration_config.py`, `integration_connections.py` |
| Package-runtime sandbox policy | `sandbox_policy.py`, `sandbox_policy_store.py` |
| Existing regression coverage | `tests/test_toolbox_navigation.js`, `tests/test_cli_toolbox_package.py`, and the focused `tests/test_plugin_*.py` suites |

### 1.1 Existing API contract inventory

**Package and Manage**

| Operation | Existing API |
|---|---|
| List registered packages and orphan directories | `GET /v1/plugins` |
| Inspect installed package | `GET /v1/plugins/{plugin_id}` |
| Runtime snapshot / one package runtime | `GET /v1/plugins/runtime`, `GET /v1/plugins/{plugin_id}/runtime` |
| Component dependency/readiness catalogue | `GET /v1/plugins/components` |
| Install package | `POST /v1/plugins/install` |
| Update package | `PUT /v1/plugins/{plugin_id}/package` |
| Uninstall package with retain/delete data policy | `DELETE /v1/plugins/{plugin_id}` |
| Start / stop package runtime | `POST /v1/plugins/{plugin_id}/start`, `POST /v1/plugins/{plugin_id}/stop` |
| Dependent-component Force Shutdown | `POST /v1/plugins/{plugin_id}/force-shutdown` |

The current CLI already supports `vramd toolbox package SOURCE_DIR --output FILE [--force]`. Preserve it as a backwards-compatible build alias. The explicit `package build` form may be added for consistency with the nested command tree. Add `package inspect PACKAGE_FILE` using the existing read-only package inspector; inspection must not extract or execute package code. Manage Start/Stop remains package-level: the WebUI does not expose independent component Start/Stop controls. Integration instance enablement is a configuration state, while Integration and Service process startup is owned by the existing dependency/lifecycle services.

**Settings**

| Capability | Existing API / owner |
|---|---|
| Read/update global Auto-start master | `GET/POST /v1/plugins/settings` |
| Read Tool inventory and readiness | `GET /v1/plugins/tools` |
| Global Tool availability | `POST /v1/plugins/tools/availability` with `enabled` |
| Per-Tool Auto-start | `POST /v1/plugins/tools/auto-start`; owner updates the reserved `bettervramd_auto_start_tools` key while preserving other plugin config |
| Manifest-declared Tool settings | Same full-object plugin config API, validated against manifest `config_schema` |
| Any-chat authorization | `POST /v1/plugins/tools/any-chat-authorization` |
| Tool-result summarisation preference | `POST /v1/plugins/tools/summary-preference` |
| Global/per-plugin package-runtime sandbox policy | `GET/PUT /v1/plugins/sandbox-policy`, `PUT/DELETE /v1/plugins/{plugin_id}/sandbox-policy` |

Any-chat authorization is a consequential setting: it permits that Tool's actions in any chat without a separate approval prompt. The CLI must explain this effect in help and confirmation/feedback, and must preserve the existing authorization service semantics.

Tool configuration is schema-driven and non-secret. Updates must preserve unrelated plugin configuration fields and use the existing validation contract. Summary preference must support restoring the manifest default, not only forcing enabled/disabled.

Sandbox settings apply to package-level Tool runtimes only. They do not configure Integration or Managed Service process policies. Preserve the existing supported fields, inheritance, effective-policy reporting, and limitations; do not imply that CPU-time limits are CPU quotas or that delegated cgroup limits are enforced where they are not.

**Integrations**

| Capability | Existing API |
|---|---|
| List Integration component readiness and configured instances | `GET /v1/plugins/integrations/instances` (optional paired plugin/component filters) |
| Create named connection/instance | `POST /v1/plugins/integrations/instances` |
| Inspect / update / delete an instance | `GET/PUT/DELETE /v1/plugins/integrations/instances/{plugin_id}/{component_id}/{instance_id}` |
| List global Tool → Integration defaults | `GET /v1/plugins/integrations/selections` |
| Set / clear a global default | `POST/DELETE /v1/plugins/integrations/selections` |

The API derives Integration type, schema, readiness, and cardinality from the installed manifest. Connection configuration is validated against the declared schema. Enable/disable is an instance update, not a separate lifecycle process command. Active-use leases block unsafe update/removal. Global selection accepts only eligible enabled, valid instances; automatic selection is allowed only when exactly one eligible instance exists.

The existing WebUI also has **chat-specific** Integration selection and configuration overlays. Those live in Chat → Configure and are explicitly not part of global Toolbox administration. Do not expose them under P9.

Credential values are not ordinary Integration configuration. The application stores opaque credential bindings and delivers secret values through the native credential channel. The current Toolbox Integrations UI does not expose a general credential CRUD surface. Do not add command-line secret arguments, print credential values/references, or invent credential subcommands as part of this parity pass.

## 2. CLI command map

The following is the target command structure. Names are user-facing; internal plugin/component/instance identifiers may be accepted where needed to disambiguate administrative targets, but should be shown alongside human-readable names in detailed output.

```text
vramd toolbox
  package SOURCE_DIR --output FILE [--force]   # existing build syntax, retained
  package build SOURCE_DIR --output FILE [--force]
  package inspect PACKAGE_FILE

  manage
    list
    show PLUGIN
    components [PLUGIN]
    install PACKAGE_FILE
    update PLUGIN PACKAGE_FILE
    uninstall PLUGIN [--keep-data | --delete-data]
    start PLUGIN
    stop PLUGIN
    force-shutdown PLUGIN

  integrations
    list [--plugin PLUGIN] [--component COMPONENT]
    show PLUGIN/COMPONENT/INSTANCE
    add PLUGIN/COMPONENT --instance INSTANCE [--config-file FILE]
    update PLUGIN/COMPONENT/INSTANCE [--config-file FILE] [--enable | --disable]
    enable PLUGIN/COMPONENT/INSTANCE
    disable PLUGIN/COMPONENT/INSTANCE
    remove PLUGIN/COMPONENT/INSTANCE
    defaults
      list
      set TOOL INTEGRATION INSTANCE
      clear TOOL INTEGRATION

  settings
    show
    auto-start enable | disable
    tools list
    tools enable TOOL
    tools disable TOOL
    tools auto-start enable TOOL
    tools auto-start disable TOOL
    tools config show TOOL
    tools config set TOOL KEY JSON_VALUE
    tools summary enable TOOL
    tools summary disable TOOL
    tools summary default TOOL
    tools any-chat-authorization enable TOOL
    tools any-chat-authorization disable TOOL
    sandbox show
    sandbox global set [--network allow|deny] [--process allow|deny] [--environment NAME,...] [--open-files N] [--cpu-seconds N]
    sandbox plugin set PLUGIN [--network inherit|allow|deny] [--process inherit|allow|deny] [--environment inherit|NAME,...] [--open-files inherit|N] [--cpu-seconds inherit|N]
    sandbox plugin reset PLUGIN
```

This command map mirrors the WebUI groups rather than reproducing its visual layout. The sandbox flags above map to the currently exposed policy fields; omitted fields retain their existing value, and plugin-level `inherit` removes that override. Tool and Integration selectors should accept a human-readable name where unique and a `PLUGIN/COMPONENT` selector for unambiguous administration. Before implementing mutating subcommands, define exact argument validation, confirmation behavior, JSON/config-file encoding, and human-readable output in each slice. Complex schema-driven configuration should support a JSON file or a safe interactive prompt; do not force users to encode nested configuration in shell syntax. Secret values must never be accepted as ordinary config fields or exposed in shell history.

The existing CLI package-build command remains compatible. Root help should describe `toolbox` as managing and configuring installed Toolbox packages, Tools, and Integrations, not merely building packages.

## 3. Explicit P9 boundaries

Included:
- All user-facing WebUI Toolbox Manage, Settings, and Integrations capabilities listed above.
- Readiness and dependency explanations that help users understand why a Tool or connection is blocked.
- Safe confirmations for destructive or interruptive package operations.
- Reuse of existing persistent settings and application-owned lifecycle services.

Excluded:
- Conversation History browsing/selection/management.
- Per-chat Tool selection, `-t, --tools` on `run`/ `chat`, and interactive Tool activation. These resume under P6 C3 after P9.
- Per-chat Integration selections and config overlays.
- Chat approval review, Tool activity presentation, and operation-level Cancel/Force Quit. These belong to chat interaction/C3; package/component Force Shutdown in Manage is included.
- New credential CRUD or secret transport surfaces not present in the current WebUI Toolbox.
- Online package catalogues, publisher verification/signing, and deferred provider distribution features.
- VRAM-intensive Tool resource coordination.

## 4. Implementation slices

### P9.1 — Toolbox CLI foundation and read-only inventory
<badge color="warning">REOPENED · STANDALONE ARCHITECTURE PENDING</badge>

- Expand `vramd toolbox` into a nested command namespace while preserving the existing `package` build command.
- Establish a local CLI service adapter over shared Toolbox domain services. Do not call the WebUI API. Runtime ownership must follow P9.0.
- Implement read-only `manage list/show/components`, `integrations list/show`, and `settings show` foundations.
- Provide consistent human-readable names, IDs where needed, status/readiness, and actionable blocker output. Keep ordinary list views concise; use `show` for detailed dependency trees.
- Add command parsing, output, error mapping, and service-adapter tests. No mutations in this slice.

**Implementation and validation:**
- Added read-only `manage list/show/components`, `integrations list/show`, and `settings show` commands while preserving the existing `toolbox package` build syntax.
- Added a standalone read-only service adapter using the existing PluginRegistry/discovery, component catalog, IntegrationConfigStore, ToolAvailabilityStore, ToolSummaryPreferenceStore, and SandboxPolicyStore.
- The adapter does not create an API server, Manager, Plugin runtime, Integration connection, or Managed Service runtime. It reads shared persistent state and displays non-secret Integration configuration only.
- Inventory, package metadata, component declarations, Integration instances, and persisted settings are read locally from the shared stores. These read-only commands do not call the WebUI API.
- Live Plugin/Integration/Managed Service runtime state and runtime-derived readiness are not currently queried by the standalone inventory adapter. They are reported as unknown rather than being inferred from persisted settings or obtained by contacting another application process.
- Integration instance enabled/disabled configuration is displayed separately from component runtime readiness.
- Added focused CLI inventory and active-API adapter tests in `tests/test_cli_toolbox_inventory.py`.
- User validation: `.venv/bin/python -m pytest tests/test_cli_toolbox_package.py tests/test_cli_toolbox_inventory.py` reported **11 passed**.
- User interactively validated the commands from `.venv/bin/python -m vramd shell`: `manage list`, `manage show web.search`, `manage components`, and `integrations list`. The active API correctly reported the Web Search package as running, other listed packages as stopped, and all six component readiness entries as ready.
- Integration list continues to show each saved instance's enabled/disabled configuration separately from its Integration component readiness. Component readiness does not imply that every saved instance is enabled or selected.

**P9.1 remains partially complete.** Offline inventory/settings and package build/inspection are locally available and do not require the WebUI. Live runtime/readiness is intentionally unknown until P9.0.3 establishes a shared runtime-owner/status contract.

### P9.2 — Package build, inspection, and Manage lifecycle
<badge color="info">IN PROGRESS · SLICED</badge>

P9.2 is split so the read-only package tooling can be validated independently from application-owned mutations.

#### P9.2.1 — Package inspection and build command compatibility
<badge color="success">COMPLETE · USER VALIDATED</badge>

- Preserve the exact legacy `vramd toolbox package SOURCE_DIR --output FILE [--force]` syntax.
- Add explicit `vramd toolbox package build SOURCE_DIR --output FILE [--force]` as an equivalent spelling.
- Add read-only `vramd toolbox package inspect PACKAGE_FILE` using `inspect_package`.
- Inspection reports validated package identity, version, declared components/dependencies and archive file inventory. It must not extract files or execute package code.
- Add parser, compatibility, valid-inspection and invalid-package tests.

**Implementation:**
- Added `vramd toolbox package inspect PACKAGE_FILE` using the existing `inspect_package` validator. Output includes package identity/version, declared components and dependencies, and the validated archive-member inventory.
- Added explicit `vramd toolbox package build SOURCE_DIR --output FILE [--force]` while preserving the original `vramd toolbox package SOURCE_DIR --output FILE [--force]` form.
- Inspection reads and validates the archive without extracting files or executing package code.
- Extended `tests/test_cli_toolbox_package.py` for inspection output, explicit build syntax, and invalid archive rejection. The explicit-build fixture was corrected to include a valid Tool component, and help example line breaks were fixed.

**User validation:**
- `.venv/bin/python -m pytest tests/test_cli_toolbox_package.py`: **4 passed**.
- `.venv/bin/python -m vramd toolbox package inspect dist/web-search.bvrplugin`: validated the real Web Search 0.2.3 archive and displayed all three components, dependency edges and nine archive files.
- `.venv/bin/python -m vramd toolbox package --help`: verified both build forms and inspect example render with proper line breaks.

**Acceptance:** both build spellings remain functional and package inspection is read-only, deterministic and uses the same validator as installation.

#### P9.2.2 — Manage install
<badge color="info">LOCAL SERVICE IMPLEMENTED · USER VALIDATION PENDING</badge>

- Add `vramd toolbox manage install PACKAGE_FILE`.
- Invoke the shared local Toolbox package-management service directly. Do not require an active HTTP API or WebUI process.
- Preserve package validation, dependency planning/provider resolution, journaled transactions, rollback, recovery and cleanup in the shared service.
- Report local progress and only report success after the transaction and registry publication are confirmed.
- Keep the 16 MiB package limit and existing transaction semantics; API authentication/SSE are transport concerns and do not belong in the CLI.

**Implementation in progress:**
- Added shared local `PackageManagementService.install_package()`. Both API and CLI adapters call this same domain service; the CLI does not use HTTP/SSE or API authentication.
- The service validates a regular non-linked package source, enforces the 16 MiB limit, hashes and pins the source, runs Installation Manager recovery and provider-graph bootstrap, builds the dependency/provider plan, persists the immutable plan, and executes the existing journaled transaction.
- Added a cross-process Installation Manager advisory lock. API startup recovery/bootstrap and API/CLI install operations use the same lock and canonical state path.
- WebUI installation retains its SSE progress transport, but SSE is now only the API presentation layer. The underlying transaction and progress callback are shared.
- CLI offline inventory no longer calls the API for runtime or readiness. Those fields are explicitly unknown until the standalone runtime-owner slice is implemented.
- Added focused service tests and updated CLI tests to prove local install dispatch and no WebUI API call. User validation is pending.

**Acceptance:** CLI installation runs with the WebUI/API stopped and uses the same package-management domain service and transaction guarantees as WebUI installation.

#### P9.2.3 — Manage update and uninstall
<badge color="warning">API-DEPENDENT · STANDALONE EXTRACTION PENDING</badge>

- Add `manage update PLUGIN PACKAGE_FILE` and `manage uninstall PLUGIN [--keep-data | --delete-data]` through the shared local package-management service, not HTTP endpoints.
- Preserve API-side runtime mutation guards, Integration mutation barriers, dependency/provider ownership planning, leases, rollback, credentials/configuration retention/deletion and cleanup-pending outcomes.
- Require explicit interactive confirmation for uninstall. `--delete-data` is destructive and must never silently default; non-interactive execution must fail closed unless a deliberate confirmation flag is supplied.
- Show cleanup-pending distinctly; do not claim all cleanup completed when the API reports pending work.

**Implementation:**
- The current implementation still uses authenticated `PUT /v1/plugins/{plugin_id}/package` and `DELETE /v1/plugins/{plugin_id}` requests against the active application API.
- This is explicitly temporary and does not satisfy standalone CLI operation. The API handlers still own update/uninstall planning, runtime mutation guards, Integration mutation barriers, leases, rollback, and cleanup.
- Update asks for confirmation because the API may stop the package runtime during replacement. `--yes` is available for deliberate non-interactive use.
- Uninstall defaults to retaining configuration and credentials. Interactive retain-data uninstall requires confirmation; `--delete-data` requires typing the exact Plugin ID. Non-interactive uninstall fails closed unless `--yes` is explicitly supplied. `--delete-data --yes` is therefore an explicit destructive choice.
- Cleanup-pending output distinguishes a committed package removal from unfinished cleanup and includes the cleanup name when provided. The CLI does not implement its own dependency, lease, runtime, configuration or credential cleanup logic.
- Added focused tests for update request construction, uninstall method/path/data policy, update confirmation/output, typed delete-data confirmation, cleanup-pending reporting, and cancellation before API invocation.
- Added a read-only preflight against the active API's installed-package inventory and combined runtime snapshot before update/uninstall. It fails closed if the API or authoritative state is unavailable, the package is not installed, or a component-only package has no runtime entry.
- Update now follows the WebUI gate: allowed while running (the API performs its guarded orderly stop), but blocked during starting/stopping transitions or pending cleanup. Uninstall follows the WebUI gate: only stopped packages with no pending cleanup are allowed. The API mutation guards remain authoritative against races after preflight.
- Regression found after a standalone CLI reinstall: startup replay of an older delete-data uninstall could unregister a newer package with the same plugin ID, then retry old config/credential deletion against the replacement's shared plugin-ID namespace. Recovery now preserves a canonical package directory as a replacement, skips unregistering its registry entry, and can restore a missing registry entry only when a later committed install journal proves the exact directory identity and registry publication. It never touches replacement configuration or credentials. The old removal journal is finalized as complete with outcome `package_removal_cleanup_superseded_by_reinstall` and empty pending work, explicitly recording that cleanup was superseded and shared data retained. A regression test performs a real shared-service install, simulates the stale registry deletion, and verifies recovery restores the entry, preserves replacement data, and does not retry or warn on a subsequent recovery pass.
- The shared `PackageManagementService` retries committed uninstall cleanup during package lifecycle recovery, before install/update planning and before uninstall planning. If cleanup remains pending for the same Plugin ID, update and uninstall remain blocked. A fresh install is permitted only when the old package directory and registry entry are both absent and the removal journal confirms package/quarantine removal committed successfully, with only delete-data cleanup pending. Operations for unrelated Plugin IDs can proceed.
- If a replacement already exists, old delete-data cleanup is superseded rather than replayed against the replacement's shared identity namespace. Both API startup recovery and standalone `PackageManagementService` recovery finalize the old operation as `complete`, with outcome `package_removal_cleanup_superseded_by_reinstall` and no pending work. Configuration and credentials are retained because their generation cannot be distinguished safely. This prevents a permanent cleanup-pending entry and repeated startup warnings without deleting replacement data.
- The standalone recovery path previously left the superseded operation in `cleanup_pending`, causing its own same-Plugin-ID guard to reject the replacement install. It now mirrors API recovery. The install guard now allows only the safe absent-package/absent-registry replacement case after committed removal; update and uninstall remain blocked while cleanup is pending.
- Fixed the removal graph unit-test fixture: `user_intents[].resource_id` is the managed resource identity, so the fixture now uses `resource-1` rather than the unrelated `intent-1` value. The implementation continues to remove only intents attached to cleanup-eligible resources.
- Added tests for cleanup retry, safe replacement installation after committed removal, and same-Plugin-ID update/uninstall blocking, including the Secret Service unavailable case. The user-reported 327-test run predates these latest changes; validation is pending.
- API adapters now return HTTP 409 for the `cleanup_pending` conflict on install, update, and uninstall, and the uninstall planner receives the same configuration/credential stores as the API's committed-removal recovery path.
- The user-reported `test_package_management_service_commits_removal_graph_and_quarantine_identity` failure was a malformed test fixture: `user_intents[].resource_id` must reference the managed resource. The fixture now uses `resource-1`, matching the expected removal identity. No production graph-removal semantics were weakened.

**Prior user validation (before runtime-preflight addition):**
- `.venv/bin/python -m pytest tests/test_cli_toolbox_inventory.py tests/test_cli_toolbox_package.py`: **23 passed**.
- Verified both `manage update --help` and `manage uninstall --help`, including confirmation and data-retention options.
- Live uninstall of `mock.integration.tool` with `--delete-data`: two incorrect confirmations were cancelled; typing the exact Plugin ID committed removal and applied the `delete` data policy. A subsequent uninstall correctly reported that the Plugin was no longer registered.
- The API reported **cleanup pending** after removal. The CLI displayed the warning and advised checking application logs/operation state before reinstalling.
- A reinstall attempt using `dist/mock-integration-tool.bvrplugin` reached dependency resolution but was rejected because required dependencies could not currently be installed. This does not yet validate the successful reinstall path; diagnose the dependency/cleanup state before retrying. Do not repeat uninstall against this already-removed package.
- Live update remains untested.

**User validation after runtime-preflight addition:**
- `.venv/bin/python -m pytest tests/test_cli_toolbox_inventory.py tests/test_cli_toolbox_package.py`: **27 passed in 6.02s** (Python 3.14.4, pytest 9.2.0).
- This run validates the new update/uninstall runtime-preflight coverage together with package inventory and package build/inspection tests.
- Live update remains untested; successful reinstall remains outstanding.

**Latest implementation checkpoint (2026-12-30):**
- Commit `e9289ee`: added the complete `PackageManagementService.uninstall_package()` orchestration.
- Commit `6b66a4d`: added focused service tests for successful uninstall orchestration and committed-failure journal reconciliation.
- Commit `1bed8f5`: changed the API DELETE adapter to call the shared service while retaining its Plugin runtime mutation guard and Integration mutation barrier.
- Commit `1c3b350`: removed the now-obsolete API-owned uninstall planning/graph-commit wrappers; `a715967` removed their unused low-level uninstaller import.
- Commit `a6f1187`: made the shared service reject non-string data-policy values cleanly.
- No local tests have been run by the assistant. The user should run the focused service/API/CLI test set before any further extraction or CLI dispatch changes.
- The CLI still uses the API for update/uninstall. This extraction alone does not satisfy standalone CLI acceptance.

**Latest user validation (2026-12-30):**
- `.venv/bin/python -m pytest tests/test_package_management_service.py tests/test_api_server.py tests/test_cli_toolbox_inventory.py tests/test_cli_toolbox_package.py` → **327 passed in 242.70s** (Python 3.14.4, pytest 9.2.0).
- Live CLI checks of `vramd toolbox manage uninstall mock.integration.tool --keep-data` and `--delete-data` both reached confirmation, then failed with `the configured API endpoint is not reachable` because the WebUI/API process was not running.
- This is the expected, still-open P9.2.3 architecture defect: update/uninstall remain API-backed. The confirmation flow is not the failure. Do not treat these commands as standalone-ready, and do not retry by starting the WebUI as a workaround; the acceptance requirement is that CLI mutation works independently.
- The 327-test run is regression evidence for the current shared service/API/CLI adapters, not evidence that the standalone runtime guard or local uninstall transaction is complete.

**Next implementation checkpoint:**
- Finish P9.0.2.2 by moving the complete uninstall transaction and data-cleanup orchestration into `PackageManagementService`; the current extraction covers removal planning and dependency-graph commit only.
- Then implement P9.0.3 runtime ownership and cross-process coordination before switching CLI update/uninstall from `ToolboxAPIClient` to local service calls. Preserve the API's Plugin runtime mutation guard, Integration mutation barrier/leases, Managed Service dependency release, quarantine/rollback, credential/configuration retention/deletion, and cleanup-pending behavior. Do not bypass these guards to make the CLI appear standalone.

**Previous CLI tests validate request construction and confirmation behavior only.** They do not establish standalone operation. P9.2.3 remains open until update/uninstall use shared local services, preserve runtime/Integration guards across process boundaries, and pass tests with the WebUI/API stopped. Successful live update and reinstall remain outstanding.

#### P9.2.4 — Manage runtime lifecycle
<badge color="warning">NOT STARTED</badge>

- Add `manage start PLUGIN`, `manage stop PLUGIN`, and `manage force-shutdown PLUGIN` through the standalone runtime owner defined in P9.0.3.
- Start/Stop remain package-level and preserve full Tool → Integration → Service dependency handling and global Integration selection semantics.
- Force Shutdown requires explicit danger confirmation and preserves the existing dependent-operation interruption, process-sharing safety and dependent Integration cleanup guarantees.
- Report API errors and returned operation details; never treat an accepted request as success before a successful response.

**Acceptance:** lifecycle operations work with the WebUI/API stopped, have persistent and truthful CLI semantics, and preserve cross-process exclusion, dependency handling, safe failure and blocker reporting.

#### P9.2.5 — Integrated package lifecycle acceptance
<badge color="warning">NOT STARTED</badge>

- Add focused CLI tests for command parsing, API request method/path/payload, confirmations, SSE completion/error handling, and cleanup-pending output.
- Extend API integration tests only where CLI adapter behavior exposes a missing contract; do not fork API lifecycle behavior.
- User validates package build/inspect and the Manage install/update/uninstall/start/stop/Force Shutdown flows with suitable test packages.

**Acceptance:** all P9.2 commands are covered and user-validated without requiring the WebUI/API process or bypassing shared domain safeguards.

### P9.3 — Integration connection/instance management
<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Implement Integration list/show/add/update/enable/disable/remove.
- Use installed manifest schemas, defaults, readiness and cardinality. Support bounded JSON configuration input/file and display validation/migration issues.
- Preserve instance identity, active-use lease protection, credential-binding preservation, and secret redaction.
- Explain when a component is not ready while still allowing only those saved-connection operations the existing API permits.

**Acceptance:** users can perform all Toolbox Integrations instance-management operations from the terminal without bypassing schema, cardinality, readiness, lease, or credential rules.

### P9.4 — Global Integration defaults
<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Implement listing, setting, and clearing global Tool → Integration instance defaults.
- Display whether the effective result is an explicit global default or automatic single-eligible-instance selection.
- Reject disabled, invalid, stale, undeclared, or ambiguous selections using the existing API/domain contract.
- Keep per-chat overrides and overlays out of this command group.

**Acceptance:** global Integration selection can be administered from CLI and is immediately reflected in the WebUI because both use the same store.

### P9.5 — Tool and global Toolbox settings
<badge color="info">IN PROGRESS</badge>

- Implement the global Auto-start master.
- Implement per-Tool global availability, per-Tool Auto-start, manifest-schema configuration, Tool-result summarisation preference (including manifest-default reset), and any-chat authorization.
- Preserve the separation between global availability, Auto-start, per-chat selection, dependency readiness, and runtime state.
- Clearly warn/confirm the any-chat authorization effect; never silently broaden action authorization.
- Use read-modify-write for full plugin config objects so unrelated values and reserved host-managed fields survive.

**Acceptance:** every Settings control for Tools and the Auto-start master is available in CLI with the same persistence and validation semantics as WebUI.

#### P9.5.1 — Runtime Owner-backed Tool preference mutations

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- User validation: `tests/test_cli_toolbox_inventory.py`, `tests/test_toolbox_runtime_owner_client.py`, `tests/test_toolbox_runtime_owner_facade.py`, `tests/test_toolbox_application.py`, `tests/test_toolbox_runtime_owner.py`, and `tests/test_runtime_owner.py`: **132 passed in 11.08s** on Python 3.14.4 / pytest 9.2.0.
- Added CLI commands:
  - `toolbox settings auto-start enable|disable` for the global Auto-start master.
  - `toolbox settings tool availability enable|disable PLUGIN/COMPONENT`.
  - `toolbox settings tool auto-start enable|disable PLUGIN/COMPONENT`.
  - `toolbox settings tool summary enable|disable|default PLUGIN/COMPONENT`, where `default` clears the override and restores the manifest default.
  - `toolbox settings tool any-chat authorize PLUGIN/COMPONENT --confirm` and `revoke`. Authorization requires an explicit confirmation flag and prints a warning explaining that declared actions can run in every chat without per-chat action approval prompts.
- Every mutation attaches to the authenticated persistent Runtime Owner and uses existing typed owner methods. CLI handlers do not open or write ToolAvailabilityStore, ToolSummaryPreferenceStore, or PluginConfigStore.
- Existing owner-side validation remains authoritative for installed Tool identity, availability, per-Tool Auto-start config preservation, manifest summary defaults, and any-chat authorization. No Integration Auto-start behavior or per-chat selection is changed.
- This is a CLI-only change. No WebUI files changed; no JavaScript validation is needed.
- Implementation commits:
  - `451e92f000786e6e14f168aa2c71053c41f04dbb` — CLI Runtime Owner preference commands.
  - `1a37a303673402360708e9e5b1987350dcfc2f04` — CLI command and confirmation regression tests.
  - `20f2af66917e749d4f8b08af8af39644d02cda67` — clarify CLI ownership documentation.
- Bounded validation:
```bash
.venv/bin/python -m pytest \
  tests/test_cli_toolbox_inventory.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py
```


#### P9.5.2 — Manifest-declared Tool configuration

<badge color="info">IMPLEMENTED · USER VALIDATION PENDING</badge>

- Added:
  - `toolbox settings tool config show PLUGIN/COMPONENT` — reads the package's ordinary non-secret configuration through the authenticated Runtime Owner and prints JSON.
  - `toolbox settings tool config set PLUGIN/COMPONENT JSON_FILE` — reads a JSON object patch, fetches current configuration through the Runtime Owner, merges supplied top-level keys, and submits the merged object through the owner.
- The merge deliberately preserves unrelated package settings and reserved `bettervramd_*` host-managed values, including per-Tool Auto-start preferences. The owner remains authoritative for package registration, manifest-declared Tool schema validation, JSON safety/size/depth limits, and persistence.
- A non-object or unreadable JSON file is rejected before connecting to the Runtime Owner. The command does not directly read or write PluginConfigStore.
- This is CLI-only. No WebUI files changed; no JavaScript validation is needed.
- Implementation commits:
  - `695ba2bd841b5a35ca489ba349f98047552ea25d` — CLI Tool config show/set.
  - `71b8ac4c0562751754d01f18b941c59a2ce64f01` — CLI config regression tests.
  - `31f7a5f35293f2f06ed0d8418a104dc7278ad112` — validate the local JSON patch before Runtime Owner startup/contact.
- Bounded validation:
```bash
.venv/bin/python -m pytest \
  tests/test_cli_toolbox_inventory.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py
```

### P9.6 — Sandbox policy administration
<badge color="warning">NOT STARTED</badge>

- Implement global sandbox defaults, per-plugin overrides, effective-policy display, and reset-to-global.
- Preserve inheritance semantics and all supported policy fields.
- Clearly identify that these settings affect package-level Plugin runtimes only, and state the actual enforcement limitations.
- Apply changes through the existing policy store; changes take effect on the next package-runtime start as in WebUI.

**Acceptance:** global and per-plugin sandbox settings can be inspected and changed from CLI without weakening defaults or misrepresenting enforcement.

### P9.7 — Integrated parity and acceptance
<badge color="warning">NOT STARTED</badge>

- Review root and nested help, examples, output consistency, shell completion behavior where supported, non-interactive use, and error guidance.
- Add cross-surface regression tests proving CLI changes are visible in WebUI and vice versa through shared persistence.
- Run focused tests per slice; user-run full Python/JavaScript suites and interactive terminal acceptance are the final checkpoint.
- Reconcile accepted behavior into permanent Toolbox implementation documentation.

**Acceptance:** the user can administer every applicable WebUI Toolbox Manage, Settings, and Integrations capability through `vramd toolbox`; no duplicate configuration or lifecycle path exists. P6 C3 can then resume.

## 5. Validation and workflow

- Work only on `vmm-sleep-wake`; do not create a branch.
- Use GitHub for implementation edits. The user runs local tests/builds/live validation.
- Keep each slice bounded and update this document with implementation and user-validation evidence.
- Do not claim tests, builds, or live behavior were run unless the user reports the results.
- P9 implementation must not perform model loads, inference, or GPU operations.




### User requirement — standalone CLI cleanup recovery (must preserve)
<badge color="warning">REQUIRED · NOT YET VALIDATED IN STANDALONE CLI</badge>

The CLI must not rely on API/WebUI startup to complete Installation Manager recovery or committed package-removal cleanup. The CLI can run while the full application is stopped, and a subsequent package install may need to finish cleanup left by an earlier uninstall/update.

- Every standalone `vramd toolbox manage` invocation that can inspect or mutate package-management state must run the shared recovery/bootstrap path before acting. At minimum this is mandatory before `manage install`, `manage update`, and `manage uninstall`; the intended CLI entrypoint should make recovery a consistent preflight for the Manage command group rather than relying on API startup side effects.
- Reuse `PackageManagementService._recover_and_bootstrap()` (or extract its behavior into a public recovery method) under the Installation Manager operation lock. It must recover journaled operations, bootstrap the registered provider graph, and call `recover_committed_plugin_removals()` so committed/cleanup-pending uninstall cleanup is retried.
- Cleanup must be idempotent and journal-driven. Preserve quarantine identity checks, configuration/credential cleanup policy, provider/resource ownership, and truthful `cleanup_pending` reporting. Do not delete retained user data or infer completion from a missing API process.
- If recovery cannot safely complete, the CLI must report the affected operation/plugin and block conflicting install/update/uninstall work. Do not proceed to publish a replacement package while a conflicting cleanup remains unresolved.
- This is distinct from live-runtime cleanup: runtime-owner process/lease recovery remains governed by P9.0.3. The CLI's package journal and committed-removal cleanup must still work without the owner or WebUI when no live runtime action is required.

**Acceptance tests:** run CLI Manage install with the API/WebUI stopped while a committed removal is in `cleanup_pending`; verify the cleanup is retried and journal state is reconciled before install proceeds. Also test cleanup failure blocks conflicting installation, repeat invocation is idempotent, and retained data remains untouched. Include a CLI-level test proving the recovery path is invoked before package install even when no API endpoint is reachable.



### Standalone CLI Installation Manager recovery before Manage operations

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added public PackageManagementService.recover(). It acquires the canonical Installation Manager operation lock, runs journal recovery, bootstraps the registered provider graph, retries committed uninstall cleanup, and returns unresolved committed-removal records with operation ID, Plugin ID, and phase.
- Added ensure_package_cleanup_ready(plugin_id) as a locked public guard over the existing fail-closed pending-cleanup check. The error now identifies the blocking removal operation as well as the Plugin and phase.
- CLI Manage list/show/components/install/update/uninstall now run local package recovery before inspecting or mutating package-management state. This path uses the shared Installation Manager stores and does not require the WebUI/API. Install retains its transaction-internal recovery under the same lock as a final atomic preflight; the CLI preflight is intentionally idempotent.
- Update/uninstall check the recovered local journal for unresolved cleanup on the target Plugin before attempting API runtime preflight. This ensures unresolved cleanup blocks conflicting work even when the API is unavailable. Their actual runtime mutation remains subject to the existing API/Runtime Owner guards; this slice does not bypass those guards or claim standalone update/uninstall completion.
- Read-only Manage commands report unresolved operation/Plugin details to stderr while still allowing non-conflicting inventory inspection. Install retains the existing safe reinstall exception only when old package removal has fully committed and only old data cleanup remains.
- Implementation commits:
  - b3bb940f5b06be427abd2c0125e310f3e82e3131 — public locked recovery and cleanup readiness API.
  - 2cdf0fa76f5aa1e66ea2b1df74efd8579d5d5620 — CLI Manage recovery preflight.
  - 29dcacde683cfc4663ff44c055875f2f9d2438bf — package-service recovery tests.
  - d81de6ca1709cc5c0abd2464af83298233045cf3, d25c4a2d46a48841034d1032e4a24a005252c738, db4789a58a9942f04ee48b7c22e43e321b1fcc0f — CLI install/update fail-closed and inventory recovery tests.
- **User validation passed:** `.venv/bin/python -m pytest tests/test_package_management_service.py tests/test_cli_toolbox_package.py tests/test_cli_toolbox_inventory.py -q --tb=short` → **45 passed in 3.80s** (Python 3.14.4, pytest 9.2.0). The run covered the shared recovery service, CLI install/update/uninstall recovery preflight and inventory behavior. The separate recovery-before-install test also asserts that the recovery call precedes local installation.
- The CLI package-journal recovery slice is closed. This does not mark standalone update/uninstall complete: their runtime mutation remains gated by Runtime Owner coordination.

### P9.0.3 — Runtime-owner contract and implementation sequence
<badge color="info">PROTOCOL PRIMITIVE IMPLEMENTED · OWNER NOT YET WIRED</badge>

**Ownership decision:** one long-lived local Runtime Owner must own the complete process graph for a single betterVRAMd data/configuration root. API and CLI are clients of that owner; neither may construct a second independent set of Plugin, Integration, or Managed Service runtimes for the same root.

The source audit confirms the owner boundary must include all of the following, not only `PluginRuntimeService`:
- `PluginRuntimeService`: Plugin process hosts, lifecycle control counts, package mutation guards, action invocation, and service-start/stop callbacks.
- `IntegrationConnectionManager` plus the API's managed Integration process registry: MCP sessions, Integration subprocess lifecycle, active operations, cancellation/Force Quit, and per-Plugin Integration mutation barriers.
- `ManagedServiceRuntime`: shared Service provider hosts, consumer-to-provider references, operation leases, active-use references, and release-on-confirmed-process-exit behavior.
- The callbacks and stores that connect these systems, including Integration configuration/usage tracking, Installation Manager graph state, sandbox policies, credentials, and package manifest resolution.

**IPC contract:**
1. Use a private local Unix-domain socket on supported POSIX systems, with a Windows named-pipe transport behind the same interface. Do not expose a TCP listener or reuse the WebUI HTTP API.
2. Restrict the socket/pipe to the current OS user. Authenticate each connection using OS peer credentials where available plus a per-owner random capability secret held in a permission-restricted runtime directory. Never place the secret in CLI arguments, logs, or environment variables.
3. Use a versioned, bounded JSON request/response protocol. Validate message size, nesting, operation names, identifiers, and payload schemas before dispatch. No arbitrary Python/object serialization.
4. Provide explicit owner handshake/status, runtime snapshot, package lifecycle, Integration lifecycle/operation, and mutation-coordination methods. Return structured error codes and cleanup-pending state; do not flatten uncertain process state into stopped.
5. The owner remains alive after a one-shot CLI command. It shuts down only after an explicit administrative shutdown or a defined idle policy that first proves there are no running hosts, active operations, Service references, or pending cleanup. Initial implementation should prefer explicit shutdown over an unsafe idle timeout.
6. API startup must attach to the existing owner or start it and become its client. CLI must attach to the same owner, and must never start a second owner when an owner is already active. A failed/ambiguous handshake is a hard failure for mutations.

**Cross-process mutation contract:**
- The owner serializes start/stop/Force Shutdown and package mutation against its authoritative in-memory process graph.
- The existing Installation Manager OS advisory lock continues to serialize journal/package-tree transactions across processes. Lock ordering must be documented and consistent: acquire the runtime owner's package-mutation reservation first, then the Installation Manager lock; release in reverse order.
- Update may request an orderly Plugin stop while holding a reservation that prevents a concurrent start. Uninstall requires the existing stopped/no-cleanup-pending gate. Both retain Integration mutation barriers and active Managed Service reference checks inside the owner.
- If the owner is unavailable, its identity is stale, a child may still be alive, or process reaping is uncertain, update/uninstall fail closed. Never infer stopped from a missing socket, dead API, or absent in-memory record in a different process.
- Owner crash recovery must inspect/reap known child processes where possible and otherwise persist an explicit uncertain/cleanup-pending state that blocks package replacement. PID alone is not sufficient identity; record process start identity (and Linux pidfd where available) to avoid PID-reuse errors.

**Bounded implementation order:**
1. Add and test the owner identity, private endpoint, capability, lock, and bounded IPC framing primitives without moving lifecycle ownership yet.
2. Extract API runtime construction into one application factory so the owner can instantiate the existing runtime graph exactly once.
3. Add the owner server and client, then route API lifecycle/runtime calls through the client while preserving existing HTTP contracts.
4. Add CLI attach/status and persistent Start/Stop/Force Shutdown through the owner; prove one-shot CLI exit leaves a started runtime alive.
5. Add an owner-side package mutation reservation and connect shared update/uninstall service calls to it; only then remove the CLI HTTP client/preflight paths.

**Non-goals:** no second CLI runtime, no fallback to WebUI HTTP, no package mutation based only on persisted settings, no automatic killing of unknown processes, and no weakening of Integration/Service dependency or Force Shutdown guarantees.

**Current source observations:** `PluginRuntimeService.mutation_guard()` protects only one service instance's in-memory lock; `IntegrationConnectionManager` and `ManagedServiceRuntime` likewise keep their ownership/reference state in memory. `installation_manager_operation_lock()` is a separate cross-process advisory lock for package transactions and cannot discover those live hosts or leases.


**Latest user validation (2026-12-30):**
- `.venv/bin/python -m pytest tests/test_package_management_service.py tests/test_api_server.py tests/test_cli_toolbox_inventory.py tests/test_cli_toolbox_package.py` → **329 passed in 261.14s** (Python 3.14.4, pytest 9.2.0).
- This validates the shared uninstall transaction and API adapter extraction. It does not validate standalone runtime ownership or CLI update/uninstall yet.


**Implementation checkpoint 1:**
- Added `vramd/plugins/runtime_owner_protocol.py` with a versioned request/response envelope, four-byte length-prefixed UTF-8 JSON frames, bounded message size (1 MiB), bounded nesting depth, strict JSON value validation, exact stream reads/writes, and strict request/response envelope validation.
- Added `tests/test_runtime_owner_protocol.py` covering framing round-trips, malformed/truncated/oversized frames, invalid JSON values, nesting limits, and request/response schema rejection.
- Commits: `03879cd` (protocol), `31f8ed1` (strict version typing), `200fd50` (tests), `5d2ee43` (envelope validation).
- No local tests have been run by the assistant. The user should run `.venv/bin/python -m pytest tests/test_runtime_owner_protocol.py tests/test_package_management_service.py tests/test_api_server.py` before the next implementation slice.
- This is only the transport contract primitive. There is not yet an owner process, endpoint, capability authentication, runtime attachment, or CLI/API routing. CLI update/uninstall remain API-backed and are not standalone-ready.

**Latest user validation (2026-12-30):**
- `.venv/bin/python -m pytest tests/test_runtime_owner_protocol.py tests/test_package_management_service.py tests/test_api_server.py` → **315 passed in 260.85s (4:20)** (Python 3.14.4, pytest 9.2.0).
- This validates the protocol primitive, shared package-management service, and API regression coverage at this checkpoint. It does not validate a running Runtime Owner, cross-process lifecycle coordination, or standalone CLI update/uninstall.
- The standalone CLI cleanup-recovery requirement above remains required and not yet implemented/validated; ensure the CLI Manage preflight retries committed-removal cleanup independently of API/WebUI startup before package mutations.

**Implementation checkpoint 2 — secure owner identity primitives (2026-12-30):**
- Added `vramd/plugins/runtime_owner_identity.py`. It derives a per-installation private runtime directory beside the canonical Installation Manager state file, rejects a linked/non-directory runtime path, and enforces current-user ownership plus mode `0700` on POSIX.
- Added exclusive creation and validated reads for a 256-bit random owner capability stored as a mode-`0600` regular file. Existing capability material is never overwritten; capability comparisons use constant-time comparison.
- Added a strict owner identity record with protocol identity version, UUID owner ID, PID, process start identity, creation timestamp, and a typed endpoint descriptor. Identity writes are atomically published and reads reject malformed, oversized, linked, non-regular, or non-private files.
- Process start identity uses Linux boot ID + `/proc/<pid>/stat` start ticks, or Windows process creation FILETIME, so PID reuse can be detected. Other platforms currently fail closed until a reliable process-identity implementation is added.
- Added `tests/test_runtime_owner_identity.py` for private directory/capability permissions, symlink rejection, non-overwrite behavior, identity round-trip/schema validation, and unsafe file permissions.
- Commits: `750b8be` (identity primitives), `7843b86` (tests).
- **User validation pending.** Next: run the focused protocol/identity/service/API tests. These primitives do not yet create a socket/pipe, acquire an owner singleton lock, authenticate a connection, launch an owner process, or attach API/CLI clients. No runtime lifecycle has been moved.

**User validation (2026-12-30):**
- `.venv/bin/python -m pytest tests/test_runtime_owner_identity.py tests/test_runtime_owner_protocol.py tests/test_package_management_service.py tests/test_api_server.py` → **323 passed in 327.83s (5:27)** (Python 3.14.4, pytest 9.2.0).
- This validates the identity and protocol primitives plus package-management/API regression coverage. It does not validate singleton locking, IPC transport, owner startup, or API/CLI attachment.

**User validation (2026-12-31):**
- Focused validation of lock/identity/protocol plus package-management/API suites collected 328 tests: **327 passed, 1 failed in 254.52s**.
- The only failure was the symlink-target rejection test. The symlink was safely rejected by `O_NOFOLLOW`, but the resulting `ELOOP` was wrapped in the generic lock-unavailable error, so the test's expected regular-file diagnostic did not match.
- Follow-up fix: map `ELOOP` to the explicit “lock target must be a regular file” error while retaining `O_NOFOLLOW`. Commit: `2e344cb`.
- **Retest pending.** This is a diagnostic-path correction; the lock/identity/protocol suites and package-management/API suites still need a clean rerun before the private IPC endpoint slice.

**User validation (2026-12-31):**
- Reran the focused lock/identity/protocol plus package-management/API regression command: **328 passed in 344.70s** (Python 3.14.4, pytest 9.2.0).
- The symlink rejection diagnostic fix is validated. Owner identity, bounded protocol, singleton lock, shared package-management service, and API regression coverage are green.
- This does not yet validate a live owner, IPC, or cross-process runtime lifecycle.

**Implementation checkpoint 5 — per-connection capability authentication:**
- Extended the POSIX transport with `accept_authenticated()` and `connect_authenticated()`. Every authenticated connection performs a fresh 256-bit server challenge and HMAC-SHA256 proof using the 256-bit owner capability.
- The capability itself is never sent over the socket. Proof comparison is constant-time; malformed challenges, unavailable capability material, wrong capabilities, and failed handshakes close the connection before application requests can be exchanged.
- The server loads the capability from the private owner directory; the client loads the same protected material. The optional explicit capability parameter exists for negative-path testing and is validated as exactly 32 bytes.
- Added tests for successful authenticated exchange, wrong-capability rejection, and missing capability material. Corrected the import formatting in follow-up commit.
- Commits: `2a13e2e` (authentication), `0604252` (tests), `b65d334` (import correction).
- **Validation pending.** Next: run transport, lock, identity, and protocol tests. This remains POSIX-only; Windows named pipes are outstanding. No owner process or runtime graph has been started or moved.

**Implementation checkpoint 4 — private POSIX IPC endpoint transport:**
- Added `vramd/plugins/runtime_owner_transport.py` with a private Unix-domain stream listener/client rooted at the per-installation `.runtime-owner` directory. The socket is mode `0600`; endpoint and peer ownership are checked against the current OS user where peer credentials are available.
- The transport sends and receives only the existing bounded JSON protocol frames. It does not use pickle, TCP, the WebUI API, or arbitrary object serialization.
- Existing endpoint files and symlinks are rejected rather than overwritten. Listener cleanup is limited to the exact socket inode it created, and rejected peer connections are closed.
- Added `tests/test_runtime_owner_transport.py` for private directory placement, endpoint collision/symlink rejection, protocol round-trip, endpoint cleanup, connect validation, and backlog bounds.
- Commits: `81d1a36` (transport), `bf93fd4` (tests), `3e0bbd2` (endpoint cleanup hardening).
- User validation: `.venv/bin/python -m pytest tests/test_runtime_owner_transport.py tests/test_runtime_owner_lock.py tests/test_runtime_owner_identity.py tests/test_runtime_owner_protocol.py` → **30 passed in 2.26s** (Python 3.14.4, pytest 9.2.0).
- The POSIX transport slice is validated. Windows named-pipe transport and the per-connection capability handshake remain outstanding. This is the POSIX transport slice only: Windows named-pipe transport and per-connection capability handshake are not implemented yet. No owner process or runtime graph has been started or moved.

**Implementation checkpoint 3 — owner singleton lock (2026-12-30):**
- Added `vramd/plugins/runtime_owner_lock.py`. The owner acquires a per-installation kernel lock at `.runtime-owner/owner.lock`, using non-blocking `flock(LOCK_EX|LOCK_NB)` on POSIX and non-blocking `msvcrt.locking` on Windows.
- Lock-file existence is deliberately not treated as ownership. The file persists after release; the OS lock alone represents a live owner. A competing process receives `RuntimeOwnerAlreadyRunning` immediately.
- Lock files are opened without following symlinks, checked as regular files, and restricted to the current user on POSIX. The lock handle supports explicit/context-managed release.
- Added `tests/test_runtime_owner_lock.py` for exclusivity, busy reporting, release/reacquisition, context cleanup, symlink rejection, and POSIX permissions.
- Commits: `5f6b298` (lock implementation), `7bab239` (tests).
- **User validation pending.** Next: run focused identity/lock/protocol tests plus the package-management/API regression suites. This still does not create IPC endpoints, authenticate socket clients, start a persistent owner, or attach API/CLI.


**Test collection correction (2026-12-31):**
- The first capability-handshake validation attempt did not reach test execution: tests/test_runtime_owner_transport.py contained literal escaped newline characters in the runtime_owner_identity import, producing a SyntaxError during collection.
- Corrected the import into a normal parenthesized multiline import. Commit: 3890598.
- The failed collection is not a behavioral test failure and provides no validation of the capability handshake. Rerun the same focused transport/lock/identity/protocol command before proceeding.


**User validation (2026-12-31) — POSIX transport and capability authentication:**
- After correcting the test import, the user reran `.venv/bin/python -m pytest tests/test_runtime_owner_transport.py tests/test_runtime_owner_lock.py tests/test_runtime_owner_identity.py tests/test_runtime_owner_protocol.py` → **33 passed in 0.73s** (Python 3.14.4, pytest 9.2.0).
- This validates the current POSIX owner identity, singleton lock, bounded protocol, Unix-domain transport, and per-connection capability-authentication primitives. It does not validate Windows named pipes, a live owner server, owner/client attachment, or runtime lifecycle ownership.
- The earlier collection-only SyntaxError was fixed in commit `3890598`; no behavioral test failure occurred in that attempt.


**Next-boundary source audit (2026-12-31) — before runtime graph extraction:**
- `BetterVRAMdAPI.__init__` currently constructs the Plugin runtime, Integration connection manager/adapter, managed Integration process registry and locks, and lazy Managed Service runtime. These are currently API-instance-owned fields, not a separately constructible application graph.
- Integration manager callbacks are bound to API methods (`start_integration_process`, `stop_integration_process`, and `force_quit_integration_process`). Those methods also coordinate the API-owned managed Integration process registry and Managed Service dependency acquisition/release. Extracting only the three runtime constructors would therefore create a misleading partial owner.
- `_create_managed_service_host`, dependency startup/release, and component runtime initialization also depend on API-owned stores, manifest discovery, configuration, credential catalogues, and process registries. The next factory slice must explicitly carry these dependencies and callbacks into a runtime-host/application context, rather than copying constructor code or creating a second API runtime.
- No runtime graph extraction or ownership move has been made. The next bounded step is to define and test a construction boundary for the complete process graph, with the API remaining the sole instantiator until that boundary is validated. Owner server/client dispatch and API attachment must wait until the graph boundary is sound.


**Manual CLI uninstall attempt (2026-12-31) — API unavailable:**
- User invoked `toolbox manage uninstall mock.integration.tool` from the CLI shell, confirmed retention, and received `ToolboxRuntimeStatusUnavailable: the configured API endpoint is not reachable`.
- The command failed in `_require_package_runtime_preflight()` while requesting `GET /v1/plugins`; it did not reach `ToolboxAPIClient.uninstall_package()` or `PackageManagementService.uninstall_package()`. No uninstall transaction was started by this attempt.
- This is consistent with the explicitly documented transitional architecture: CLI update/uninstall remain API-backed until P9.0.3 establishes the complete Runtime Owner and cross-process lifecycle/mutation guards. Do not remove the preflight or call the local uninstall service directly as a workaround; that would bypass authoritative Plugin/Integration/Managed Service runtime state and could mutate files still in use.
- Immediate workaround for testing the current transitional path: run the configured API process, then retry the CLI uninstall. Standalone CLI update/uninstall are **not ready** and must not be represented as ready.
- This manual failure also confirms the earlier assistant guidance that the user could test CLI uninstall with the API stopped was incorrect. Correct the readiness statement: CLI install is standalone; CLI update/uninstall still require the API until owner attachment is implemented. The separate package-journal cleanup/recovery requirement remains to be validated independently without API startup.
- Next implementation remains the complete runtime graph construction boundary, followed by owner server/client attachment and owner-side package mutation reservation. Only then can CLI update/uninstall safely drop HTTP preflight/client dependencies.


### P9.0.3 — Shared Integration process coordination state (implementation checkpoint)

- Added `IntegrationProcessState` in `vramd/plugins/integration_process_state.py`. It groups the authoritative Integration child-process registry, its re-entrant lock, and the set of packages currently behind the Integration mutation barrier.
- `BetterVRAMdAPI` now creates one state object and retains compatibility aliases to the same dictionary, lock, and set. Existing lifecycle methods therefore continue to operate on the exact same objects; this is a state-boundary extraction, not a second registry.
- The API's begin/end mutation methods delegate barrier acquisition/release to the shared state object. The API still performs the existing Integration stop sequence while holding the barrier, preserving the current lifecycle order.
- Added focused tests for registry sharing, duplicate mutation rejection, cross-thread serialization, exception-safe guard release, and unbalanced release.
- This is deliberately an intermediate extraction: Integration lifecycle callbacks and Managed Service runtime construction are still methods/state on `BetterVRAMdAPI`. No persistent owner, owner IPC dispatch, API reattachment, or standalone CLI update/uninstall support is claimed by this checkpoint.
- Commits: `58e63aa` (shared state), `4a5cbb1` (API wiring), `bb5da04` (API mutation barrier delegation), `47a8a76` (tests).
- **User validation pending.** Next: verify this focused state extraction and the existing API Integration lifecycle tests before extracting the lifecycle host itself.


#### Validation checkpoint: shared Integration process coordination state

- User validation: `.venv/bin/python -m pytest tests/test_integration_process_state.py tests/test_api_server.py` → **294 passed in 369.88s** (Python 3.14.4, pytest 9.2.0).
- The focused state tests and existing API server suite pass with the shared registry/barrier wiring.
- This validates the extraction against the current API test coverage. It does not yet validate a separate Runtime Owner process, IPC dispatch/reattachment, or standalone CLI update/uninstall.
- Next bounded implementation: extract the Integration/Managed Service lifecycle host and its complete dependency set from `BetterVRAMdAPI`, keeping API behavior unchanged until the host boundary has dedicated tests.


### P9.0.3 — API-independent Managed Service host factory (implementation checkpoint)

- Extracted Service provider resolution and sandboxed `ManagedServiceHost` construction into `vramd/plugins/managed_service_host_factory.py`.
- The factory receives the canonical state store, plugin registry/root, configuration, interpreter, and launcher explicitly. It has no `BetterVRAMdAPI` dependency and can be called by either the API adapter or a future Runtime Owner.
- `BetterVRAMdAPI._create_managed_service_host()` is now a thin adapter passing its existing dependencies to the factory. `ManagedServiceRuntime` still receives this adapter callback, preserving the existing API-owned lifecycle at this checkpoint.
- Added a focused fail-closed test for a missing sandbox launcher. Existing API lifecycle tests exercise the normal provider resolution and Managed Service behavior.
- This does not yet move ManagedServiceRuntime ownership, Integration process lifecycle callbacks, or the shared runtime graph. No standalone CLI update/uninstall support is claimed.
- Commits: `408dccb` (factory extraction), `52ef507` (API adapter), `ce2119a` (factory implementation correction), `pending` (factory test).
- **User validation pending.** Next: run the focused factory test and API server suite; after that, extract the runtime host/launcher and its Integration lifecycle callbacks as one coherent unit.


- Source review caught an incorrect range-based edit that had temporarily spliced the new adapter into the preceding method. This was corrected in `630e3b0`; the current API method boundaries were re-read from the branch. Treat the factory/API extraction as unvalidated until the user's tests pass.

#### Validation checkpoint: API-independent Managed Service host factory

- User validation: `.venv/bin/python -m pytest tests/test_managed_service_host_factory.py tests/test_integration_process_state.py tests/test_api_server.py` → **295 passed in 395.45s** (Python 3.14.4, pytest 9.2.0).
- The focused factory test, shared Integration process-state tests, and full API server suite pass after the factory extraction and API adapter repair.
- This validates the current API adapter path and its existing lifecycle regression coverage. It does not yet validate a separately running Runtime Owner, owner/client IPC attachment, cross-process mutation reservation, Windows named pipes, or standalone CLI update/uninstall.
- The next bounded slice is to extract the runtime host/launcher and Integration lifecycle callbacks with their complete dependency set as a coherent construction boundary. Keep the API as the sole runtime instantiator until that boundary and its tests are sound.

#### P9 runtime construction extraction: Integration Process Runtime

- Added `vramd/plugins/integration_process_runtime.py`, an API-independent owner for:
  - immutable Integration consumer identity;
  - Integration component catalogue construction from the installed registry, Installation Manager state, and shared Managed Component Runtime;
  - lazy shared credential-store state;
  - Integration child startup, manifest/runtime resolution, effective config serialization, Service endpoint validation, credential delivery, sandbox policy construction, and managed process registration;
  - exact stop and Force Quit/reap operations, package-scoped process shutdown, and shutdown of all Integration children;
  - construction and ownership of `IntegrationConnectionManager`, with its start/stop/Force Quit callbacks bound directly to the runtime rather than API methods.
- `BetterVRAMdAPI` now delegates process lifecycle and catalogue construction to this runtime. Its compatibility methods remain thin adapters. The API's `plugin_registry` and `plugin_root` properties keep the runtime and catalogue synchronized if application setup replaces those stores.
- The process registry, lock, and package mutation set remain the same shared `IntegrationProcessState` instance. The Managed Component Runtime remains the one shared Service runtime. Integration stop/Force Quit still release Service dependencies only after the managed process host confirms exit/reaping; uncertain process cleanup retains the registry entry and dependency lease. The runtime now also owns package-mutation barrier acquisition/release, stops connection sessions before remaining child processes, and answers live child-process status queries.
- The API still assembles the top-level application graph and owns Tool dispatch/authorization and HTTP concerns. This extraction is not yet a persistent Runtime Owner, and does not implement owner IPC, cross-process package-mutation reservation, Windows named pipes, owner crash recovery, or standalone CLI update/uninstall.
- Implementation commits: `661eb30` (runtime extraction), `d66a480` (import correction), `411abc4` (API lifecycle delegation), `c79d5c6` (API regression fixture follows runtime boundary), `16b6873` and `e303e55` (runtime lifecycle and callback ownership tests), `e6b85a8` and `dcfcba4` (runtime-owned connection manager), `932b82f` (canonical store synchronization), `d299bc0` (remove moved imports), `d9bcbb0` (preserve startup diagnostics), `e18d973` (valid usage tracker fixture), `8f2eeef` (catalogue fixture follows extracted boundary), `ed03ebe` (state/config store synchronization), `683b5b6` (runtime-owned package mutation barrier), `1039c8a` (API mutation adapter), `2218cdf` (mutation barrier tests), `95ad973` and `529244e` (runtime-owned active process status), `6b5d8c9` (status tests), `f1ac6f3` (remove unused runtime import).
- Validation pending. Run:
  ```
  .venv/bin/python -m pytest \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
- The focused suite must pass before moving the remaining API-owned Integration adapter/Tool execution coordination or wiring any Runtime Owner client.

#### Validation checkpoint: Managed Component Runtime extraction

- User validation: `.venv/bin/python -m pytest tests/test_managed_component_runtime.py tests/test_managed_service_host_factory.py tests/test_integration_process_state.py tests/test_api_server.py` → **301 passed in 234.37s** (Python 3.14.4, pytest 9.2.0).
- The focused Managed Component Runtime tests, API-independent Managed Service host factory test, shared Integration process-state tests, and complete API server suite pass after the extraction.
- This validates the current API adapter path and existing lifecycle regression coverage. It does not validate a separate Runtime Owner process, IPC dispatch/reattachment, cross-process mutation reservation, Windows named pipes, or standalone CLI update/uninstall.
- Next bounded slice: move Integration child-process startup/stop/Force Quit and process registry access behind an API-independent lifecycle runtime, injecting the canonical stores, shared mutation/process state, Managed Component Runtime, and Integration catalogue/credential callbacks. Preserve exact stop/reap/lease-release semantics. Keep API as the only runtime instantiator until that boundary and its focused/API tests are sound.

#### P9 runtime construction extraction: Managed Component Runtime

- Added `vramd/plugins/managed_component_runtime.py` as an API-independent owner of:
  - lazy Linux Integration sandbox launcher construction;
  - the single shared `ManagedServiceRuntime` instance;
  - committed Service-provider resolution for an Integration consumer;
  - Service dependency start, stop, and lease delegation;
  - Service host construction through the existing API-independent host factory.
- `BetterVRAMdAPI` now creates this object with the canonical Installation Manager state store, Plugin registry/root, and the existing shared Integration process lock. Its previous launcher/runtime attributes remain compatibility properties backed by the new object, so current callers and tests continue to address the same single instances.
- API methods for ensuring the runtime and starting/stopping/leasing Service dependencies are now adapters to this object. Integration child process startup, credential resolution, endpoint validation, process registry, stop/Force Quit behavior, and mutation barrier remain in the API for this checkpoint. They have not yet been extracted as a complete lifecycle host.
- Added `tests/test_managed_component_runtime.py` for no-dependency lazy behavior, committed provider startup, singleton initialization, dependency stop/lease delegation, non-Linux fail-closed behavior, and launcher initialization failure.
- **Validation pending.** No local tests have been run for this extraction. Run:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
- This is a construction/dependency boundary, not the Runtime Owner itself. API remains the only runtime instantiator. Cross-process owner attachment, mutation reservation, process identity/recovery, and standalone CLI update/uninstall remain outstanding.


#### Integration Process Runtime validation correction (2026-12-31)

- User ran the focused Integration Process Runtime/API suite: **309 passed, 4 failed** in 340.58s.
- All four failures were in Integration instance API tests. Their fixture replaced `api.plugin_registry` with a sentinel object and patched `discover_installed_plugins` only in the extracted runtime module. The API's separate installed-manifest resolver still calls the discovery function imported by `vramd.api.server`, so it reached the sentinel registry and raised `AttributeError: 'object' object has no attribute 'list_entries'`.
- This was a test-fixture seam mismatch introduced when the discovery monkeypatch moved with the extracted runtime. It did not indicate a child-process lifecycle failure. Updated the shared fixture to patch both the runtime catalogue discovery seam and the API authorization/configuration manifest-resolution seam to the same installed-plugin fixture.
- Correction commit: `pending`. Rerun the same focused command before proceeding. No validation is claimed until all tests pass.


#### Integration Process Runtime validation result (2026-12-31)

- User reran the extracted-runtime suites plus the four previously failing Integration instance API tests after fixture correction.
- Result: **28 passed in 7.91s** (Python 3.14.4, pytest 9.2.0).
- This validates the Integration Process Runtime lifecycle tests, Managed Component Runtime, Managed Service host factory, shared Integration process state, and the four API instance/configuration/mutation regressions.
- Validation was targeted: the full `tests/test_api_server.py` suite was not rerun after the fixture-only correction. The earlier full focused run had 309 passes and the four fixture-related failures.
- With these targeted regressions cleared, the next boundary audit can proceed. Keep API as the only top-level runtime graph constructor until the remaining Tool execution and Integration application context is explicitly extracted and validated.


#### Next Runtime Owner boundary audit: Tool component lifecycle and execution

- The Integration Process Runtime validation checkpoint is complete for the targeted regressions. User result: **28 passed in 7.91s**; recorded above.
- Audited the remaining component/Tool lifecycle in `vramd/api/server.py`. The API still owns application-level orchestration that sits above the extracted Integration child runtime:
  - Tool dependency review and recursive readiness/selection reporting (`_tool_dependency_review`).
  - Tool component activation, including Service dependency startup, Integration instance selection, effective configuration, adapter resolution, MCP connection/operation verification, package runtime startup, and rollback (`start_plugin_components`).
  - Component stop and package runtime stop ordering (`stop_plugin_components`).
  - Force Shutdown dependency closure, active Tool operation interruption, durable terminal-event verification, dependent Integration shutdown and barrier management (`force_shutdown_plugin_components`).
  - Auto-start preference evaluation and activation (`start_auto_start_tools`).
  - Component runtime snapshot composition (`plugin_runtime_snapshot`).
  - Chat Tool catalogue construction, installed manifest resolution, Tool availability/readiness callbacks and action authorization remain API-bound.
- These operations depend on API-owned PluginRuntimeService, IntegrationAdapterRegistry, ToolAvailability/Authorization services, IntegrationConfigStore, chat scope, durable conversation Tool events, active operation registries and cancellation/Force Quit signals. Moving isolated methods without transferring those shared dependencies would merely relocate API callbacks and risk splitting lifecycle state.
- The next extraction should establish a coherent API-independent **Toolbox Application Runtime** boundary that owns component activation/stop and the state required to coordinate it, while accepting narrow host callbacks for durable chat Tool-operation interruption/verification where those remain application concerns. It must preserve current Service-before-Integration startup, reverse rollback, package-runtime ordering, uncertain-child fail-closed behavior, Force Shutdown's dependency closure and operation-scope guarantees.
- Do not wire Runtime Owner or CLI clients yet. First define the complete constructor/dependency contract and focused tests, then move one lifecycle path at a time. API remains the only top-level runtime graph constructor until this boundary is validated.


## P9 Toolbox Application Runtime: component lifecycle extraction

- Added `vramd/plugins/toolbox_application_runtime.py` with an API-independent `ToolboxApplicationRuntime`.
- Moved component-package Integration target discovery, Tool component activation, package component stop, and component runtime snapshot aggregation into the shared coordinator.
- The coordinator owns the component lifecycle bookkeeping sets:
  - logically started component packages
  - component startup failures
  - Service consumers started for component Integration chains.
- API methods are now adapters. They obtain the shared coordinator and synchronize replaceable API dependencies before dispatch, preserving existing test/application seams where API adapters are replaced after construction. A lazy construction fallback remains for narrowly constructed API test fixtures.
- The coordinator receives narrow callbacks for Service dependency start/stop, Integration instance selection, installed manifest resolution, and installed-package discovery. It does not import or reference API classes.
- Preserved lifecycle ordering:
  - start provider Services before resolving/connecting Integrations
  - validate declared Integration operations before package runtime startup
  - start the package runtime only after its Integration chain is ready
  - on startup failure, stop only newly created Integration connections in reverse order, then release newly started Service dependencies
  - stop package runtime before Integration children, then release Service dependencies.
- Force Shutdown remains API-owned for now. Its durable conversation Tool-event verification, operation cancellation/Force Quit signals, dependency-closure barrier and uncertain-process safeguards are not moved or weakened in this slice.
- Auto-start preference evaluation and Tool dependency readiness review also remain API-owned. They now call the API lifecycle adapter, which dispatches through the shared coordinator. This keeps this extraction bounded while the broader application-runtime boundary is established.
- Added focused lifecycle tests in `tests/test_toolbox_application_runtime.py` for start ordering, rollback, stop ordering, and runtime snapshot aggregation.
- Validation is pending user execution. Suggested focused command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
- This extraction does not start a Runtime Owner process, does not wire CLI clients, and does not make standalone CLI update/uninstall ready.


### Toolbox Application Runtime extraction validation

User ran the focused application/runtime/API regression suite locally:

```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application_runtime.py \
  tests/test_integration_process_runtime.py \
  tests/test_managed_component_runtime.py \
  tests/test_managed_service_host_factory.py \
  tests/test_integration_process_state.py \
  tests/test_api_server.py
```

**Result: 317 passed in 242.38s (4:02)** on Linux, Python 3.14.4, pytest 9.2.0. This validates the new component lifecycle coordinator together with the Integration process runtime, Managed Component Runtime, Service host factory, shared Integration process state, and the complete API server test module for this checkpoint.

This is a focused extraction checkpoint, not full Runtime Owner validation. Force Shutdown's chat-operation coordination remains API-owned; Runtime Owner process startup and standalone CLI update/uninstall remain outstanding.



### Toolbox Application Runtime: Tool readiness and Auto-start extraction

- Moved recursive Tool dependency/readiness review and Integration selection reporting into `ToolboxApplicationRuntime`. The API retains a thin adapter; the runtime receives a narrow component-catalog builder callback and uses its shared Integration configuration store for selection resolution.
- Moved Auto-start master-switch evaluation, installed-package discovery, per-package Tool preferences, installation-scoped global availability checks, activation attempts, failure isolation, and startup-failure bookkeeping into the same runtime.
- The API supplies callbacks for reading the master Auto-start setting, package configuration, and installation-scoped Tool availability. The callbacks are refreshed when the API synchronizes replaceable adapters, preserving existing application/test seams and the established disabled-connection semantics.
- Auto-start remains sequenced by API startup only after the listener and workers are live. Force Shutdown remains API-owned because it coordinates durable conversation Tool events, active operation cancellation, dependency closure, and shutdown barriers.
- Added focused tests for nested dependency readiness and selection, fail-closed catalog failure, installation-scoped Auto-start eligibility, per-Tool failure isolation, and the master-switch early exit.
- **User validation pending.** Suggested command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
- This is still an API-owned top-level runtime graph. It does not start a persistent Runtime Owner, attach CLI clients, or make standalone CLI update/uninstall ready.

- Follow-up seam review: Auto-start activation is routed through an injected Tool-start callback. The API callback resolves its adapter dynamically, so application/test overrides remain respected rather than bypassed by calling the coordinator's method directly. Partial API fixtures also retain a safe lazy-construction path for dependency-review-only tests.


#### Local validation: Tool readiness and Auto-start extraction

- User ran the focused P9 runtime/API suite on Linux with Python 3.14.4 and pytest 9.2.0:
  ```
  .venv/bin/python -m pytest \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
- **321 passed in 202.37s (3:22)**.
- This validates the extracted Tool dependency review and Auto-start coordination alongside the existing Toolbox Application Runtime, Integration Process Runtime, Managed Component Runtime, Managed Service host factory, shared Integration process state, and API regression coverage.
- The validation does not cover a running persistent Runtime Owner, CLI attachment, or standalone CLI update/uninstall.



### Toolbox Application Runtime: Force Shutdown orchestration extraction

- Moved dependency-closure calculation, component shutdown barriers, active Tool operation snapshotting, shared-process safety checks, Force Quit sequencing, completion waits, durable terminal-event verification, dependent Integration/Service shutdown, and package stop orchestration into `ToolboxApplicationRuntime`.
- The API retains ownership of durable conversation database access and the trusted Force Quit authorization/action path, exposed only as narrow callbacks. Active operation records and their lock remain shared with the API's Tool-operation registration/control methods so new operations cannot race past the shutdown barrier.
- The coordinator continues to fail closed for missing lifecycle signals, duplicate process ownership, unrelated work sharing a plugin process, missing/unavailable durable event history, unexpected event states, timeouts, and uncertain Integration cleanup.
- Added focused runtime tests for callback-driven shutdown, dependent Integration/Service ordering, barrier release, and shared-process refusal. Existing API Force Shutdown tests remain regression coverage for durable Tool events and live operation behavior.
- **User validation pending.** Suggested command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
- The Runtime Owner still does not exist as a running process and standalone CLI update/uninstall remain unavailable.


#### Force Shutdown extraction validation

- User ran the focused P9 lifecycle suite on Linux with Python 3.14.4 and pytest 9.2.0:
  ```text
  .venv/bin/python -m pytest \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py

  321 passed in 202.37s (3:22)
  ```
- The complete focused suite is green, including the API Force Shutdown regression tests and the extracted Toolbox Application Runtime tests.
- This validates the Force Shutdown orchestration extraction alongside the Integration Process Runtime, Managed Component Runtime, Managed Service host factory, shared Integration process state, and API coverage.
- It does not validate a running persistent Runtime Owner, CLI attachment, or standalone CLI update/uninstall.


### P9.0.3 complete runtime graph construction boundary

- Added `vramd/plugins/toolbox_runtime_graph.py` with `create_toolbox_runtime_graph()` and `ToolboxRuntimeGraph`. This is the first single construction boundary for the canonical Plugin Runtime, Integration process state/runtime/connection manager/adapters, Managed Component Runtime, Integration component catalogue, and Toolbox Application Runtime.
- The factory is API-independent. It accepts canonical application stores and explicit host callbacks, builds one shared Integration process state and lock, and returns all related runtime objects together. It constructs the graph without starting child processes.
- `BetterVRAMdAPI.__init__` now calls the factory and exposes compatibility attributes as references to the returned graph. Tool operation registry/lock and Force Shutdown barrier are created before graph construction and passed by identity, so the Toolbox coordinator shares the same state used by API operation registration and Force Quit handling.
- The API retains application stores, Tool authorization/availability policy, HTTP/WebUI concerns, and the callback implementations. The factory does not import API code. This creates a reusable construction seam for a future Runtime Owner host without claiming that the owner process or IPC attachment is implemented.
- Added factory composition tests for shared object identity, dependency wiring, deferred Service launcher/runtime initialization, Plugin Runtime construction arguments, and strict boolean validation. Added API regression coverage that verifies all API compatibility attributes reference the single returned graph.
- **User validation pending.** Suggested command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
- The graph factory is a construction boundary only. It does not create/start the persistent Runtime Owner, implement Windows named pipes, attach API/CLI as authenticated IPC clients, or make standalone CLI update/uninstall ready.


### Runtime graph compatibility regression fixes

- User's broader validation exposed three regressions outside the graph-focused suite:
  1. MCP adapter forwarded the operation-start callback even when no Tool operation ID existed, changing the legacy call_tool() call signature for ordinary synchronous dispatch.
  2. Replacing api.integration_connections in an application/test adapter seam left the graph's MCP adapter bound to the previous manager.
  3. Partially constructed API harnesses using object.__new__ could set _managed_service_launcher / managed_service_runtime before a graph existed, but the new compatibility properties assumed the graph was already present.
- Fixed MCP callback forwarding so on_started is supplied only for an active operation ID.
- Added an integration_connections compatibility property whose setter updates the canonical Integration Process Runtime, MCP adapter connection reference, and Toolbox Application Runtime when the graph exists; lightweight API harnesses retain a local fallback.
- Restored the partial-construction compatibility path for managed Service launcher/runtime properties and lazy initialization. Fully initialized applications continue to use the graph-owned ManagedComponentRuntime; the fallback is only for incomplete API harnesses.
- Commits: 1b82774 (API compatibility seams), 9ad49b6 (MCP optional callback).
- User validation pending. Rerun the three previously failing tests first, then the combined suite:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_plugin_integration_dispatch.py \
    tests/test_plugin_managed_service_runtime.py \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```

- User reran all three previously failing regression tests after the compatibility fixes: **3 passed in 6.20s** (Python 3.14.4, pytest 9.2.0). This confirms the MCP dispatch callback signature, connection-manager replacement propagation, and partial API-construction fallback fixes. The broader combined suite remains pending.


### Runtime graph regression validation checkpoint
- User reran the three previously failing regression tests after compatibility fixes: **3 passed in 6.20s**.
- User then ran the combined runtime/API regression suite covering Integration dispatch, Managed Service runtime, Toolbox runtime graph/application runtime, Integration Process Runtime, Managed Component Runtime, host factory, shared process state and API server: **348 passed in 255.06s (4:15)**.
- User also ran the complete plugin test suite: **1,223 passed in 63.64s**.
- Both runs used Linux, Python 3.14.4 and pytest 9.2.0. The runtime graph extraction and compatibility fixes are validated against the combined suite and the full plugin suite. This does not yet validate a persistent Runtime Owner process, cross-process owner lifecycle, API/CLI attachment, Windows named-pipe transport, or standalone CLI update/uninstall.
- Validation was reported by the user; no test execution is claimed by the implementation agent.


### Post-graph Runtime Owner host-context audit

The runtime graph construction boundary is now user-validated (348 combined runtime/API tests and 1,223 plugin tests). Before adding a persistent server around it, the API constructor and callback dependencies were audited to avoid treating the graph factory as a complete application host:

- `BetterVRAMdAPI.__init__` currently creates the canonical plugin registry/root, Installation Manager state store, PluginConfigStore, SandboxPolicyStore, Integration credential/config stores, Tool operation lock/registry and Force Shutdown barrier, then constructs the runtime graph.
- It also creates the Tool approval/authorization and availability/summary-preference stores/services after graph construction. These stores and services are application-owned state, not HTTP transport state, and must have one canonical instance in the future owner.
- Several graph callbacks still close over the API instance: Tool Integration instance selection, installed manifest resolution, Tool start/stop, component catalogue building, Auto-start preference reads, availability review, Force Quit, durable Tool-event reads, Integration connection stop and package component stop. A new owner cannot reuse these closures by constructing a second API object, because that would duplicate lifecycle state and bind the graph to an HTTP facade.
- Force Shutdown has a particularly important host dependency: the durable conversation database and active Tool-operation registry/Force Quit callback. Its safety barrier and exact event verification must remain shared with the process that owns active Tool operations.
- Therefore the next bounded extraction is an API-independent **Toolbox runtime application context** that owns the canonical Toolbox stores/services and the host-side lifecycle callbacks needed by the graph. The API should become an adapter over that context. Only after the context can be constructed without an HTTP API instance should the persistent Runtime Owner wrap it and publish the authenticated endpoint.
- Do not add a generic owner server and call it production-ready while the graph still requires API-bound callbacks. Do not construct a second `BetterVRAMdAPI` inside the owner. The current owner identity/lock/protocol/Unix transport primitives remain validated foundations; no persistent owner process or API/CLI attachment is claimed yet.


### API-independent Toolbox application context: first extraction slice

- Added `vramd/plugins/toolbox_application_context.py` with `ToolboxApplicationContext`. It owns the canonical PluginRegistry, plugin root, Installation Manager state store, PluginConfigStore, SandboxPolicyStore, Integration credential-store state, IntegrationConfigStore, action approval store/service, Tool availability store/service, and Tool summary preference store.
- The context is independent of `vramd.api`. Its policy/service dependencies are supplied as narrow callbacks for manifest resolution, chat authorization, Tool dependency review and runtime readiness. It does not create an API instance or a second runtime graph.
- `BetterVRAMdAPI.__init__` now constructs one context and aliases its existing compatibility attributes to those exact objects. The runtime graph is built from the context-owned canonical stores. Existing API callback methods remain the callback implementations for now; extracting their application-facing implementations is the next slice, especially Tool Integration selection, manifest resolution, Tool lifecycle, Force Quit and durable Tool-event access.
- Added `tests/test_toolbox_application_context.py` covering canonical store/service wiring, callback injection and shared Tool policy data root.
- **User validation pending.** Suggested focused command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_application_context.py \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
- This is a store/service ownership extraction, not yet a complete API-independent runtime host. Do not start a persistent owner or attach API/CLI until the remaining host callbacks and durable Tool operation/event dependencies have been moved behind an API-independent application context and validated.


#### Toolbox Application Context first-slice validation

- The first focused run reported **327 passed, 1 failed in 260.96s**. The sole failure was in the new context test: its fake PluginConfigStore recorded constructor arguments but did not expose a `registry` attribute, while the assertion incorrectly expected that attribute. The production context correctly injects the canonical registry through the store constructor's `registry=` argument.
- Corrected the test to assert the recorded constructor argument rather than an attribute absent from the fake. No production code change was required.
- User reran `.venv/bin/python -m pytest tests/test_toolbox_application_context.py` on Linux, Python 3.14.4, pytest 9.2.0: **2 passed in 0.30s**.
- The context extraction is now validated at its focused boundary. The broader run's other 327 tests passed before the test-only correction. The next slice remains extraction of the API-bound host callbacks and durable Tool operation/event dependencies; persistent Runtime Owner startup and CLI attachment remain blocked until that boundary is API-independent and validated.


### Toolbox Tool operation state extraction

- Added `vramd/plugins/toolbox_tool_operation_state.py` with API-independent `ToolboxToolOperationState`. It owns the canonical active Tool operation registry, cooperative-cancel requests, Force Quit requests, Force Shutdown component barrier, and Tool activity callback registry/lock.
- `ToolboxApplicationContext` now constructs exactly one operation-state object. `BetterVRAMdAPI` exposes its existing compatibility attributes as aliases to the context-owned locks, dictionaries and sets; the runtime graph and existing Force Shutdown/Tool invocation paths continue to receive those same objects by identity.
- This moves the live mutable coordination state, not the API-bound control implementations. Durable conversation event access and trusted Force Quit/cancel actions remain in the API and must be extracted behind host callbacks before a Runtime Owner can own the full lifecycle.
- Added focused tests for state ownership, mutable registry/barrier behavior, and separate synchronized activity callback storage.
- **User validation pending.** Suggested command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_tool_operation_state.py \
    tests/test_toolbox_application_context.py \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
- The previous context first-slice focused test passed (**2 passed in 0.30s**). This new state extraction is a separate, unvalidated checkpoint. Do not start the persistent Runtime Owner or attach CLI/API clients yet.


#### Shared Tool operation state validation

- User ran the focused shared-state/context/runtime/API suite on Linux, Python 3.14.4, pytest 9.2.0:
  ```
  .venv/bin/python -m pytest \
    tests/test_toolbox_tool_operation_state.py \
    tests/test_toolbox_application_context.py \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```
  Result: **330 passed in 209.70s (3:29)**.
- This validates the operation-state extraction and compatibility aliases across the existing runtime graph and API tests. It does not yet validate a separate Runtime Owner process, cross-process client attachment, or standalone CLI mutation.
- Next bounded slice: move API-bound Toolbox host callbacks and durable Tool-operation/event access behind an API-independent host/service boundary. Preserve trusted Force Quit/cancel semantics and the shared state object identity; do not instantiate a second API or start the persistent owner during this extraction.


### Installed manifest resolution moved into Toolbox Application Context

- Moved authoritative installed-manifest lookup from `BetterVRAMdAPI` into `ToolboxApplicationContext.resolve_installed_plugin_manifest()`. The context uses its canonical registry and managed plugin root with `discover_installed_plugins()`; it accepts only a registered discovered entry with a valid manifest and preserves the stable `plugin_manifest_unavailable` authorization error for discovery/registry failures or missing/broken entries.
- `ActionAuthorizationService` and `ToolAvailabilityService` now receive the context method directly. The runtime graph's manifest resolver callback also points directly to the context, rather than closing over the API facade. The API method remains as a compatibility adapter.
- Added context tests for successful registered-manifest resolution and fail-closed discovery errors. Updated constructor tests to verify the context-owned bound resolver.
- This is a deliberately narrow host extraction. Tool Integration instance selection, Tool component startup/catalogue access, and durable Tool-event/Force Quit actions remain separate API-bound dependencies.
- **User validation pending.** Suggested focused command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_application_context.py \
    tests/test_toolbox_tool_operation_state.py \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```


#### Installed manifest resolver validation

- User reran the focused context/runtime/API suite on Linux, Python 3.14.4, pytest 9.2.0. Result: **330 passed in 209.70s (3:29)**.
- This validates the context-owned installed-manifest resolver, its fail-closed discovery behavior, authorization/availability service wiring, and the existing runtime graph/API compatibility paths.
- Next bounded extraction: Tool Integration instance selection. Keep the existing API-facing adapter behavior and move the underlying selection logic behind an API-independent context/host boundary. Durable Tool-event reads and trusted Force Quit/cancel actions remain separate, and the persistent Runtime Owner remains unstarted.


### Tool Integration instance selection moved into Toolbox Application Context

- Moved the selection policy from `BetterVRamdAPI._resolve_tool_integration_instance()` into `ToolboxApplicationContext.resolve_tool_integration_instance()`. The context now owns interpretation of the registered Integration manifest's instance cardinality, default-instance creation for single-cardinality dependencies, chat override construction, persisted selection resolution, and stable authorization error mapping.
- `ToolboxRuntimeGraph` now binds the context resolver to the graph-owned Integration component catalog. The graph builds the catalog at resolution time and passes it into the API-independent resolver. This removes the API facade from the Tool runtime's selection callback.
- Kept the API method as a compatibility adapter that delegates to the context using the same graph catalog.
- Added tests for single-cardinality default instance creation, chat override propagation, selected-instance return, and graph binding of the catalog to the resolver.
- No changes were made to Integration connection lifecycle, disabled-connection semantics, or selection precedence.
- **User validation pending.** Suggested command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_application_context.py \
    tests/test_toolbox_tool_operation_state.py \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```


#### Compatibility correction after Integration selection validation failures

- User's first run of the Integration-selection extraction exposed 9 API regressions. Root causes were:
  1. The context-owned manifest resolver bypassed the API module's injectable `discover_installed_plugins` seam and retained stale canonical registry/root references when tests or embedding adapters replaced the API-facing aliases.
  2. Three focused selection tests intentionally construct `BetterVRamdAPI` with `__new__`, so the compatibility adapter cannot assume `_toolbox_context` exists.
- Corrected by injecting a discovery callback into `ToolboxApplicationContext` (API passes a late-bound module-level discovery adapter so monkeypatches remain effective), preserving the context module's own discovery monkeypatch seam when no callback is supplied, and synchronizing replaceable API registry/root/config-store references before delegating.
- The API selection compatibility adapter now uses the context implementation when initialized, and a narrow lightweight shim around the same context method for legacy partial API fixtures. No second selection policy implementation was added.
- This is a fix for the reported failures, **not yet validated**. User should rerun the previously supplied focused suite, or first rerun the nine failing API tests:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_api_server.py::test_plugin_api_reads_and_replaces_isolated_configuration \
    tests/test_api_server.py::test_plugin_api_explicit_delete_policy_removes_configuration \
    tests/test_api_server.py::test_multiple_cardinality_integration_requires_selection_when_multiple_instances_exist \
    tests/test_api_server.py::test_multiple_cardinality_integration_uses_global_and_chat_instance_selections \
    tests/test_api_server.py::test_single_cardinality_integration_still_rejects_multiple_instances \
    tests/test_api_server.py::test_integration_instance_api_create_inspect_update_and_remove \
    tests/test_api_server.py::test_integration_chat_config_overlay_api_reads_merges_and_resets_paths \
    tests/test_api_server.py::test_integration_instance_api_enforces_manifest_cardinality_and_component_type \
    tests/test_api_server.py::test_integration_instance_api_manages_connections_while_blocked_and_guards_active_mutation
  ```
- Do not proceed to Tool component startup/catalogue extraction until this correction passes.


#### Follow-up correction: discovery callback constructor mismatch

- User's rerun exposed a concrete implementation mismatch: `BetterVRamdAPI.__init__` passed `discover_plugins=` but `ToolboxApplicationContext.__init__` did not declare or store that keyword. This caused six API fixture setup errors before the relevant tests could execute. The earlier compatibility correction was therefore incomplete.
- Fixed the context constructor to accept optional `discover_plugins: Callable[[Any, Path], Any] | None` and store it. Manifest resolution uses that injected callback when present and falls back to the context module's `discover_installed_plugins` otherwise, preserving both API-level and context-level monkeypatch seams.
- Added an assertion that the default context keeps the optional callback unset, retaining its local discovery fallback.
- **Validation pending.** Rerun the nine previously failing API tests. If the Integration instance API tests still report plugin-not-found, inspect their fixture registry replacement separately; do not assume the callback signature fix resolves that independent seam.


#### Integration selection compatibility validation

- User reran all nine previously failing API tests after the discovery callback constructor correction. Result: **9 passed in 4.63s** (Linux, Python 3.14.4, pytest 9.2.0).
- This confirms the API manifest/configuration paths, partial-API selection adapter cases, and Integration instance/chat-overlay API routes covered by those regressions now pass.
- The wider focused context/runtime/API suite has not yet been rerun against the corrected constructor and compatibility seams. Do not proceed to the next extraction until that broader suite passes.


#### Integration selection extraction full focused validation

- User reran the complete focused context/runtime/API suite after the discovery callback and compatibility corrections. Result: **330 passed in 335.25s (5:35)** (Linux, Python 3.14.4, pytest 9.2.0).
- This supersedes the earlier failing run and validates the context-owned manifest resolver and Tool Integration instance-selection extraction together with runtime graph wiring and API compatibility.
- Next bounded slice: extract Tool component startup and catalogue access from API-bound callbacks. Keep durable Tool-event reads and trusted Force Quit/cancel actions separate; do not start the persistent Runtime Owner until the remaining host callbacks are API-independent.


### Tool component startup and component-catalogue callback extraction

- The canonical runtime graph now supplies its own `IntegrationComponentCatalog.build` method to `ToolboxApplicationRuntime`. The API no longer supplies a component-catalogue callback when constructing the graph.
- Removed the API-provided Tool startup callback from graph construction. `ToolboxApplicationRuntime` now uses its own `start_plugin_components` implementation as the Auto-start activation function, rather than routing back through the API facade.
- The API compatibility/runtime accessor keeps callback wiring only for its lightweight fallback runtime (used by partial API fixtures); when the canonical graph exists it binds directly to the graph catalogue and runtime's own startup method.
- This is a narrow ownership correction: the actual dependency startup sequence, Integration instance selection, Service dependency leases, connection startup/rollback and package runtime activation remain in `ToolboxApplicationRuntime`; no lifecycle semantics were rewritten.
- Added graph tests asserting the catalogue builder is bound to the graph-owned catalogue and no API startup callback is passed.
- **User validation pending.** Suggested command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_toolbox_application_context.py \
    tests/test_toolbox_tool_operation_state.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```


#### Tool startup/catalogue ownership validation

- User ran the full focused graph/runtime/context/API suite after removing API startup and catalogue callbacks from canonical graph construction. Result: **330 passed in 255.88s (4:15)** (Linux, Python 3.14.4, pytest 9.2.0).
- This validates graph-owned catalogue construction and Auto-start activation wiring together with the existing Tool lifecycle, Integration process, Managed Service and API regression coverage.
- Next remaining API-bound Force Shutdown dependencies: durable Tool-event reads and trusted Force Quit/cancel actions. Extract these as explicit host services/capabilities without moving or weakening the active-operation registry, durable terminal-event verification, dependency shutdown barriers, or fail-closed behavior.


### Trusted Tool operation control extracted from API facade

- Added API-independent `ToolboxToolOperationControl` in `vramd/plugins/toolbox_tool_operation_control.py`.
- The service owns durable Tool-event reads and the exact Force Quit authorization path:
  - validates the 32-character operation ID and conversation scope;
  - confirms the persisted event is still running;
  - compares persisted plugin/component/action/request/tool-call identity with the active registry entry;
  - requires the exact operation-scoped `force_quit` callable;
  - reserves the pending Force Quit marker under the shared operation lock;
  - invokes the exact process handle and clears the marker on failure;
  - exposes the existing one-shot pending-marker consumption behavior.
- The API now constructs the service over the canonical `ToolboxToolOperationState` and delegates its compatibility methods. The conversation database is supplied through a late-bound provider because the manager/database can be replaced during API lifetime in tests and embedding configurations; each read resolves the current canonical database.
- `ToolboxRuntimeGraph` now accepts the control service as one application capability and binds its `force_quit_plugin_action` and `read_tool_event` methods directly into Force Shutdown. The graph no longer receives API-bound Force Quit or database-reader lambdas.
- The Force Shutdown coordinator itself is unchanged: operation registry snapshots, lifecycle signals, shared-process safety checks, deadline, durable terminal-state verification, Integration dependency shutdown ordering and fail-closed behavior remain in `ToolboxApplicationRuntime`.
- Added focused tests for durable identity matching, missing/non-running events, exact live process handles, pending-marker idempotency, failure cleanup, consumption, and late-bound database replacement.
- **User validation pending.** Suggested command:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_tool_operation_control.py \
    tests/test_toolbox_tool_operation_state.py \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_toolbox_application_context.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py
  ```


#### Trusted Tool operation control validation

- User ran the complete focused operation-control/runtime-graph/application-runtime/context/Integration/Managed Service/API suite after the extraction. Result: **340 passed in 246.09s (4:06)** (Linux, Python 3.14.4, pytest 9.2.0).
- This validates the extracted durable Tool-event reader and trusted Force Quit capability together with the existing Force Shutdown coordinator and API compatibility paths.
- The API no longer supplies Force Quit or durable Tool-event reader callbacks to the runtime graph. The remaining Runtime Owner blockers are the other API-bound application-context callbacks and any host capabilities still required by Force Shutdown/Tool invocation. Audit these explicitly before implementing owner startup; do not construct a second API facade in the owner.


#### Follow-up correction: preserve graph-owned Tool startup through API accessors

- A post-validation audit found that although the canonical graph no longer received an API startup callback, `BetterVRamdAPI._get_toolbox_application_runtime()` unconditionally reassigned `runtime.start_tool_components` to an API lambda after its graph/fallback branch. That meant the graph-owned method was still replaced on access. The earlier extraction description overstated the effective runtime ownership.
- Removed the unconditional reassignment. The API lambda remains only in the partial-construction fallback branch; a canonical graph retains the runtime's own bound `start_plugin_components` method.
- Extended the API runtime-graph identity test to call the accessor and assert `start_tool_components.__self__` is the canonical `ToolboxApplicationRuntime`.
- The previously reported **340 passed in 246.09s** validates the Tool operation control extraction, but predates this follow-up correction. **Validation of this correction is pending.**


#### API runtime ownership correction validation follow-up

- User ran the 340-test focused suite after preserving the graph-owned `start_tool_components` method. Result: **339 passed, 1 failed in 258.41s**.
- The sole failure was the pre-extraction Auto-start API test monkeypatching `api.start_plugin_components` and expecting the canonical application runtime to call back into that API facade. With the ownership correction, Auto-start correctly invokes the runtime-owned `start_plugin_components` implementation, so the old monkeypatch no longer intercepts it. The failure exposed a stale test seam, not a production startup regression.
- Updated the test to replace the narrow `ToolboxApplicationRuntime.start_tool_components` capability directly. Added `stop_all` to the fake runtime to keep fixture teardown clean.
- This preserves the intended boundary: API methods are compatibility adapters; application lifecycle orchestration calls its own owned capability. **Focused validation of the updated test is pending.**
- Test-only commit: `a16ec28f40e18adb3be451df08b83ce3b088d906`.


#### Auto-start test seam correction, second attempt

- User reran the single Auto-start test after the first fixture adjustment; it still failed because `_get_toolbox_application_runtime()` intentionally refreshes `start_tool_components` from the canonical runtime's `start_plugin_components` method on every access. Patching the former was therefore overwritten by the next API call.
- Corrected the test to patch the canonical runtime instance's `start_plugin_components` implementation, which is the owned method the accessor uses to refresh the Auto-start capability.
- This remains a test-only injection seam. Production startup continues through the canonical graph-owned implementation.
- Test commit: `bd4e5190f07d78acb0303d7223bd560e48980ea7`.
- **Single-test validation pending.** Do not treat the previous attempt as validated.


#### Canonical Tool startup ownership correction validated

- User reran the complete focused suite after correcting the Auto-start test seam to patch the canonical runtime's `start_plugin_components` method. Result: **340 passed in 271.96s (4:31)** (Linux, Python 3.14.4, pytest 9.2.0).
- This validates the graph-owned Tool startup path, Auto-start eligibility/failure isolation, Tool operation control/state, runtime graph/application runtime/context, Integration and Managed Service runtimes, and API compatibility coverage.
- The previous intermediate test-only attempts are superseded. The canonical graph retains its own startup implementation; API compatibility adapters do not replace it.


#### Toolbox policy callback extraction

- Moved the default chat-authorization, Tool dependency-review, and declared-runtime readiness callbacks into `ToolboxApplicationContext`.
- The context now binds to the canonical runtime graph after graph construction. Its policy services use context-owned methods by default, rather than closures into `BetterVRamdAPI`.
- API compatibility methods `_tool_runtime_ready` and `_tool_dependency_review` now delegate to the context; API construction no longer injects API-bound callbacks into the context.
- Added focused tests for authorization, declared runtime readiness, dependency review delegation, and fail-closed behavior before a runtime graph is bound.
- Existing explicit callback injection remains available for isolated tests/embedding compatibility.
- Commits: context/API extraction `68e8c0ccd3d3d5d5502953826bfba514b579dc82`, API adapter `f1e861dc8d19ad7ee4b98c0de12c579ca8be45d7`, tests `b1b7693b4fe1281f0f06a771d9ecd403b8361a27`.
- **Validation pending.** This slice must pass the focused context/runtime graph/application runtime/API suite before further Runtime Owner work.


#### Runtime graph callback and Tool operation control ownership extraction

- Removed the remaining ordinary runtime graph callbacks that closed over `BetterVRamdAPI`. The graph now receives bound capabilities from `ToolboxApplicationContext` for:
  - Managed Service dependency start/stop;
  - installed-package discovery and manifest resolution;
  - Tool Auto-start preference/configuration and availability review;
  - Tool Integration instance selection;
  - Integration connection stop and package component stop.
- These callbacks resolve through the context's canonical stores or the already-constructed graph. They fail closed when a required runtime graph capability is not yet bound.
- `ToolboxApplicationContext` now also constructs and owns `ToolboxToolOperationControl` alongside `ToolboxToolOperationState`. The host supplies only a narrow conversation-database provider; the control object and operation state are shared with the runtime graph. API compatibility fields alias these exact context-owned objects.
- This removes the API-owned control-service construction and its Force Quit/event callback forwarding. Durable conversation database access remains an explicit host capability, not a dependency on an HTTP server.
- Commits: context callbacks `63abebfaba347736bd04f17b207d2b7e5854e9c4`; API callback adapters `8c180f5f3a5aecbbd8fcc28aec7316159eb66998`; callback tests `d23940b857e55278c5d2cb70e5cc62bfd4ae9c53`; control ownership `acf1f10f08f6bae07765418c955dc4d970927fe4`; API adapter `57d3ad516e8f2db10fe4c1511df65751475b4fc0`; context test `1979c5bc957a096af29f734b6624c263e326dfb7`; obsolete import cleanup `be65f6f4e1a5d3621a1bc63c8516df4fa9506984`.
- **Validation pending.** The previous context-policy extraction and this callback/control extraction have not yet been locally validated by the user. Run the focused suite covering context, operation control/state, runtime graph/application runtime, Integration/Managed Service runtimes, and API server before treating this boundary as complete.


#### Integration instance configuration resolution extraction

- Moved installed Integration component resolution for instance/configuration management into `ToolboxApplicationContext`.
- The context now validates the installed manifest declaration, integration type, single/multiple instance cardinality, catalog membership, enabled state, dependency readiness policy, and catalog/manifest type agreement.
- `BetterVRamdAPI._integration_instance_component()` is now a compatibility adapter to the context. HTTP status/error translation and response serialization remain in the API layer.
- Added focused tests for successful multiple-cardinality resolution and fail-closed behavior when the runtime catalog is unavailable.
- Preserved the API module's dynamic package-discovery injection seam so tests and embedding hosts that replace discovery after API construction continue to affect the context's resolver.
- Commits: context extraction `92546f4702f5b1b1c4758610d69d50f06a70067c`; API adapter `79469a1cc91414dda687ee1dedb9419160e81831`; tests `dba22249df9919ac0370b5fc18d2a8291fb79983`; discovery seam compatibility `59df4128fe990d2a053eeefd16df3b91a4d65775`.
- **Validation pending.** This is part of the unvalidated callback/control extraction checkpoint above; validate together rather than spending multiple full API-suite runs.


#### Preserve canonical graph capabilities in API compatibility accessor

- A follow-up audit found `_get_toolbox_application_runtime()` was reassigning several API-bound callbacks on every access, even when the canonical runtime graph existed. This would silently undo the callback extraction performed above.
- Moved those API callbacks into the partial-construction fallback branch only. With a canonical graph, the accessor now preserves context-owned availability/configuration/discovery, Force Quit/event control, Integration stop, and package-stop capabilities.
- The graph-owned catalog/startup bindings remain synchronized, and shared Tool-operation state aliases remain intact.
- Commit: `fc929c716b62b3bfc87bd221a039d54e2c8058b8`.
- **Validation pending.** Include this correction in the next focused run.


- Added `test_toolbox_runtime_accessor_preserves_application_context_capabilities` to assert that a canonical runtime accessor call does not replace the context/control-owned callbacks. Test commit: `a9b6d0d62bf7e59cd44dd55f7d91c2e0dc005ba4`.


- Tightened the conversation-database provider injection: the API passes the manager as a captured default argument, not the API instance, so the context-owned Tool operation control does not retain an API-host closure. The API test asserts the provider has no closure and resolves the exact manager database. Commits: `776e9d8233d0c0947c1896575b2eae7830dafcad`, `1c865c8dbbd5000dce08f11e41bf390adb517b44`.


#### Follow-up: repair six regressions from the extended context/runtime run

- User's extended focused run reported **340 passed, 6 failed in 2485.85s (41:25)**. The failures were traced to three implementation issues, plus one unresolved Service-release regression:
  1. Auto-start's context-bound config and availability callbacks continued reading the context's original stores when an embedding/API adapter deliberately replaced the public compatibility attributes. `_get_toolbox_application_runtime()` now synchronizes those replaceable aliases into the canonical context before invoking the runtime.
  2. `_tool_dependency_review()` returned a generic unavailable result for legacy partial API objects created with `__new__`. It now delegates those cases to the same `ToolboxApplicationRuntime.tool_dependency_review()` algorithm using the fixture's catalog/config store. The runtime's early unavailable/missing results now explicitly include `activation_ready=False`.
  3. `_get_toolbox_application_runtime()` still unconditionally replaced Force Quit, durable Tool-event read, Integration stop, and package-stop capabilities with API-bound lambdas after selecting the canonical graph. Those assignments are removed; the graph's context/control-bound methods remain intact. The API lambdas remain confined to the partial-construction fallback branch.
  4. The Integration-mutation test still reports two Service dependency release callbacks for one directly started Integration process. An attempted change to `ToolboxApplicationRuntime.stop_plugin_components()` was found unrelated to this test path and has been reverted to preserve explicit component lease cleanup. The duplicate callback's actual source remains under investigation; do not treat it as fixed.
- Commits:
  - Initial runtime correction (activation readiness only after the lease-loop revert): `d8eae56b7ce95d8c3cfad77f63d1629d14829937`.
  - API compatibility/capability corrections: `4197c1fef2a4663d8b6197dc4af61389d9e82e64`.
  - Reverted unrelated component lease change: `d8eae56b7ce95d8c3cfad77f63d1629d14829937`.
- User reran the five corrected regressions: **5 passed in 7.19s**.
- Follow-up on the duplicate Service-release callback: `IntegrationProcessRuntime.start()` now creates one per-process `release_dependencies_once()` closure and shares it between `ManagedIntegrationProcessHost` shutdown and the outer startup-failure cleanup. This ensures a process lifecycle can release its dependency lease only once even if both cleanup layers run. Commit: `b8c6b4442f7b5e3297b530d937c6c52d234398a`.
- User validated the idempotent dependency-release guard with `tests/test_api_server.py::test_api_launches_integration_after_service_and_injects_provider_endpoint`: **1 passed in 1.29s**.
- The isolated regression checkpoint is green. The preceding broad run had six failures; five were corrected and rerun successfully (5 passed), and the sixth is now independently green. The full 346-test run has not yet been rerun after these corrections.
- Next: continue extracting the remaining API-bound Toolbox application capabilities into the API-independent context, keeping each seam covered by focused tests before another expensive full API suite.
  ```bash
  .venv/bin/python -m pytest \
    tests/test_api_server.py::test_application_startup_autostarts_each_eligible_tool_and_continues_after_failure \
    tests/test_api_server.py::test_tool_dependency_review_reports_blocked_service_chain \
    tests/test_api_server.py::test_tool_dependency_review_reports_missing_and_cyclic_components \
    tests/test_api_server.py::test_tool_dependency_review_requires_a_resolved_integration_instance \
    tests/test_api_server.py::test_toolbox_runtime_accessor_preserves_application_context_capabilities
  ```
- Keep `test_api_launches_integration_after_service_and_injects_provider_endpoint` isolated for the unresolved duplicate-release investigation. Once the five corrected regressions pass, run the broader focused context/runtime/control/API suite once. Do not start another broad test run before these checks are verified.


### API-independent Toolbox application composition root

- Added `vramd/plugins/toolbox_application.py` with `ToolboxApplication` and `create_toolbox_application()`. This is now the owner-neutral composition root for the canonical Toolbox application: it creates one `ToolboxApplicationContext`, constructs the runtime graph from that context's canonical stores and bound capabilities, binds the graph back to the context, and returns both as one application object.
- Composition does not start package, Integration or Managed Service child processes. External host capabilities are explicit inputs: the durable conversation-database provider and package-discovery adapter. Python executable, application package and runtime roots can also be supplied by a host; current API defaults preserve the previous launch environment.
- `BetterVRamdAPI` now consumes the application object and keeps compatibility attributes as aliases to its context and graph. The API no longer independently constructs either the context or runtime graph. This gives a future Runtime Owner a direct construction path without creating or importing an HTTP API facade.
- Added a composition-root test covering shared object identity, graph binding, host capability injection and runtime environment inputs. Extended the API accessor test to assert the application/context/graph identity chain.
- Commits: composition root `e28c3bd12afd654264182b49248a5bbc1006ff10`; composition test `00d7f21a7aa6e5b09e38e3ff05c6507fbd2b2d8d`; API adapter `742c792035ab9a815658ce4a445571e3a08dc157`; API identity assertion `775ad57406082538c886ac119fd0af189c2527d3`.
- **Validation pending.** Start with the focused composition and ownership tests, then run the wider context/runtime/API suite once after the new root is verified:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_application.py \
    tests/test_toolbox_application_context.py \
    tests/test_toolbox_runtime_graph.py \
    tests/test_toolbox_tool_operation_control.py \
    tests/test_toolbox_tool_operation_state.py \
    tests/test_toolbox_application_runtime.py \
    tests/test_integration_process_runtime.py \
    tests/test_managed_component_runtime.py \
    tests/test_managed_service_host_factory.py \
    tests/test_integration_process_state.py \
    tests/test_api_server.py::test_toolbox_runtime_accessor_preserves_application_context_capabilities \
    tests/test_api_server.py::test_api_launches_integration_after_service_and_injects_provider_endpoint
  ```
- This is a composition boundary, not the Runtime Owner itself. Owner identity/liveness, persistent process lifecycle, authenticated IPC server/client, API attachment, CLI attachment and Windows named-pipe transport remain outstanding.


#### Composition-root test fixture correction

- User's first post-pull run of the focused composition/API suite reported **58 passed, 1 failed in 3.98s**. The sole failure was in the new composition test fixture: its fake context assigned ordinary instance lambdas to `resolve_installed_plugin_manifest` and `discover_installed_plugins`, while the assertions correctly require the graph to receive bound context methods (matching the real `ToolboxApplicationContext`).
- Corrected the fake context to define those two capabilities as class methods. No production code change was needed; the application composition already passes the real context's bound methods.
- Test correction commit: `300e5e22c0d0c7ba9aa021e3a9eb039625221d89`.
- **Validation of the corrected test is pending.** Rerun the same focused composition/context/runtime/API suite before proceeding to Runtime Owner startup work.


### Persistent Runtime Owner lifecycle and authenticated request host

- Added `vramd/plugins/runtime_owner.py` with `RuntimeOwner` and `RuntimeOwnerClient`.
- Startup order is fail-closed and serialized: acquire the per-installation kernel singleton lock; create or validate the persistent 256-bit capability; remove only a validated same-user private stale Unix socket; construct the application exactly once; bind the private endpoint; atomically publish the PID/start-identity/endpoint record.
- The owner retains the kernel lock and canonical application for its serving lifetime. Its initial protocol surface is deliberately narrow: authenticated `owner.ping`, explicit `owner.shutdown`, and an injected operation dispatcher for later API/CLI service operations. The client sends one versioned request per authenticated connection and verifies the response request ID.
- Capability material is reused across owner restarts and never overwritten. The owner identity is replaced after each successful startup. The identity record remains as stale diagnostic state after shutdown; the kernel lock and authenticated endpoint, not record existence, represent current ownership.
- Shutdown requires an explicit host callback to stop all owned child processes. If that callback fails, the owner returns a structured `shutdown_failed` response and keeps both its endpoint and singleton lock, allowing retry while preventing a second owner from starting against uncertain children. A successful shutdown then closes the endpoint and releases the lock.
- Added safe stale-socket cleanup to `runtime_owner_transport.py`. It only removes a same-user private socket after the caller has acquired the singleton lock; ordinary files, symlinks, foreign-owned sockets and non-private sockets are rejected.
- Listener polling distinguishes idle accept timeouts from failed connections so an idle owner does not emit periodic warning logs.
- Commits: stale endpoint cleanup `79a343bd5bc0c116a628ede31e541e9b09efc87a`; owner lifecycle `5c26cb351583d4a9cfd11ab484601d20d03cb7ab`; lifecycle tests `cee980e296ccc5e4eb4aefdf2974dc5b61f1919a`; idle timeout handling `8a707dc921eab87d6e23764cd1a01000214a6792` and `1139113b94f3c150976dc68604cc0e07f0e1e005`; required/fail-closed shutdown `594cdd248e73c81bdabfbf141a77a093b683b372`; test hardening `5b3a0ae919ead57b59fb759c1d87e33ccaf2c351` and `865de7bff7cea6b4017f34dfa9079e2de8c2ced1`; uncertain-shutdown regression test `b81e171fdd30180080e265e36242038c11e70186`.
- **Validation pending.** Run:
  ```bash
  .venv/bin/python -m pytest \\
    tests/test_runtime_owner.py \\
    tests/test_runtime_owner_transport.py \\
    tests/test_runtime_owner_lock.py \\
    tests/test_runtime_owner_identity.py \\
    tests/test_runtime_owner_protocol.py
  ```
- This is the in-process owner lifecycle/IPC host, not yet a detached daemon launcher or API/CLI attachment. The dispatcher is intentionally injectable and does not yet expose runtime graph operations. Windows named-pipe transport and a platform-specific detached process bootstrap remain outstanding. The host that instantiates a real Toolbox application must supply a strict shutdown callback that stops package runtimes, Integration processes and Managed Services without weakening active Tool-operation/Force Shutdown guarantees.


### Runtime Owner lifecycle host validation

- User validation on Python 3.14.4 / pytest 9.2.0: `.venv/bin/python -m pytest tests/test_runtime_owner.py tests/test_runtime_owner_transport.py tests/test_runtime_owner_lock.py tests/test_runtime_owner_identity.py tests/test_runtime_owner_protocol.py` completed with **40 passed in 0.59s**.
- This confirms the current POSIX owner startup, authenticated client/server exchange, singleton lock behavior, stale endpoint recovery, and retryable fail-closed shutdown when the child-cleanup callback reports uncertainty.
- Next boundary: add a canonical Toolbox runtime-graph shutdown operation with explicit child cleanup verification. It must reject shutdown while Tool operations are active, stop package runtimes, then Integration processes, and only then stop Managed Services. Any uncertain child must propagate an error to Runtime Owner so it retains the singleton lock and endpoint.


### Canonical Toolbox shutdown callback

- Added `ToolboxRuntimeGraph.shutdown()` and `ToolboxApplication.shutdown()` as the strict child-process cleanup operation that a Runtime Owner host can supply as its required shutdown callback.
- Shutdown first checks the shared Tool-operation registry and Force Shutdown barriers under the shared operation lock. It refuses to begin child cleanup while either is active.
- Dependency-safe stop order is:
  1. Stop package Plugin Runtime hosts, then verify no plugin process remains active.
  2. Stop Integration connections and Integration process hosts. Any connection/process cleanup error or remaining process registry entry blocks the next phase.
  3. Stop Managed Services only after Integration cleanup has completed safely.
- Errors propagate to Runtime Owner. Its already-implemented shutdown failure path retains the authenticated endpoint and singleton lock, allowing a retry without starting a competing owner.
- Added graph tests for stop ordering, active Tool operation rejection, Force Shutdown barrier rejection, and preventing Managed Service stop after Integration cleanup failure.
- Commits: graph shutdown `f7babb22c838a66ebf232b75c6015b7db63470c2`; application adapter `91e8299dd7ef27aec1f973a3050db68fb794fec3`; tests `99984c12a83f2ca7193fbeb5d54879021f930e88`; locked process-registry inspection `7a5758d7cee9a60b10089e65b7cfda2fd2ec3cc4`.
- **Validation pending.** Suggested bounded run:
  ```bash
  .venv/bin/python -m pytest \\
    tests/test_toolbox_runtime_graph.py \\
    tests/test_toolbox_application.py \\
    tests/test_runtime_owner.py \\
    tests/test_runtime_owner_transport.py \\
    tests/test_runtime_owner_lock.py \\
    tests/test_runtime_owner_identity.py \\
    tests/test_runtime_owner_protocol.py
  ```
- This provides the strict application shutdown callback contract. It does not yet start a detached owner or attach API/CLI clients.


- Initial shutdown checkpoint result: **45 passed, 2 failed**. Both failures came from the shutdown test helper constructing `process_state` without the lock that the real `IntegrationProcessState` provides. Updated the helper to include a real `threading.RLock`; production lock-protected registry inspection remains unchanged. Test-fixture correction commit: `a1544b90cab22b05a2962a77207bb6181239c1a2`. Rerun pending.


### Concrete Runtime Owner bootstrap for canonical Toolbox

- Added `vramd/plugins/toolbox_runtime_owner.py` with `create_toolbox_runtime_owner()`. This binds the generic authenticated `RuntimeOwner` lifecycle to `create_toolbox_application()` directly, without importing or constructing `BetterVRAMdAPI`.
- The owner state path defaults to `default_installation_manager_state_path()`, matching the canonical `InstallationManagerStateStore` path used by `ToolboxApplicationContext`. An explicit state path remains injectable for isolated installations/tests.
- The owner constructs the Toolbox application only inside RuntimeOwner's post-lock `application_factory`. Its shutdown callback invokes `ToolboxApplication.shutdown()`, preserving the strict child-process cleanup and retryable fail-closed behavior.
- Added a thread-safe lazy conversation-database provider so the owner creates and shares one durable `ConversationDatabase` instance for Tool-operation control. Discovery and database capabilities remain injectable for embedding/tests.
- Added tests for post-lock application construction, application shutdown delegation, canonical default state-path selection, and one-instance lazy database creation.
- Commits: bootstrap `3b953bee0dd088018a4479c370d662709d938efe`; tests `9ef1fb423380785064449f3604b47d8e43c6eaac`; test path assertion correction `e6ccaa9edf7463639357bf6889edf6d8fd38d410`.
- **Validation pending.** Suggested run:
  ```bash
  .venv/bin/python -m pytest \\
    tests/test_toolbox_runtime_owner.py \\
    tests/test_toolbox_application.py \\
    tests/test_toolbox_application_context.py \\
    tests/test_toolbox_runtime_graph.py \\
    tests/test_runtime_owner.py \\
    tests/test_runtime_owner_transport.py \\
    tests/test_runtime_owner_lock.py \\
    tests/test_runtime_owner_identity.py \\
    tests/test_runtime_owner_protocol.py
  ```
- This is the concrete in-process Runtime Owner bootstrap. It does not yet provide a detached daemon command, API attachment, CLI attachment, or Windows named-pipe transport. No API or CLI code has been switched over yet.


### Concrete Runtime Owner bootstrap validation

- User validation on Python 3.14.4 / pytest 9.2.0: the focused owner/application/context/graph/transport/identity/lock/protocol suite completed with **57 passed in 0.77s**.
- This confirms the concrete bootstrap imports the correct `VRAMdConfig`, creates the canonical Toolbox application behind the owner lock, and retains the generic POSIX owner lifecycle guarantees. The earlier collection failure was solely the incorrect `VRAMDConfig` symbol; corrected in commit `901ac8a6031d5c04543b1cb09df525128c995296`.
- Remaining host lifecycle work: detached owner launch/reattachment, API attachment, CLI attachment and Windows named-pipe transport. The concrete owner currently accepts an injected dispatcher but exposes only the generic ping/shutdown operations by default.
- Next bounded slice: implement and test a POSIX detached-owner process bootstrap with a bounded readiness handshake and safe stale-owner handling. It must not infer ownership from PID/socket/identity-file existence; the kernel singleton lock and authenticated ping remain authoritative. Keep API and CLI attachment as later separate slices.


### POSIX detached Runtime Owner bootstrap

- Added `vramd/plugins/runtime_owner_process.py` as the detached-process launcher and foreground child entry point.
- `ensure_runtime_owner()` first attempts an authenticated `owner.ping`; only if that fails does it launch `python -m vramd.plugins.runtime_owner_process` with stdin/stdout/stderr detached, closed file descriptors and a new POSIX session.
- Readiness is established only by a successful authenticated ping. The launcher never treats the subprocess handle, PID, identity record or socket existence as proof of ownership.
- Concurrent startup is resolved by the existing kernel singleton lock. If the launched child exits, the launcher performs a final authenticated ping to detect a competing owner that won the race.
- If startup exceeds its bounded timeout while the child remains alive but unconfirmed, the launcher deliberately leaves it untouched. Killing an uncertain owner process could interrupt startup or violate ownership safety; the caller receives an explicit timeout error and may retry attachment.
- Non-POSIX detached startup fails closed until the named-pipe transport and platform-specific process lifecycle are implemented.
- Added focused tests for attach-without-spawn, detached process arguments/stdio/session, readiness polling, startup-race handling, early child exit, timeout without termination, and timeout validation.
- Commits: launcher `d44bb82819b9641763a409607c9613f070295492`; tests `c3b13553eeaabec3894f7e3e81b5462c200964dd`; fixture correction `83462a6d0441d754b564e6e180b0bf1c8985b688`; unused import cleanup `c7f538f2672d26e979b3f43ea72baa45030ba1f9`.
- **Validation pending.** Run:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_runtime_owner_process.py \
    tests/test_toolbox_runtime_owner.py \
    tests/test_runtime_owner.py \
    tests/test_runtime_owner_transport.py \
    tests/test_runtime_owner_lock.py \
    tests/test_runtime_owner_identity.py \
    tests/test_runtime_owner_protocol.py
  ```
- This slice only provides detached owner startup and authenticated attachment readiness. It does not yet expose application operations to API/CLI clients, add an explicit owner-management CLI, or switch existing API/CLI runtime ownership.


#### Bootstrap deadline correction

- First focused user run: **48 passed, 1 failed**. The timeout test showed that after the sleep crossed the deadline, the next loop iteration polled the child once more before checking the deadline.
- Corrected the readiness loop to check the authenticated ping and deadline before polling the child. Once the deadline has expired, the launcher returns the timeout without another child-process inspection or termination.
- Fix commit: `8d2991293e5009f09a5292ec8bdd9a7c9717b043`.
- **Validation pending:** rerun the focused Runtime Owner bootstrap suite above.


#### Detached Runtime Owner bootstrap validation

- User reran the focused bootstrap/owner/transport/lock/identity/protocol suite after the deadline correction: **49 passed in 1.26s** (Python 3.14.4, pytest 9.2.0).
- The timeout regression is closed. POSIX detached startup and authenticated attachment primitives are validated; Windows named-pipe transport and API/CLI attachment remain outstanding.


### Runtime Owner application operation dispatcher

- Added an explicit allowlisted dispatcher to `ToolboxApplication`. It exposes the first owner-managed lifecycle operations:
  - `toolbox.runtime.snapshot`
  - `toolbox.runtime.auto-start`
  - `toolbox.runtime.start`
  - `toolbox.runtime.stop`
  - `toolbox.runtime.force-shutdown`
- Payload validation rejects unknown fields, missing/invalid package identifiers, duplicate or malformed Tool IDs, invalid conversation IDs, and malformed Integration selection records. No arbitrary attribute or method dispatch is permitted.
- `create_toolbox_runtime_owner()` now wires the canonical application's dispatcher by default while retaining explicit dispatcher injection for tests/hosts.
- Added application dispatcher tests and an authenticated Unix IPC round-trip through the concrete Toolbox Runtime Owner.
- Commits: application dispatcher `c0d9e7ad2aec9d29ef378d6ec41098a1d2a1652b`; owner wiring `e1722831c2cb620bd1b51b05f436cd8bb7862639`; application tests `3b9253b8c13a5d60b9d1471aa56a2e04fa9e5fc6`; authenticated owner dispatch test `69ef55d3a9d2c6c272904c3097526e9b5960658b`.
- **Validation pending.** Run:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_application.py \
    tests/test_toolbox_runtime_owner.py \
    tests/test_runtime_owner_process.py \
    tests/test_runtime_owner.py \
    tests/test_runtime_owner_transport.py \
    tests/test_runtime_owner_lock.py \
    tests/test_runtime_owner_identity.py \
    tests/test_runtime_owner_protocol.py
  ```
- This is an owner-side RPC boundary only. The WebUI API does not yet attach to the owner; existing API construction still creates a local Toolbox application. CLI attachment and the broader Toolbox store/configuration RPC surface are also outstanding.


### Runtime Owner dispatcher validation and typed client adapter

- User validation: `.venv/bin/python -m pytest tests/test_toolbox_application.py tests/test_toolbox_runtime_owner.py tests/test_runtime_owner_process.py tests/test_runtime_owner.py tests/test_runtime_owner_transport.py tests/test_runtime_owner_lock.py tests/test_runtime_owner_identity.py tests/test_runtime_owner_protocol.py` → **53 passed in 1.86s** (Python 3.14.4, pytest 9.2.0).
- Added `ToolboxRuntimeOwnerClient` as the application-level typed adapter over the authenticated generic `RuntimeOwnerClient`. It maps runtime snapshot, Auto-start, component start/stop, and Force Shutdown to the allowlisted RPC operations. Optional start fields are omitted when not supplied; Integration selections are copied into JSON-safe dictionaries. The adapter rejects malformed snapshot results rather than silently accepting them.
- Added focused tests for every operation mapping, optional payload handling, and invalid snapshot responses.
- Commits: user-validated dispatcher checkpoint `e743707df60d052045343b3672b0d1e364577c5a`; typed client `c50f4c43c35dd16eca6f636fec15d9fa1b75e668`; typed client tests `01932729ceb7cc8ac9e2e1e21eb50114b267670c`.
- **Validation pending** for the new typed client:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_runtime_owner_client.py \
    tests/test_toolbox_application.py \
    tests/test_toolbox_runtime_owner.py \
    tests/test_runtime_owner_process.py \
    tests/test_runtime_owner.py \
    tests/test_runtime_owner_transport.py \
    tests/test_runtime_owner_lock.py \
    tests/test_runtime_owner_identity.py \
    tests/test_runtime_owner_protocol.py
  ```
- API attachment is still not implemented. `BetterVRAMdAPI.__init__` currently calls `create_toolbox_application()` directly, creating its own process graph. The next architectural slice is to introduce an owner-backed runtime facade and then move API startup to authenticated owner attachment. Do not merely add a second owner alongside this local graph; the API must stop constructing the local runtime graph before the one-owner invariant is met.


### Runtime Owner client validation and host attachment facade

- User validation on Python 3.14.4 / pytest 9.2.0: the typed-client/application/owner/process/transport/lock/identity/protocol suite completed with **56 passed in 2.50s**.
- Added `ToolboxRuntimeOwnerFacade` as the host-facing attachment seam. API and CLI code can depend on its stable runtime methods rather than raw RPC operation strings or a locally constructed runtime graph.
- `ToolboxRuntimeOwnerFacade.connect()` first calls the detached-owner readiness helper, which requires an authenticated ping, and only then constructs the typed client. A readiness failure prevents client construction. The facade exposes ping, runtime snapshot, Auto-start, component start/stop and Force Shutdown.
- Added focused tests for operation delegation, the compatibility snapshot method name, connection ordering, and fail-closed behavior when owner readiness fails.
- Commits: facade `b2fe39bb3b468229c5a807c780192bb3cc2b710a`; tests `b6648c32218c98eb8e7be5d01b1ccac68774e5c8`.
- **Facade validation pending.** Run:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_toolbox_runtime_owner_facade.py \
    tests/test_toolbox_runtime_owner_client.py \
    tests/test_toolbox_application.py \
    tests/test_toolbox_runtime_owner.py \
    tests/test_runtime_owner_process.py \
    tests/test_runtime_owner.py \
    tests/test_runtime_owner_transport.py \
    tests/test_runtime_owner_lock.py \
    tests/test_runtime_owner_identity.py \
    tests/test_runtime_owner_protocol.py
  ```
- This is the owner attachment seam, not API attachment. The API still constructs a local Toolbox application and directly uses several canonical stores, Integration/Managed Service runtimes, process registries, and Tool-operation state. Switching only its lifecycle calls to this facade would leave a split-brain owner and is explicitly not acceptable. The next step is to define and test the remaining owner RPC capabilities needed by API endpoints, then replace API graph construction with one authenticated owner attachment. CLI attachment follows the same facade once its package-management operations are covered.


### API attachment dependency audit

- A source audit of `BetterVRAMdAPI` confirms that the lifecycle facade is necessary but not sufficient for safe API attachment. The API still directly accesses canonical package discovery/registry, Installation Manager recovery and mutation state, PluginConfigStore, IntegrationConfigStore, Tool availability and summary preferences, ActionAuthorizationService, Integration connections/process runtime, Managed Component Runtime and PluginRuntimeService.
- Most importantly, Tool execution is not a simple start/stop RPC. The API directly invokes `PluginRuntimeService.invoke_action()`, registers activity callbacks, and coordinates cancellation/Force Quit against both Plugin Runtime and Integration connections. Integration invocation also resolves effective configuration, acquires an Integration instance lease, and starts/stops Managed Service dependency leases.
- The API also owns the HTTP-facing durable event relay and chat/approval continuation state. A remote Tool execution contract must preserve operation IDs, durable Tool events, cancellation, Force Quit, Service leases, and the existing completion/uncertainty guarantees.
- The current Runtime Owner server handles one request synchronously in its serving loop. Before moving long-running Tool invocation behind it, request concurrency and shutdown coordination must be designed so a running action cannot block cancellation, status, or another client request.
- Therefore the new facade is deliberately only a host-facing seam for the already-supported lifecycle RPCs. Do not switch `BetterVRAMdAPI` to it yet, and do not retain a local runtime graph as a fallback after partial attachment. The API attachment slice must follow an explicit owner RPC coverage matrix for all runtime operations it uses, especially long-running Tool execution and cancellation.


### Runtime Owner concurrent request dispatch

- User validation for the owner facade checkpoint: **59 passed in 1.91s** across facade/client/application/owner/process/transport/lock/identity/protocol tests.
- Reworked the persistent owner's serving loop to accept authenticated connections and dispatch them through a bounded 16-worker executor. A long-running Tool operation no longer monopolizes the single accept/dispatch loop, so another client can issue cancellation or status requests concurrently.
- Request admission is guarded by a condition. Shutdown enters a draining state, rejects new non-ping operations, waits for all already-admitted dispatches to finish, then invokes the existing strict application shutdown callback. The executor is drained before the owner releases its endpoint and singleton lock.
- Added a regression test that blocks a Tool invocation while independently issuing owner ping and Tool cancellation, verifying that cancellation is handled and the original operation can finish.
- Commits: concurrent owner dispatch `c46b372b69f9f8ce81f9c52d68ff72795e310a0b`; concurrency regression test `a51604aee4326b4f92dd7ec91dc158a2231078fd`.
- **Validation pending.** Run:
  ```bash
  .venv/bin/python -m pytest \
    tests/test_runtime_owner.py \
    tests/test_toolbox_runtime_owner_facade.py \
    tests/test_toolbox_runtime_owner_client.py \
    tests/test_toolbox_application.py \
    tests/test_toolbox_runtime_owner.py \
    tests/test_runtime_owner_process.py \
    tests/test_runtime_owner_transport.py \
    tests/test_runtime_owner_lock.py \
    tests/test_runtime_owner_identity.py \
    tests/test_runtime_owner_protocol.py
  ```
- The dispatcher now supports concurrent calls, but the concrete API/CLI RPC operation allowlists and their cross-process semantics remain to be implemented. Do not attach API yet; first define operation contracts for Tool invoke/cancel/Force Quit, Integration lifecycle and leases, durable event delivery, and package mutation/recovery.


#### Shutdown retry correction

- User validation of the first concurrent-dispatch implementation: **59 passed, 1 failed in 3.50s**. The failure exposed that a failed shutdown left the owner permanently marked as already shutting down, preventing an explicit retry.
- Corrected the state machine: a failed shutdown attempt clears only the in-progress marker. The owner remains in draining mode, so ordinary operations stay blocked while ping remains available; a later explicit shutdown request can retry cleanup. Concurrent duplicate shutdown attempts remain rejected.
- Extended the regression test to verify ordinary operations remain blocked after uncertain cleanup and that a subsequent shutdown retry succeeds.
- Commits: `1406bf5687f9e0b1de5033333c33d047c841fc69`, `50020543e144b9984c63b309ae258c6a5caaddd8`, `be35eecfb117bf3e9ad6c26f3b9b350c5ddacc4a`.
- **Validation pending.** Rerun the same Runtime Owner focused suite from the preceding section.


### Runtime Owner concurrent-dispatch and shutdown-retry validation

- User validation on Python 3.14.4 / pytest 9.2.0: the focused Runtime Owner suite completed with **60 passed in 4.04s**. This includes the concurrent request/cancellation regression and the shutdown retry regression.
- The shutdown retry fix is now validated: after uncertain child cleanup, the owner retains its lock and endpoint, keeps ordinary operations blocked while remaining pingable, and accepts a later explicit shutdown retry. Successful retry then permits normal owner teardown.
- No API or CLI attachment is implied by this result. The API still constructs a local Toolbox application, and the owner RPC surface remains limited to lifecycle operations.
- Next bounded slice: define and test the owner-side Tool execution RPC contract, starting with the existing PluginRuntimeService invocation API and shared ToolOperationControl lifecycle. Preserve operation IDs, callbacks/durable events, cancellation, Force Quit, and Integration/Managed Service leases. Do not route API requests through the owner until the required API capability matrix is covered.

### Owner RPC coverage matrix before API attachment

The current owner dispatcher is intentionally insufficient for API attachment. The following capabilities must be owned and callable through the authenticated owner before BetterVRamdAPI can stop constructing a local graph. This matrix is a sequencing guard, not permission to expose raw store methods indiscriminately.

| Capability area | Required owner-side behavior | Safety/consistency requirement |
| --- | --- | --- |
| Package/runtime discovery | Installed package inventory, validated manifest/component resolution, runtime snapshot | Read from the owner's canonical registry/root; no client-supplied filesystem paths |
| Tool policy | Availability review and updates, chat authorization/approval, summary preferences, Tool settings | Preserve installation identity and existing authorization checks; secrets never cross IPC |
| Integration configuration | Instance CRUD, effective config, chat selection overrides, credential resolution | Credential bytes stay owner-side; preserve leases and config fingerprinting |
| Tool execution | Authorized action invocation, operation registration, durable event transitions, result delivery | Operation IDs and Tool-call identity remain exact; no bypass of authorization or durable event ordering |
| Tool cancellation/control | Cancel, operation-specific Force Quit, status/event reads | Validate conversation + durable event against exact live process handle; preserve uncertain-child fail-closed behavior |
| Integration runtime | Start/stop/restart, connection status, tool invocation, cancellation | Keep process registry, mutation barrier, config leases and Managed Service leases owner-side |
| Managed Services | Dependency start/stop/lease and status | Preserve committed provider graph and consumer leases; no API-side shadow runtime |
| Package management | Install/update/uninstall, recovery, cleanup reconciliation, mutation reservation | Owner serializes package mutations and follows reservation/Installation Manager lock order |
| Durable chat/tool events | Read and publish Tool event/activity transitions required by API streaming | Canonical database remains owner-owned; event delivery must not lose terminal states |

Implementation order for the next slices:

1. Extract the API's declared Tool action execution path into an API-independent application service. Move authorization, Tool/Integration selection, config and Service leases, operation registration, durable event transitions and result/error mapping together; do not split the execution transaction across API and owner.
2. Add focused in-process tests for that service while the API still delegates locally. Preserve existing HTTP behavior and current Tool event semantics.
3. Add a bounded owner RPC for that application service, with strict payload/result validation and no arbitrary callbacks or host objects crossing IPC. The concurrent owner executor permits independent cancel/status calls while invocation runs.
4. Add cancellation and operation inspection RPCs against the same canonical ToolboxToolOperationControl and durable database. Verify cross-connection cancellation/Force Quit while invocation is blocked.
5. Only after these contracts are tested should API attachment replace local graph construction. Then cover the remaining canonical store/configuration and Integration/package-management capabilities before CLI attachment.

Explicit non-goals for this stage: no raw generic database query RPC, no credential material in request/response payloads, no second API-owned process registry, no fallback local runtime after owner attachment, and no weakening of Integration or Managed Service lease semantics.

### Tool cancellation control extraction

The next API-attachment prerequisite is to keep cancellation and Force Quit under the same application-owned control service. Force Quit was already delegated to ToolboxToolOperationControl; cooperative cancellation was still validating durable event identity and invoking callbacks inside BetterVRamdAPI.
Added ToolboxToolOperationControl.cancel_plugin_action() and consume_cancel_request(). It validates the durable conversation/event identity against the exact active operation metadata, prevents duplicate cancellation and cancellation-vs-Force-Quit races, invokes only the registered cancellation callback, and rolls back its pending marker if the callback fails.
Replaced the API's duplicate cancellation implementation with a compatibility adapter to the application-owned control service. The existing HTTP route and durable event lifecycle remain unchanged.
Added focused control tests for successful cancellation, invalid/non-running event rejection, exact active metadata, callback failure rollback, duplicate cancellation and Force Quit conflict.
Commits: control 5023993c062b654e0e6b99138d572ea527be5f5c; API delegation 4793756a9a8e684e9c17a3cc3803f89e61dfd135; tests c05664ca748a2ed5f2b01bbd5c0e587fade833b6.
Validation pending. Suggested bounded test command:

```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_tool_operation_control.py \
  tests/test_api_server.py -k 'cancel_plugin_action or plugin_action_cancel'
```

This slice does not yet move action authorization/invocation or the durable Tool event transaction. Those remain the next extraction boundary before adding an owner-side Tool invocation RPC.

### Durable Tool invocation lifecycle extraction

Validated the cooperative cancellation control extraction: 19 focused tests passed in 6.04s, including the existing API cancellation endpoint.

Added ToolboxToolInvocationService as an application-owned service. It now owns trusted chat-context validation, Tool availability enforcement, durable event creation/continuation checks, pending-to-running transition, authorization, dispatch wrapping, and terminal event persistence for completed, failed, cancelled and interrupted operations. It preserves the safe-error boundary for plugin-declared failures and attaches the durable event ID to exceptions for Worker correlation.
BetterVRamdAPI.invoke_plugin_action() is now a compatibility adapter. During the transitional API-host phase, the service is bound into ToolboxApplicationContext with the canonical conversation database provider, authorization and availability services, cancellation controls, and the trusted dispatch callback. No second database or runtime graph is created.
Added focused service tests for successful completion, safe failure persistence, and pre-dispatch authorization rejection.
Commits: service `3096c4a5b5f9f858ff014168c05d4609196e5272`; import correction `c6fb19489c64b83cd511646ac0339fc73f2e040e`; context binding `5b95b6b62cf64de822331c5fb4ef364731455ff9`; API delegation `9a233a92510e9fe698a92720d052f0ec3940c2ba`; tests `0602f857ec53ca974dc350ae014f8721217f5ca1`.
Validation pending. Run the new service tests and the existing API tests that exercise approval, durable event creation/continuation, cancellation and Force Quit before proceeding to dispatch extraction.

Next boundary: move `_invoke_declared_tool_action`, active-operation registration/unregistration and Worker activity publication into an API-independent dispatch host. The service currently receives the trusted dispatch callback from the API host, so the complete Tool execution path is not yet owner-independent.


#### Invocation adapter capability refresh correction

The first focused API validation exposed stale constructor-time references in the transitional API adapter: API-level replacements of Tool availability, authorization, and the trusted dispatch method were not reaching the application-owned invocation service. This caused three existing API tests to fail before reaching their intended availability/cancellation/Force Quit paths. The adapter now refreshes those trusted capabilities immediately before delegating, preserving the application-owned durable invocation transaction while keeping the legacy API integration seam live. Commit: `edff3b1fc289c2347740d0d5f7d7025ac6917a7d`.

Validation pending: rerun the focused command from the preceding section. The earlier attempt had 5 passed and 3 failed; it is not a passing checkpoint.


#### Durable Tool invocation validation

User validation on Python 3.14.4 / pytest 9.2.0: the focused API selection completed with **8 passed, 286 deselected in 8.86s**. This confirms the invocation adapter capability refresh correction restores availability enforcement, confirmed cancellation persistence, Force Quit interruption and related Tool dispatch paths.

### Application-owned declared Tool dispatch extraction

Added `ToolboxToolDispatchService` in `vramd/plugins/toolbox_tool_dispatch.py`. The application-owned service now resolves declared Tool actions from the canonical installed manifest, applies validated Tool settings/defaults, dispatches native plugin actions or Integration adapter operations, resolves selected Integration instances, computes effective config fingerprints, holds Integration instance leases, and registers/unregisters exact active operation callbacks in the shared `ToolboxToolOperationState`. Force Shutdown barriers, duplicate operation IDs and the 128-operation capacity guard are enforced by the application-owned registry path. Operation readiness is signalled by the dispatcher, and the API's narrow activity publisher remains a temporary host callback for live Worker activity delivery.

`BetterVRAMdAPI._invoke_declared_tool_action()` is now a compatibility adapter to the context-bound dispatcher. Removed the API's duplicate active-operation register/unregister implementation. Legacy writable API aliases are synchronized into the canonical context/graph at the adapter boundary during this transitional host phase. The dispatcher itself does not import or instantiate the API.

Added `tests/test_toolbox_tool_dispatch.py` for native dispatch registration/activity publication, manifest action rejection, and Force Shutdown barrier enforcement.

Commits: dispatcher `03b5cf82a974b1736fca3304eb7b97a86a29c994`; context binding `d2674710d7065588654135d4eb6b7e839d9321e1`; API delegation `2b09f15d8d3f83b2c8a389865d89f920655900a1`; API registry cleanup `9a885f7a14eea69cd62ab5128805db22d3426e9f`; API compatibility sync `fd9e62c4e1b6ccc98d5ad0149f83e99110841854`; focused tests `3d83bc75b864a17c19295bd79b6f76f37ac634fe`.

Validation pending. Run the new dispatch tests plus the API tests for native action dispatch, Integration-backed dispatch/leases, cancellation and Force Quit. The activity publisher is still a narrow API callback, so full owner independence is not yet complete; the next slice must define owner-side event/activity delivery and move any remaining live Worker correlation out of the API.


#### Declared Tool dispatch compatibility correction

The first focused run after extraction found two legacy API adapter tests that intentionally construct `BetterVRamdAPI` without running its application-context constructor. The normal application path was unaffected, but these isolated adapters had no bound context dispatcher. Added a narrow fallback that assembles a short-lived dispatcher context from the fixture/API's explicitly supplied manifest resolver, Integration connection manager, Integration configuration store, and catalog resolver. It still uses `ToolboxToolDispatchService` for action validation and dispatch; it does not restore the deleted API-owned dispatch implementation or affect the canonical long-lived application path.

Fix commit: `82e71a1eed933b5f2e69f1277c46c9b0b4ce2f01`. The two previously failing tests are the MCP declared-action dispatch and invalid-argument-before-MCP-dispatch cases. Rerun the same bounded command before marking this correction validated.


Follow-up to the isolated declared Tool dispatch compatibility fix: the first fallback still delegated catalog construction to the API's normal `_build_integration_component_catalog()` method. That method is intentionally unavailable on an object created with `object.__new__`, and the focused test explicitly replaces the subsequent Integration-instance resolver so it does not need a catalog. The fallback graph now supplies a no-op catalog builder returning `None`; this is confined to the short-lived uninitialized-API compatibility path. The canonical application graph continues to use its real shared catalog.

Fix commit: `0b21206ddee2f7e39f89c26745c3665246e8ee1c`. Validation pending.


Validation for isolated declared Tool dispatch compatibility: user reran the bounded Tool dispatch/invocation/operation-control/API selection after commits `82e71a1` and `0b21206`. Result: **12 passed, 303 deselected in 10.21s** (Python 3.14.4, pytest 9.2.0). This confirms both direct declared MCP dispatch and invalid-argument rejection, along with the related cancellation, Force Quit, and availability paths in the selected tests.


### Application-owned Tool activity correlation and publication

Added `ToolboxToolActivityService` in `vramd/plugins/toolbox_tool_activity.py`. The application context now owns this service alongside the shared Tool operation state. It owns live Worker callback registration/removal, callback identity and 128-entry capacity enforcement, construction of the running activity payload, callback delivery, and the fallback stream-event envelope. The API binds only the stream transport callback and keeps compatibility adapters for existing Worker call sites. The declared Tool dispatcher now publishes directly through the application-owned service rather than calling an API method. The canonical service does not depend on `BetterVRamdAPI`.

Added `tests/test_toolbox_tool_activity.py` for callback delivery, stream fallback, missing request identity, duplicate registration and capacity. Existing API coverage also checks durable event ID publication through the compatibility adapter.

Commits: service `51458cc943da7b3e06ff45bdbb1d34429da6ab29`; context/API integration `519c2617806e14a7448c31ff46878cc4639d53ec` and `42c69a5d3e1cd33b6227ae00c453c6d8fa7b1ce7`; tests `e37080a13a2e4577343f2fc40c41797df1d5b519`.

Validation pending. Next, inspect the Worker turn registry and request/continuation correlation separately: activity callbacks are now application-owned, but live Worker turn completion and approval continuation routing remain API-owned and must not be moved as arbitrary callbacks across owner IPC.


Tool activity service validation: user ran `.venv/bin/python -m pytest tests/test_toolbox_tool_activity.py tests/test_toolbox_tool_operation_state.py tests/test_toolbox_tool_dispatch.py tests/test_toolbox_tool_invocation.py tests/test_api_server.py -k "tool_activity or declared_tool_action or plugin_action_dispatch or confirmed_tool_cancellation or force_quit_terminal_event"` on Python 3.14.4 / pytest 9.2.0. Result: **10 passed, 293 deselected in 10.17s**. This validates application-owned callback correlation and publication through the targeted API dispatch/cancellation/Force Quit paths.


### Canonical Tool dispatcher composition and owner operation boundary

The validated Tool activity service is now the activity publisher for the canonical declared-Tool dispatcher. `ToolboxApplicationContext.bind_runtime_graph()` constructs and binds exactly one `ToolboxToolDispatchService` after the graph is attached; API no longer constructs the normal dispatcher. The API still binds its local stream transport callback to `ToolboxToolActivityService`, while the dispatcher itself depends only on the canonical context/graph. This keeps the dispatch service constructible inside a standalone Runtime Owner without passing API callbacks across IPC; the host-specific activity publisher is a local transport capability.

`ToolboxApplication.dispatch()` now exposes `toolbox.tool.dispatch` with an explicit field allowlist and validation for plugin/component/action identity, arguments object, conversation/operation/request IDs, and optional Tool-call metadata. It routes only to the context-owned dispatcher. This is the first owner-protocol boundary for actual Tool execution. Durable Tool-event creation/authorization and Worker turn handoff remain separate: `ToolboxToolInvocationService` still requires the canonical conversation database and local cancellation/Force Quit control, and `LiveWorkerTurnRegistry` retains callable Worker IPC submitters. Those objects must remain host-side or be redesigned around explicit owner requests/results rather than serializing callbacks.

Commits: application composition `173dedb9ba5f75f1ed9f6e6b86ae640a977207cb`, API adapter `860bf01c50e60906de43beea9395c61e2a3942c8`, owner dispatch operation `00c5b7701c5fd45ba341cef6532d626fd2d5a1d7`, tests `22ec194c452280644441f06aecb40380bade920b` and `aced19b363be30c025dc10d42124907859e66afd`, final context binding `67b7da66762e1f2af33c290101c9d67cb1a1d912` and application cleanup `ba782f5d73ff35fc9c049e120ec41596770db106`.

Validation pending. Verify context graph binding, application dispatch payload validation, existing direct API Tool dispatch, activity publication, cancellation and Force Quit paths before expanding Runtime Owner operation support.


### Tool execution compatibility adapter regression correction

The first wider regression run after the application-owned Tool activity/dispatch composition exposed 23 failures in legacy API-facing test seams (1,200 passed). The failures were confined to uninitialized API fixtures and the transitional adapters:

- The API compatibility surface no longer exposed `_register_tool_operation` / `_unregister_tool_operation`, even though the canonical dispatcher owned the registry. Restored thin adapters that delegate to the context-bound dispatcher in the normal application path and use the legacy fixture state only when `BetterVRamdAPI.__init__` was intentionally bypassed.
- `_publish_tool_operation_started` now routes through the dispatcher in the canonical path so the operation readiness event is set before activity publication; the uninitialized-fixture path signals its shared event directly.
- Isolated native Tool invocation fixtures had no Integration connection manager. The fallback dispatcher now permits native actions without requiring an Integration connection object.
- The isolated Integration dispatch adapter passed the prebuilt `catalog` argument to the legacy API resolver, whose compatibility signature builds its catalog internally. The fallback now adapts this call without changing the canonical context resolver contract.
- Isolated approval/invocation fixtures bypass the API constructor and therefore do not have a pre-bound `ToolboxToolInvocationService`. `invoke_plugin_action` now constructs the application service lazily only for that compatibility path; the normal API/application path continues to use the single context-bound service.

Fix commit: 545165a9571e12f7c8fc3229a13caaa0430a7319. **Validation pending.** Rerun the previously failing focused sets: `tests/test_plugin_approval_resolution.py`, `tests/test_plugin_integration_dispatch.py`, `tests/test_plugin_invocation_events.py`, plus the four API Tool-operation registry tests (`tool_operation_registry_completion_signal_is_set_on_unregister`, `tool_operation_registration_is_blocked_during_dependent_force_shutdown`, `plugin_operation_cancel_api_requires_exact_active_conversation_event`, and `plugin_operation_force_quit_api_requires_exact_active_conversation_event`). If those pass, run the full plugin suite to verify the transitional adapters did not alter canonical owner behavior.


#### Follow-up: native Tool dispatch and legacy operation-registration compatibility

The first user rerun after the Tool execution compatibility correction exposed a remaining issue in the isolated API fallback: it eagerly constructed an MCP adapter even for native Tool actions, so fixtures without an Integration connection manager failed before native dispatch. The fallback now binds an MCP executor only when the supplied connection manager exposes `call_tool()`; Integration actions still fail closed when no executable MCP adapter exists. The legacy `_register_tool_operation()` adapter again accepts an omitted Force Quit callback, representing that operation as unavailable for Force Quit rather than inventing a callback. Restored the established hyphenated “force-shut down” error wording. Also restored the established safe plugin-declared failure message while preserving its validated error code and never persisting untrusted plugin text.

Commits: API compatibility `e6fe230e0c9f9eaa4db47f66dce478aa9ac74e6a`; safe failure wording `fec2945caee4be7be6fd8f4c50ee03f9e5d3de19`.

Validation pending. User's latest focused run had 9 failures in approval/invocation tests and 2 failures in API operation-registry tests. Rerun those exact selections before recording this correction as validated:
```bash
.venv/bin/python -m pytest \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_integration_dispatch.py \
  tests/test_plugin_invocation_events.py \
  tests/test_toolbox_tool_dispatch.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_toolbox_tool_activity.py \
  tests/test_toolbox_tool_operation_state.py

.venv/bin/python -m pytest tests/test_api_server.py -k \
'tool_operation_registry_completion_signal_is_set_on_unregister or tool_operation_registration_is_blocked_during_dependent_force_shutdown or plugin_operation_cancel_api_requires_exact_active_conversation_event or plugin_operation_force_quit_api_requires_exact_active_conversation_event'
```


#### Final compatibility wording correction

The user's latest focused rerun passed 38/39 Tool dispatch/approval/invocation tests and all 4 API operation-registry tests. The remaining failure isolated two intentionally distinct safe messages: the direct Tool invocation event persists and returns the established `Tool action reported failure.` wording for a plugin-declared `ok: false` result, while the approval-resolution failure envelope uses `Tool action failed.`. Restored the direct invocation wording without changing approval-resolution handling or exposing plugin-supplied error text.

Commit: `4e232f1f9ffcd090668998ed5bf08c66c2f44422`.

Validation pending:
```bash
.venv/bin/python -m pytest tests/test_plugin_invocation_events.py
```


Final compatibility validation: user reran `tests/test_plugin_invocation_events.py` after the persisted plugin-failure wording correction: **5 passed in 0.64s** (Python 3.14.4, pytest 9.2.0). Together with the immediately preceding user results, the focused Tool approval/dispatch/invocation suite passed 39/39 and the API operation-registry selection passed 4/4. The compatibility correction checkpoint is validated.


### Canonical durable Tool invocation service composition

The durable Tool invocation service is now constructed by the canonical Toolbox application context rather than assembled directly inside `BetterVRamdAPI.__init__`. `ToolboxApplicationContext` retains the canonical conversation-database provider, availability and authorization services, declared-action dispatcher, and the shared operation-control callbacks. After the runtime graph binds the declared-action dispatcher, the context constructs exactly one `ToolboxToolInvocationService`.

`create_toolbox_application()` now binds this service as part of application composition. The API obtains the context-owned service and no longer constructs or binds a second invocation service. A narrow optional dispatch adapter remains available during the transitional API-host phase so existing API tests and Worker-facing behavior continue to use the established compatibility seam; a standalone owner application defaults to the context-owned declared-action dispatcher directly. The adapter does not cross the owner IPC boundary.

Added context tests for exact canonical capability wiring, single binding, and database/dispatch/cancel/Force Quit delegation. Extended the application composition test to verify invocation-service binding occurs as part of factory construction.

Commits: context construction `b5b14c0e6cdd5b4ec0e0ddc4bb041a7b7999a009`; application factory `35ada75f89f63b68903f8cd3a3bee5c293b5f558`; API adapter `878ee510c1ff9643720cfd7eb70353ef9b6992f9`; application test `780c0f45766fd18ec90609fc259c2b813826cee9`; context test `3e7668c6c15f4c089697da16a6eb6acc242793ca`.

**Validation pending.** Run:
```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application_context.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py \
  tests/test_api_server.py
```

This moves service construction into the application composition root, but it does not yet complete API attachment to a separate Runtime Owner. The API still supplies its transitional dispatch adapter, owns Worker turn/approval continuation routing, and currently constructs the application in its own process. The owner-side durable invocation RPC and cross-process event/continuation contract remain outstanding.


### Canonical durable Tool invocation service composition validation

User validation on Python 3.14.4 / pytest 9.2.0:
- Full plugin suite: **1,223 passed in 62.38s**.
- Toolbox application/context/invocation/API suite: **322 passed in 264.58s**.

The Toolbox suite included `tests/test_toolbox_application_context.py`, `tests/test_toolbox_application.py`, `tests/test_toolbox_tool_invocation.py`, `tests/test_plugin_approval_resolution.py`, `tests/test_plugin_invocation_events.py`, and `tests/test_api_server.py`. This closes the compatibility regressions from the canonical context and invocation-service composition. It validates the existing API-local adapter behavior and the application-owned invocation service, but does not validate an owner RPC invocation path or API attachment.

Next bounded slice: expose the context-owned `ToolboxToolInvocationService` through a strict `toolbox.tool.invoke` Runtime Owner operation and typed client method. The owner must construct trusted `ActionExecutionContext` values from a validated conversation identity, never accept caller-supplied authorization flags, and keep approval tokens, durable event state, Plugin/Integration dispatch, and Service leases inside the owner. The initial operation should create a new event and return the existing safe approval/result envelope. Approval continuation and cancellation/Force Quit must be separate explicit owner operations, tested over independent authenticated connections before API attachment.


### Runtime Owner Tool invocation RPC contract

Added the first owner-side RPC for the canonical durable Tool invocation service:
- `ToolboxApplication.dispatch()` now exposes `toolbox.tool.invoke` with an explicit field allowlist for declared action identity, JSON arguments, conversation identity, and optional Worker request/Tool-call metadata.
- The owner constructs `ActionExecutionContext("chat", conversation_id, True, True)` locally. Callers cannot supply authorization flags, an approval token, or an existing Tool-event ID. Approval capability material and durable event state remain owner-side.
- The operation calls the one context-owned `ToolboxToolInvocationService`, preserving existing availability checks, durable event creation, authorization, Plugin/Integration dispatch and Service leases.
- Approval-request permission tuples are normalized to JSON arrays for the bounded owner protocol. Failures return a safe structured envelope and preserve the exact durable Tool-event ID when the invocation service attached one; unexpected exception text is not returned.
- Added typed `ToolboxRuntimeOwnerClient.invoke_tool_action()` and `ToolboxRuntimeOwnerFacade.invoke_tool_action()`.
- Added application dispatch validation/authorization-context tests, typed-client/facade mapping tests, safe failure identity coverage, and an authenticated Runtime Owner IPC round-trip test.

Commits: application operation `79ba61cb2d0166a7499e78bf816a5fadcd841fc2`; typed client `e395e44c9ef7f3e38f7c1f13fe544af37ee7965c`; facade `e9a5b09c5db944f38704cf74fee4381ed27db189`; application/client/facade tests `23c8fcb9519b5f372bdc6909fb4f59b5da40ea4a`, `c22533620f4bd0f2b60781deb2ac4dfd66f800a1`, `db4df3d98b859d4db5f5f158731e8562e0fa6a7d`; safe failure envelope `dd7259b2805fbef5fcb629f95b68372d1d418c14`; additional tests `16f39b31cf89475e8b5f74bd46c2ae887a24ac28`, `0dace5b7a98a35370abdcc1a5710309953db068e`.

**Validation pending.** Run:
```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py
```

This adds the owner RPC boundary only. It does not move API attachment, approval continuation, cancellation/Force Quit, or Worker turn callbacks across IPC. Those remain explicit follow-up operations; do not attach the API yet.


**Validation passed:** the owner Tool invocation RPC slice was validated on Python 3.14.4 / pytest 9.2.0 with:
```
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py
```
Result: **45 passed in 10.04s**. This confirms the new dispatch operation, typed client/facade mapping, existing approval and invocation behavior, and the focused Runtime Owner IPC tests. It does not validate API attachment or the outstanding approval-continuation/cancellation/Force Quit RPCs.


### Runtime Owner Tool approval-continuation RPC

Added the owner-side `toolbox.tool.approval.resolve` operation:
- IPC accepts only `request_id`, exact durable `tool_event_id`, and the allowlisted decision (`allow_once`, `remember`, `deny`). Plugin/action identity and arguments are loaded exclusively from the durable event.
- The owner validates the event is still awaiting approval, reconstructs the trusted chat execution context, rechecks current Tool availability for approval continuation, and resolves the pending authorization against the exact event.
- `allow_once` obtains the one-use approval capability inside the owner; `remember` persists the existing scoped approval and continues the same event; `deny` closes the exact event as cancelled without invoking the Tool.
- The same `ToolboxToolInvocationService` resumes an approved event, retaining its event identity, request metadata, normal availability/authorization gates, and dispatch lifecycle. Approval mismatch remains an error and does not consume/close the pending event. Other continuation failures close the pending event with a safe error.
- Added typed owner client/facade methods, application-level tests for allow-once, remember, deny, mismatch, safe failure and payload allowlisting, plus an authenticated IPC round-trip test.

Commits: application operation `3c86b09fd4c1e8ea2aab02a8a528370eebfe44d5`; typed client `62bee15aee43375ba2933d65173ab33917a64c76`; facade `66336f03d82ac42a08bca56844827f6ddd5c8190`; application tests `558cda84dad14d5fbbee49b38d9e066a0eb5e0ae` and `ce52bb2cd1aa4c69c0949a2a7848dbef6f94a9ec`; client/facade tests `49d3135a8e9e767af098a92c97ab887532d8ee8b`, `cc05f53858918a08c1323d8ad07a1c4f49351599`; authenticated IPC test `108df54cc0e037399b95c95cc9320fa6ed1626a0`.

**Validation passed:** user ran the exact focused suite on Python 3.14.4 / pytest 9.2.0:
```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py
```
Result: **52 passed in 9.30s**. This validates the approval-continuation application operation, typed client/facade forwarding, and authenticated Runtime Owner IPC round-trip alongside existing approval and invocation behavior. It still does not validate API attachment or Worker-turn result delivery.

This RPC returns the owner-resolved durable event/outcome but does not yet deliver the result into the API process's live Worker-turn/native Tool-protocol continuation registries. That callback handoff remains an explicit API adapter concern. Active operation cancellation and Force Quit are the next owner RPC slice; API attachment remains blocked until both control paths and Worker-turn delivery are safely represented.

### Runtime Owner active Tool cancellation and Force Quit RPC

Added two narrowly scoped owner operations backed by the existing canonical `ToolboxToolOperationControl`:
- `toolbox.tool.cancel` requests cooperative cancellation for one exact running Tool event.
- `toolbox.tool.force-quit` requests process-specific Force Quit for one exact running Tool event.
- Both accept only `conversation_id` and the 32-character durable `tool_event_id`. The application validates the complete payload before calling the canonical control service.
- The existing control service re-reads the durable event, checks conversation/status and exact live operation metadata, then invokes the owner-held cancellation or Force Quit callable. No process callback, PID, plugin identity, or arbitrary method name crosses IPC.
- Added typed client and host facade methods, payload-validation tests, and an authenticated IPC round-trip that exercises both control paths against the shared live operation registry.

Implementation commits: application dispatch `d4c3e4423bff33f3b89111c64ddc2ec7065cffbf`; typed client `ba8c3650715a3f31dd9fee789421ecb4fd03a35f`; facade `c3832ec43316fa3b7be1262dcc2adec5938f4a30`. Tests: application `f44373e67f252195501e5cb1c07fb58591a72071`; typed client `4fbc0e99c6e7fcc2cd194a83ff9e187e0a0b5e32`; facade `9bc8183d3e7b940f1e1587f81128071e6db2e0d0`; authenticated IPC `2c80278e64a639fc94bade94ca43839604977ed1`.

**Validation pending.** Run:
```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_toolbox_tool_operation_control.py \
  tests/test_toolbox_tool_operation_state.py \
  tests/test_toolbox_tool_dispatch.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py
```

This adds owner-side process control, but does not yet solve API-to-owner attachment or Worker-turn delivery. In particular, a cancellation/Force Quit response only confirms the owner's request was accepted; the API host still needs a safe way to observe the durable terminal Tool event and resume/close the corresponding Worker turn without passing callable callbacks across IPC. Keep API attachment blocked until that result-delivery boundary is designed and tested.


### Runtime Owner Tool operation-control IPC validation

The owner-side exact-event cancellation and Force Quit slice is now user-validated. On Python 3.14.4 / pytest 9.2.0, the user reran the complete focused suite:

```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_toolbox_tool_operation_control.py \
  tests/test_toolbox_tool_operation_state.py \
  tests/test_toolbox_tool_dispatch.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py
```

Result: **84 passed in 5.52s**. This validates the operation-control service, typed client/facade methods, exact-event payload checks, authenticated IPC round-trip, and the adjacent invocation/approval paths. It does not validate API attachment or Worker-turn delivery.

Next bounded slice: define and test the owner-to-API durable Tool-event/activity delivery contract. The owner must retain authority over event creation, dispatch and terminal state; the API host must correlate those durable events with its own live Worker-turn continuation without sending callbacks or Worker objects over IPC. The contract must cover running activity, approval-pending state, terminal result/error, cancellation/Force Quit, bounded polling/notification behavior, and recovery when the API stream disconnects or reconnects. Do not attach the API or move CLI lifecycle commands to the owner until this boundary is validated.


### Durable Tool-event delivery contract: first implementation slice

The first API-host delivery contract is now implemented, with user validation pending:

- ToolboxToolInvocationService.invoke() accepts a separate, optional new_tool_event_id for a new invocation. It validates the 32-character lowercase hexadecimal identity and passes it to ConversationDatabase.create_tool_event(event_id=...). This is deliberately separate from tool_event_id, which continues to mean an existing awaiting_approval event being resumed. Supplying both is rejected.
- toolbox.tool.invoke accepts the optional new_tool_event_id, validates it at the owner boundary, and forwards it only to the canonical invocation service. The API/host can therefore know the durable event identity before execution begins.
- Added toolbox.tool.event.get, accepting only the exact 32-character event identity. It returns a bounded projection containing event/conversation/action correlation, request and Tool-call metadata, status, safe error, and timestamps. Arguments and result payloads are intentionally excluded; the invocation response remains the result channel.
- Added typed client/facade get_tool_event() methods and optional new_tool_event_id forwarding.
- Added ToolboxToolEventDeliveryService, a host-side adapter that generates the event identity, starts the owner invocation on a worker thread, polls durable event snapshots while the invocation runs, and notifies a host callback when status/timestamp changes. It suppresses the initial pre-dispatch pending state, delivers running, awaiting_approval, and terminal changes, tolerates the expected not-yet-created event response, and fails closed on mismatched/invalid event snapshots. Callback exceptions do not alter the owner invocation.
- Added tests for host-generated event identity persistence, strict owner payload validation, bounded event projection, typed client/facade lookup, authenticated IPC lookup, live running-to-terminal delivery, fast approval-pending delivery, missing-event handling, and identity mismatch rejection.

Implementation commits:
- Invocation identity: cb859adc891fab7fc46514c265d7c6e561f8ecbc
- Owner event projection: 76f6692e167357238ad817fcdcc7b218e23df892
- Typed client: cc6711eadd30137d1fdcc97c102784b10b3f8837
- Host facade: 4d84bc6486929d7e3fd0e5249d1f870c7c0b6692
- Delivery adapter: 04b8854799f9d2adaf1e57539f6201dfa1a07cd1
- Delivery integrity handling: a681a6f2bb0ebd1deec094972389acc1eae538d8
- Application tests: 5fb03086758220faa33defea0ec6e9a7557ed5bc
- Client/facade/invocation tests: ead4ef41eb38894a669baed506e7a5ec319d7f00, 0eae737a67d7bb0d1ed0f18c318f31cf29611869, c18093de6a01310c9e974bc16f41adf452b3ab36
- Authenticated IPC test: b2e91f0ebf4b2e88737c3e9ef92096aa64068ac5
- Pending-state suppression: 9f842ba6e3d79a9f16453e6975a4e745a11d1670
- Optional local event-reader injection: 3f09f426995702c272650f1830fc88031d37fcb9
- Local event-reader regression test: 283e65143aea0c4446d3e8223bac9559229e4ad6
- Event-reader constructor wiring fix: 115b232883fde4a6838f2fb5363ddd58e0e1346b
- Optional invocation-kwargs compatibility: 739ad627c0ca92dcce065aae145441eab026b34f
- Optional facade-kwargs compatibility: e747e918f0dc962521371289ef0270b6ff3b158d
- Facade event-identity forwarding assertion: 4a7082abab95e60467f496f475796e8f98944847

Validation pending. Run:

```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_tool_event_delivery.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py
```

This establishes the durable event identity and retrieval contract plus a reusable host-side polling adapter. It does not yet wire that adapter into BetterVRamdAPI, move Worker-turn continuation registries, or attach the API to the separate owner. The next step after this validation is to integrate the delivery adapter with the API's native Worker Tool-call path and approval continuation, preserving the existing Worker-thread callback/turn ownership in the API process. API attachment remains blocked until that integration is tested end-to-end.


### Tool event delivery validation follow-up

- User ran the new event-delivery focused suite. The delivery adapter's six tests passed, but the wider application/owner suite exposed a missing local binding in `toolbox.tool.invoke`: the host-supplied `new_tool_event_id` was accepted by payload validation but was not extracted in that operation branch before forwarding it to the invocation service.
- Fixed the invocation branch to validate the 32-character lowercase hexadecimal event identity locally and pass it to the owner-side invocation service. The same validation already exists on the dispatch branch; this keeps invocation and dispatch contracts consistent.
- Fix commit: `76b7b2ce723d2458627b109b661f1e601e58ecad`.
- Validation is pending. Re-run the focused application and owner tests before wiring event delivery into the API Worker path.


### Native Worker Tool-event delivery wired to the API host

The durable event-delivery adapter is now connected to the native API Worker Tool-call path:

- `BetterVRAMdAPI` accepts optional owner/delivery-service injection for deterministic embedding and tests. In normal operation it lazily attaches to the persistent owner using the canonical Installation Manager state path, then lazily constructs `ToolboxToolEventDeliveryService`.
- Normal native Worker Tool invocations now go through the owner-backed delivery adapter. Functional/demo test mode remains on its existing local runtime path.
- Owner event snapshots are bridged into the API process's `ToolboxToolActivityService`. Added `publish_event` to correlate bounded event metadata with the exact host-local Worker callback or stream publisher. No Worker callback or continuation object crosses IPC.
- Tool approval continuation is routed to the same owner when the API has attached to it. The API still owns `LiveWorkerTurnRegistry` and pending native Tool-protocol continuation, and uses the owner-returned event/outcome to resume that Worker turn.
- Once an owner is attached, cancellation and Force Quit are sent back to that same owner, which holds the exact live process callbacks. Legacy API-local behavior remains for API fixtures/paths that have not attached to an owner.
- Added tests for bounded owner snapshot publication and the API-to-Worker activity bridge.

Implementation commits:
- Activity snapshot publication: `e2a360b56873e0d8b1128c785377254eb549012f`
- API native Worker owner delivery and lazy attachment: `1ea2821fbc5d1e12a8ba16f7c31a6eeb6cfe8446`
- Owner approval and operation-control routing: `830fce5959e9dbe8d366eb62efefbcc97b104285`
- Activity publication tests: `dbac1f7ca8f20acaeba776638152c61a1eb9f001`
- API Worker bridge test: `41c31c1c87a9234942fcd86b225897f77833da0c`

**Validation passed:** user ran the exact focused suite on Python 3.14.4 / pytest 9.2.0:

```bash
.venv/bin/python -m pytest \
  tests/test_api_tool_event_delivery.py \
  tests/test_toolbox_tool_activity.py \
  tests/test_toolbox_tool_event_delivery.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_toolbox_tool_operation_control.py \
  tests/test_toolbox_tool_dispatch.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py
```

Result: **100 passed in 11.07s**. This validates the host activity bridge, native Worker owner invocation adapter, approval/cancel/Force Quit owner RPCs, and the adjacent event/invocation tests.

It does not yet mean the whole API is attached to the owner: existing Toolbox Manage/runtime lifecycle routes still need to be moved from the API-local graph to the facade, and the API constructor still has transitional local composition. Do not mark API attachment complete until those lifecycle operations and end-to-end Worker approval/cancel/Force Quit flows are validated.


### API lifecycle delegation test isolation

- The lifecycle-delegation slice now routes API Start/Stop/Force Shutdown, runtime snapshot, and startup Auto-start operations through the persistent Runtime Owner facade. The API still retains its transitional local composition graph; removing that graph remains part of this same migration.
- A timing audit found that only the shared `api_server` fixture explicitly selected the in-process lifecycle runtime. Several tests in `test_api_server.py` construct and start `BetterVRAMdAPI` directly, so they could fall through to `ToolboxRuntimeOwnerFacade.connect()` and start/attach to the persistent owner during unrelated HTTP adapter tests.
- Added an autouse test isolation fixture: API tests use the in-process runtime by default, while explicitly injected `toolbox_runtime_owner` instances still exercise the owner-backed adapter. Dedicated Runtime Owner IPC tests remain responsible for real owner startup/authentication.
- Added direct assertions for the default in-process path and explicit owner injection. No production lifecycle behavior was changed by this test-only fix.
- Commits:
  - `ad0f918b92145cd1749ff15ece603933d81a31dc` test isolation fixture.
  - `ed2139d5f3a97303ea7268da4fbaeebc41145f5d` adapter seam tests.

**Focused validation pending.** Run the new seam tests and representative direct-start paths before considering a full API test run:

```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_api_test_lifecycle_adapter_uses_local_runtime_by_default \
  tests/test_api_server.py::test_api_test_lifecycle_adapter_preserves_explicit_owner_injection \
  tests/test_api_server.py::test_api_runs_tool_auto_start_only_after_listener_and_workers_are_live \
  tests/test_api_server.py::test_bearer_authentication_rejects_missing_and_accepts_valid_token \
  tests/test_api_server.py::test_api_start_rolls_back_when_thread_start_fails \
  tests/test_api_server.py::test_api_starts_queue_consumers_for_configured_parallel_capacity \
  tests/test_api_server.py::test_queue_worker_wakes_after_request_submission \
  tests/test_api_server.py::test_static_web_shell_is_public_but_api_still_requires_auth \
  tests/test_api_server.py::test_api_start_marks_incomplete_tool_events_interrupted
```

This targeted run should avoid persistent Runtime Owner startup while still exercising the direct API startup cases that previously bypassed the shared fixture. Do not request the complete `test_api_server.py` suite until this targeted run confirms the isolation works.

### API lifecycle adapter test-double contract correction

- The focused API test-isolation validation passed: 10 selected `test_api_server.py` tests passed in 57.41s, confirming representative direct API startup paths no longer start or attach to the persistent Runtime Owner unexpectedly.
- The adjacent owner/event suite reported one failure in `test_api_toolbox_lifecycle_adapters_delegate_only_to_persistent_owner`. The fake owner exposed `runtime_snapshot()`, but the API adapter correctly calls the facade contract `plugin_runtime_snapshot()`. The production facade implements that method; the failure was a stale test-double interface.
- Updated the fake to implement `plugin_runtime_snapshot()`. No production behavior changed.
- Fix commit: `62a59d50d400b1799f74ebacd95ca39ad4d81b72`.
- **Validation pending:** rerun the focused owner/event suite. Do not request the full `test_api_server.py` suite; the targeted 10-test run is sufficient for the isolation checkpoint.


### API lifecycle delegation validation checkpoint

The user reran the focused owner/event suite after correcting the API lifecycle test double:

```bash
.venv/bin/python -m pytest \
  tests/test_api_tool_event_delivery.py \
  tests/test_toolbox_tool_activity.py \
  tests/test_toolbox_tool_event_delivery.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_toolbox_tool_operation_control.py \
  tests/test_toolbox_tool_dispatch.py \
  tests/test_toolbox_tool_invocation.py \
  tests/test_plugin_approval_resolution.py \
  tests/test_plugin_invocation_events.py
```

Result: **101 passed in 6.23s**. The user also reran the nine-test API lifecycle-isolation selection plus the newly added adapter assertion: **10 passed in 57.41s**. This confirms the API lifecycle adapter delegates to the persistent owner, its default test path remains local, explicit owner injection is preserved, and Worker Tool-event/approval/cancellation/Force Quit delivery remains green.

Do not run the full `tests/test_api_server.py` suite for this checkpoint. The user has explicitly asked to avoid it because it takes more than 30 minutes. Use focused API selections and the owner/event suite.

**Remaining in this migration:** the API constructor still eagerly creates a caller-side Toolbox application/runtime graph and exposes transitional local graph adapters. Do not remove that graph until the remaining API Toolbox routes that still depend on its Integration, Managed Service, package mutation, and settings/runtime services have been moved behind the owner or a deliberately shared API-independent service. The next slice must stay on this API-to-owner migration, not add unrelated CLI features.


### Owner-side package uninstall operation

The next API-to-owner migration slice moves the uninstall transaction and its runtime safety guards into the persistent Runtime Owner:

- Added the allowlisted `toolbox.package.uninstall` application operation. Its IPC payload contains only `plugin_id` and `data_policy`; package paths, registry state, dependency references, credentials, and runtime callbacks remain owner-side.
- The owner acquires the Plugin runtime mutation guard first, then the Integration package-mutation barrier, then invokes the existing shared `PackageManagementService.uninstall_package()` transaction. It supplies the owner's active Managed Service references and dependency-release callback, and always releases the Integration barrier after a successful acquisition.
- Delete-data credential-store creation is lazy and occurs inside the owner. The result is reduced to a bounded JSON-safe uninstall outcome.
- Added typed client/facade methods. The API DELETE adapter now delegates production uninstall to the persistent owner and maps the returned domain error code to the existing HTTP status contract. API tests that explicitly select the in-process lifecycle seam continue to dispatch through their local test application; production does not use that seam.
- At this checkpoint, package install and the remaining Integration instance/configuration routes were still outside the owner. Package update is moved in the following slice below. The API's transitional local graph remains.

Implementation commits:
- Owner operation: `4d384a09d7cc12a1a19ca57a02248a6437b6ea8c`
- Typed client: `58620d7283c5489626a1e1fefddbf94163a2b2ba`
- Facade: `59eca10398945ebab3e9667d2cc6453f626c34b9`
- Application tests: `8bb4f94c60e98f8a452dd3326e5fd4fa9ca3125c`, `c43ba1064215adb9e69a5cd65fe0da06eaf347dd`
- Client/facade tests: `9fef9de266ef2516b87703b850443520bb3af4df`, `5f3ca11dc583247c09a43a7c20a2bdc3e935a121`
- Authenticated IPC test: `41e717da4cb4596593550720973d28a7c116722a`
- API adapter: `b57dde2124be832527d9378a78404c16ea1092b3`, `42ce6eb9ca32022d9f3350768e1d869461310226`
- API adapter test: `748c7b86db972ee610eadc16031214a59c0d1598`
- Preserve credential-cleanup-pending semantics when native credential storage is unavailable: `a888c18b71b1f38496349196b4fa8c0a5320fdda`
- Synchronize replaceable API stores and runtime guards in the explicit in-process test seam: `8c1c25511d586b7db4b3adf5532625a01307f940`, `e210c2eff5c4e74ebe0da52d708c7a58797a7b0e`

**Validation passed:** user ran the exact bounded suite on Python 3.14.4 / pytest 9.2.0: **97 passed in 45.70s**. This validates the owner uninstall operation, typed client/facade, authenticated IPC, API uninstall adapter, and shared journaled uninstall service. The full `test_api_server.py` module was not run.


```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_api_tool_event_delivery.py \
  tests/test_api_server.py::test_plugin_api_uninstalls_registered_package \
  tests/test_api_server.py::test_plugin_api_explicit_delete_policy_removes_configuration \
  tests/test_api_server.py::test_plugin_api_rejects_unknown_uninstall_data_policy \
  tests/test_api_server.py::test_plugin_package_mutations_are_blocked_while_runtime_is_active \
  tests/test_plugin_uninstallation.py \
  tests/test_package_management_service.py
```

This checks direct application orchestration, typed client/facade forwarding, authenticated IPC, the API adapter, existing uninstall behavior, and the shared journaled service. It does not validate the full API server suite or standalone CLI update/uninstall.


### Owner-side package update operation

The next package-mutation adapter in the API-to-owner migration moves **package update** into the persistent Runtime Owner:

- Added the allowlisted `toolbox.package.update` operation. Its payload contains only the target `plugin_id` and the API-created temporary package-file path. The package bytes are not sent over the bounded 1 MiB IPC frame; the owner opens and validates the regular, non-symlink file through the existing `PackageManagementService`.
- The owner acquires the Plugin runtime mutation guard with `stop_if_active=True`, then the Integration package-mutation barrier, and only then calls the shared journaled `update_package()` transaction. Active Managed Service references are obtained from the owner-held runtime graph and supplied to the transaction.
- Added typed client and facade methods. The API update adapter now delegates to the owner in production and retains the explicit in-process application seam for tests. The HTTP handler is limited to request validation, bounded Base64 decoding, temporary-file staging/cleanup, and existing HTTP error mapping.
- The owner returns only the bounded updated package identity/status fields.
- Package install is deliberately not included in this slice: its existing Server-Sent Events progress callback is host-local. Moving it without an owner-to-host progress channel would silently remove live installation progress. Install remains the next package-mutation adapter after a progress-preserving bridge is designed.

Implementation commits:
- Owner update operation: `2129b43f1ef5abb38ccc5221c22b7948b39ff203`
- Typed client: `19a1b3feb0b6835d5ff2beb8a4ce6a2428831c1e`
- Facade: `50b486cd55b5e11b6f9af1ce45e62c5d950be8e3`
- API method: `9cb1523f6e4fe89f603c79dd979f2c96df6f19a4`
- HTTP adapter: `f14ea56c0309c7469811282d230d39033355334d`
- Application guard tests: `5c2923f17a3a46eafb3131b1fa042949e9070b32`
- Client/facade tests: `219aec50599277d9ec50b40221cf0263e8d76479`, `af57822828be2b0ded1e47ad47a0760333843b39`, `49cf5bc330b5d0ebb887662d277366959cfbf5a0`
- Authenticated IPC test: `a1261d0d11bc06fbeca680f0e6831b8d9e00e306`
- API adapter test: `85a8ac3a532e3f793dc9b62c5ef8c2d7d4a14367`
- Test import correction: `6d1a0ac1bd5c0a67d20db7b28e35d65582d22a19`
- Explicit in-process API test-seam store synchronization: `23da7c4e6be19998c30ab14905ddddf68a68424c`
- Preserve package-inspection error codes across owner IPC: `3af876745bdf44bad3b96ef75aa7d38db9291134`
- Reject NUL and non-absolute package source paths at the owner boundary: `8c63b1dafd8a0919d04ef73e9cf9c858450ee00b`
- Owner package-path validation tests: `1e0b7a85a64ff46a83eea1c310c3b760d6ad030b`, `b4529fbe70e722a350caa494d2fdb8d6b7d8c51d`
- Preserve package update HTTP validation statuses across remote errors: `f056b852f5dc60c068355f543da9c84c4151a4c7`
- Preserve the existing HTTP update response field names: `0f9fdeeb61a85cbef11611281062301f30e0f500`

**Validation passed:** user ran the exact bounded suite on Python 3.14.4 / pytest 9.2.0: **93 passed in 23.87s**. This validates the owner update operation, mutation guard ordering, typed transport/facade, API delegation and response compatibility, plus the shared update transaction. It does not validate standalone CLI update, package install owner migration, or full API server behavior.


```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_api_tool_event_delivery.py \
  tests/test_api_server.py::test_plugin_api_updates_installed_package_and_preserves_install_timestamp \
  tests/test_api_server.py::test_plugin_api_update_rejects_mismatched_and_non_newer_packages \
  tests/test_package_management_service.py \
  tests/test_plugin_updates.py
```

This validates the owner operation, mutation guard ordering, typed transport/facade, API delegation, and the shared update transaction. It does not validate standalone CLI update, package install owner migration, or full API server behavior.


### Owner-side package install operation with live SSE progress bridge

The next package-mutation slice moves **package installation** into the persistent Runtime Owner while preserving the existing WebUI Server-Sent Events contract:

- Added the allowlisted `toolbox.package.install` operation. The API still validates and decodes the upload, writes a private temporary package file, and sends only its absolute path plus a random 128-bit operation identity over authenticated IPC. The package bytes are not sent through the owner frame.
- The owner constructs `PackageManagementService` from its canonical registry, package root, Installation Manager state, and Plugin configuration store, then runs the existing journaled `install_package()` transaction.
- Added bounded, in-memory progress tracking to the owner application: at most 16 tracked install operations, 512 retained progress events per operation, monotonically increasing sequence numbers, and 512-character message bounds. Progress polling is read-only; records can only be closed after the install operation is terminal.
- Added typed client/facade methods for install, progress polling, and progress cleanup. The potentially long install request uses a dedicated 30-minute socket timeout; short status/control RPCs retain their normal timeout.
- Package inspection errors cross IPC with a private `inspection_*` namespace and are translated back to their original public API error codes/statuses at the host boundary.
- The API SSE handler now runs the installation request on a background thread and polls the owner concurrently. It relays the same `progress`, `complete`, and `error` SSE event names. A disconnected browser does not cancel or interrupt the owner transaction. Non-streaming install requests close their progress record after completion.
- The direct API installation transaction has been removed. The API retains upload validation, temporary-file staging/removal, HTTP error mapping, and SSE presentation. The in-process lifecycle path remains an explicit test seam only.

Implementation commits:
- Owner progress state and install operation: `66bf4868d7a4749afb1c475b216030dc960f1aaf`
- Owner application progress tests: `620edb8d6d95946425fdb44a9399a985acad2d27`
- Typed owner client: `3ebd939e576a93b4f2a9b6df5cdaac0e38962a21`
- Typed client tests: `705cc6ff9e74a86c0aa1d62d7a7795f5db6a7e08`
- Owner facade: `d22cba19bb9928941a9ab937ab32588f3c1e5c2e`
- Facade tests: `720f45afab6a65e4be84bcd191bae8bfff1201c3`
- API owner install adapter: `2be4adf9e534d0cfadea3518c77763b5a5e2f040`
- Concurrent SSE progress relay: `5a2c2fd289eedb6e2c7bad5f266edb1d052de859`
- Route install through owner: `f8fa13f9a91fd0a5ee9d9ab8ade7bb000db53e34`
- Non-streaming progress cleanup: `a40726a96932c0354c4f312ab113ad0c2198feff`
- Preserve the existing isolated API-test Installation Manager root when using the in-process seam: `091c3e62c14af0ca218fa72955e3f6777d0ebffe`
- Preserve package-install validation HTTP statuses for remote owner errors: `aea03d70cddd806c50a1a43a37ab98fe16519663`
- Authenticated concurrent progress IPC test: `33f44fa16486b5d209ab50183f790f969b68d5de`
- API SSE progress regression test: `44438c3892f7f0e7929564ca456063197e399081`
- Read the SSE regression through its terminal event without waiting for connection EOF: `2988216d6a4656995e3765e09bbfe45455b282a8`
- Preserve PackageInspectionError identity over owner IPC: `1237abb8ff6b47dec54cf5eb691885350de25f10`, `81822c7ce4cc1592d7626dc66eda42a6ed494275`, `e01ddf82c5aaae7f983e65c33b5ccf10e15007a4`
- Preserve the same inspection error code through the explicit in-process API test seam: `074311144b0d1ac10f9eeb2d67614e6a667d8e4d`
- Give the long-running install RPC its own extended socket timeout rather than the short control-RPC timeout: `2bbb19978f2673f10b98cddddd2235b6a2e958ac`; test: `1a2777edceedf5a9665ab25ca36a304c16eb4576`

**Validation pending.** Start with this bounded suite. It avoids running the full `test_api_server.py` module:

```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_api_tool_event_delivery.py \
  tests/test_api_server.py::test_plugin_api_installs_registers_lists_and_looks_up_package \
  tests/test_api_server.py::test_plugin_install_sse_relays_owner_progress_and_completion \
  tests/test_api_server.py::test_plugin_api_rejects_duplicate_and_invalid_package_uploads \
  tests/test_package_management_service.py \
  tests/test_plugin_installation_manager_execution.py
```

This checks owner dispatch, bounded progress lifecycle, concurrent authenticated polling while installation is active, the existing HTTP install response, SSE progress/completion, upload validation, and the shared journaled install execution. It does not validate standalone CLI install/update/uninstall or the full API server suite.

### Owner-side package install RPC timeout validation

- The first focused run after the owner-side package-install migration reported **156 passed, 1 failed in 45.82s**. The failing test was `test_authenticated_owner_ipc_streams_package_install_progress_concurrently`: the install service was never entered because the client failed before dispatch.
- Root cause: `RuntimeOwnerClient` correctly used a dedicated 1,800-second install timeout, but `RuntimeOwnerUnixConnection.connect_authenticated()` passed that value into the generic 30-second timeout validator. This rejected the connection before the install RPC could reach the owner.
- Corrected the authenticated transport to keep connection establishment and capability authentication bounded to at most 30 seconds, then apply the requested (maximum 1,800-second) timeout only after authentication for the RPC response. The default timeout validation remains capped at 30 seconds for ordinary calls.
- Added a transport regression test asserting the handshake uses 30 seconds while the authenticated RPC socket receives the 1,800-second timeout.
- Fix commits:
  - `4cdb3a9f13c077ded8ff5a5d8e67157f04628000` — allow bounded long-running Runtime Owner RPC responses.
  - `9244929466eef6a312da6be261df1b32a8c04dc9` — test bounded authentication and long Runtime Owner RPC timeout.
- **User validation passed:** the bounded owner/install/API/package suite, including `tests/test_runtime_owner_transport.py`, completed with **157 passed in 29.35s** on Python 3.14.4 / pytest 9.2.0. This validates the timeout regression, authenticated concurrent install-progress IPC, owner/client/facade/application paths, selected API install/SSE/upload-validation routes, and shared package-management/install execution tests.
- This checkpoint validates the API-to-owner package-install migration and its long-running RPC transport. It does **not** validate standalone CLI install/update/uninstall, Windows named-pipe transport, or full Runtime Owner lifecycle completion.

### Global Toolbox Auto-start setting through the Runtime Owner

- Began removing the remaining API-local Toolbox settings access with the global Auto-start master switch. Added allowlisted owner operations `toolbox.settings.get` and `toolbox.settings.set`; the canonical `tool_availability_store` is read and mutated only inside the owner application.
- Added typed client and host-neutral facade methods for reading Toolbox settings and persisting the Auto-start master switch.
- The API GET/POST `/v1/plugins/settings` handlers now use those owner-facing methods. Production attaches to the persistent Runtime Owner; the explicit in-process API test seam dispatches through the same `ToolboxApplication` operations.
- The set operation validates an exact boolean at the owner boundary and rejects unknown payload fields. Existing HTTP request validation and response shape are preserved.
- Implementation commits:
  - `bfe696cc445e6c303cf368e28412a51e6d738161` — owner application operations.
  - `09edfcd074622b789dff8cdb30ce91b5fd3b35ba` — typed owner client.
  - `150e47d1701f8dd78afdb272ccf0a07487b79737` — owner facade.
  - `943443b76480752f132d3ee3b0db91d50e4ee7ff` — API delegation.
  - `487a0f00db4bea2f1ba447525ed550bf015a46b9`, `d06fa3b4e58d8c83afdc9612536c1b780380d2af`, `649ba71bb9e108023f0589ccd3e23b1369668b1e`, `d2014df2d745a8b7845054af3d00bd6b61878fce` — application, client, facade and API adapter tests.
  - `fa39425cf44d7d0e4f8a85bb8e399fa18fff0b43` — bind owner settings to the canonical `tool_availability_store` field.
  - `e3910de5d7c17d8c3edf27aa9706ee6acd0f6b73` — formatting-only API adapter cleanup.
  - `76904eb9f1c1817d6de8bf1ff6f6f3ccb3e6325c` — formatting-only owner dispatch cleanup.
- **Validation command used** (bounded selection; the full `test_api_server.py` module was not run):

```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_api_server.py::test_toolbox_auto_start_settings_api_reads_and_persists_master_switch \
  tests/test_api_server.py::test_api_toolbox_settings_delegate_to_injected_runtime_owner
```

- This slice moves only the global Auto-start master setting. Per-Tool availability, Auto-start overrides, any-chat authorization, Tool-result summary preferences, sandbox policies, and Integration instance/selection routes remain to be migrated. The API's transitional local graph is not yet removable.


- First user validation of the settings slice: **69 passed, 1 failed in 27.59s**. The sole failure was the application unit test fixture still injecting the store under the stale `plugin_tool_availability_store` attribute, while the real application context and production dispatch use `tool_availability_store`.
- Corrected only the test fixture to inject the canonical `tool_availability_store` field; production code was unchanged. Commit: `70b062996bb71d6907ba84b5d3ed2f2008874aa5` — fix Toolbox auto-start owner test fixture.
- **User revalidation passed:** the bounded settings selection above completed with **70 passed in 13.54s** on Python 3.14.4 / pytest 9.2.0. This validates owner application dispatch, typed client/facade forwarding, Runtime Owner paths, and both selected API settings routes. The global Auto-start master-setting slice is closed.

### Global per-Tool availability through the Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added the allowlisted owner operation `toolbox.tools.availability.set`. It accepts exactly `plugin_id`, `component_id`, and an exact boolean `enabled`; chat scope and additional fields are rejected.
- The operation delegates to the canonical `ToolAvailabilityService.set_global()` inside the owner application. Manifest declaration checks, installation identity, and the persisted availability update therefore use the owner's application context and canonical store.
- Added the typed Runtime Owner client and facade methods. The API's global `POST /v1/plugins/tools/availability` branch now delegates through the API owner adapter; production reaches the persistent Runtime Owner, while the explicit in-process API test seam dispatches through the same application operation.
- Preserved API validation and error mapping for malformed identifiers, missing/mismatched manifests, and undeclared Tool components. The chat-scoped availability branch remains separate and unchanged; this slice does not migrate per-Tool Auto-start or any-chat authorization.
- Implementation commits:
  - `a50671df297de45d01487723281b2e64abd72147` — owner application operation.
  - `1e0bb8476c9e7d78517e99d3a226da86ce17f714` — typed owner client.
  - `eed718598ae62a95ba9e4ed8c5c1973b971d6b03` — owner facade.
  - `12b84a93882a01a8d0ccf0af67681a742a9af089` — API delegation.
  - `89db7f2e2d8a74f3ebe7f6f87470f761735c74a9`, `5a4ade0c9f06305d30c82dfdc19457596840eaff`, `14e145b4ee9d5ba8fc879ef604afbc9c241cefce`, `b35d57f1c279c05f913150e430e5ca1d0a94a215` — application, client, facade and API adapter tests.
- **User validation passed:** the bounded selection completed with **74 passed in 32.99s** on Python 3.14.4 / pytest 9.2.0. This validates owner application dispatch, typed client/facade forwarding, Runtime Owner paths, global availability persistence, chat-scoped availability regression coverage, rejection when global availability is disabled, and API delegation through the injected owner seam. The full `test_api_server.py` module was not run.
- Exact bounded command used:
```bash
.venv/bin/python -m pytest \\
  tests/test_toolbox_application.py \\
  tests/test_toolbox_runtime_owner_client.py \\
  tests/test_toolbox_runtime_owner_facade.py \\
  tests/test_toolbox_runtime_owner.py \\
  tests/test_runtime_owner.py \\
  tests/test_api_server.py::test_plugin_tool_availability_api_persists_global_and_chat_state \\
  tests/test_api_server.py::test_plugin_tool_availability_api_rejects_chat_enable_when_global_disabled \\
  tests/test_api_server.py::test_api_global_tool_availability_delegates_to_injected_runtime_owner
```
- The global per-Tool availability slice is closed. Per-Tool Auto-start overrides and any-chat authorization have since been migrated in their own slices. Tool-result summary preferences, sandbox policies, chat-scoped availability, and Integration instance/selection routes remain separate migrations.


### Per-Tool Auto-start preference through the Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added the allowlisted owner application operation `toolbox.tools.auto-start.set`, accepting exactly `plugin_id`, `component_id`, and an exact boolean `enabled`. Chat-scoped or extra fields are rejected.
- The canonical `ToolboxApplicationContext` resolves the installed manifest and requires the target component to be declared as a Tool. It updates only that component's entry in the reserved `bettervramd_auto_start_tools` object; unrelated plugin configuration and other Tool preferences are preserved. A malformed existing preference value fails closed rather than being overwritten.
- Added `PluginConfigStore.update_config()` for an atomic read/transform/write under the store's re-entrant lock. The Auto-start operation uses this mutation path to avoid lost updates between concurrent owner operations.
- Added typed Runtime Owner client/facade methods and API adapter delegation. The new `POST /v1/plugins/tools/auto-start` route validates the exact payload and preserves the established API error mapping.
- Toolbox Manage/Settings now writes this preference through the dedicated owner-backed endpoint instead of reading and replacing the complete plugin config object. Existing config reads remain for rendering and schema-declared Tool settings; their separate write path is not part of this slice.
- The global Auto-start master switch, global Tool availability, chat-scoped Tool availability, and startup evaluation logic are unchanged.
- Implementation commits:
  - `483e8798c71e7db22e9a209c87c2b39e934c34aa` — owner context preference operation.
  - `86892a56efabd7f7126981e8dd9b9aaf73c7152b`, `a994242ea7cff499a9b81e32fe0a30ca12d59363` — atomic config update and context integration.
  - `c12958a5a4b033567da80ac1ba5bc638903dda80` — owner application dispatch.
  - `f80e9bd5b91f49b02420d3f0f24bc4425c19fa20`, `1cc9c97d7c676d000063d773a66b7c22d183f58d` — typed client and facade.
  - `9ab0e3a929b8916db1c99986e942cc1313b17e5a`, `52634841e49aeacbedc39ef00598b8facc17d3c2` — API adapter and route.
  - `951b35f41dfa2859364493ca767bb91059e009b8` — WebUI preference write migration.
  - `45a5fabb4c3a36db3df49712502711d9c57dfde4`, `d2bc359556d4fb1329c849e57e24f5e2db3609d9`, `cab94ccf849e8e09b4895821f890b83ecd24795d`, `07427cf85aace1d63294be960fe1959440acefc5`, `945a764e8e0eaef482085ea18f83eedd5e4f4e7b`, `f611064210660c6aaedd5aec5e982c3d37cb993f`, `327ecb218dd19f9ccc5f3c84d52928067d0a5935`, `93b885ffbc4d85ae11b30b4a8151cf6188f00ca6`, `5701bd96c7da7419934a4999a84d075be01db442`, `3b7278917f807d560ff2c93a64d351321e339e7e`, `ce612f249a35a07e1ec9c0532658c3d2edf57307`, `9d58f49d500b0bab1c60767c420dc8c305a390ac`, `a006f903ba0f0f0cfc4d92a58e42bcbff5f52e5e` — focused tests and route/UI coverage.
- Initial user-run validation: Python **109 passed, 1 failed** in 38.80s; Node **24 passed, 3 failed**. The Python failure was a test-only `BetterVRamdAPI` capitalization typo. The three Node failures were stale source-location/implementation assertions after the Runtime Owner migration: whole-config serialization is no longer used for this preference, package mutation guard moved to `toolbox_application.py`, and Force Shutdown's unrelated-operation protection moved to `toolbox_application_runtime.py`.
- Test-only corrections:
  - `a8e698e457697f1ebfafbc51cd14c3652eb7139b` — correct API class reference.
  - `b15a7cdb73bc80e0f7ef7017ca5b971f44b3f394` — update Toolbox navigation assertions to follow Runtime Owner ownership boundaries and remove obsolete whole-config serialization expectation.
- **Latest user-run Python validation passed:** **110 passed in 26.25s** on Python 3.14.4 / pytest 9.2.0 across the exact focused selection below. No Python failures remain.
- The accompanying Node run reported **25 passed, 2 failed**. Both failures were stale source-location assertions in `tests/test_toolbox_navigation.js`: the any-chat policy callback now belongs to `ToolboxApplicationContext` and its API mutation route delegates to the owner; Force Shutdown uses the runtime's `stop_integration_connection` callback rather than directly calling the Integration registry from the API.
- Test-only correction commit `6ad7cf059f568e1c2b1e5675391390d9937cdf82` updates those assertions to follow the current ownership boundaries.
- **Final user-run validation passed:** the focused Python selection completed with **110 passed in 26.91s** on Python 3.14.4 / pytest 9.2.0. `node --test tests/test_toolbox_navigation.js` completed with **27 passed, 0 failed** in 248.48ms.
- The two validation suites are green. The per-Tool Auto-start preference migration is closed; no production changes were needed after validation, only the stale Node assertions were corrected.

### Per-Tool any-chat authorization through the Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added the allowlisted owner application operation `toolbox.tools.any-chat-authorization.set`. It accepts exactly `plugin_id`, `component_id`, and an exact boolean `enabled`; chat scope and additional fields are rejected.
- The owner delegates to the canonical `ToolAvailabilityService.set_any_chat_authorized()`, which verifies the installed manifest and Tool component, keys the stored permission to the current installation identity, and returns the existing availability/authorization review. The permission remains independent of global availability, per-chat selection, and Auto-start.
- Added the typed Runtime Owner client and facade method. The API adapter now delegates the existing `POST /v1/plugins/tools/any-chat-authorization` route to the persistent owner; the explicit in-process API test seam dispatches through the same application operation.
- The read-side authorization callback remains in `ToolboxApplicationContext.any_chat_authorized()` and continues to consult the canonical owner-side availability service. Tool invocation authorization semantics are unchanged.
- Toolbox Settings UI and endpoint payload are unchanged. This slice changes ownership of the preference write, not the meaning or reach of the permission.
- Implementation commits:
  - `22b39ce8fa46e84fc9a15226bb8e16a415bdeb4f` — owner application operation.
  - `dc38c03b36a810ebe46d301b0c18b28b0a769179` — typed owner client.
  - `388d72fa5228dc637cca6f103853e98ab5ed2e3a` — owner facade.
  - `8a901c5894f47850c5445d79ae821a90545ab829`, `26cb8999cb2aef9e46d5c0b095a09a6fa8c1c010`, `e6afa63295ae348895a1c51c7661ade4ceed24ec` — API adapter and route delegation.
  - `8e97399d52123316a8294429f9388d74c991921e`, `244edf5fd90a6de7bab57137b12728aa7c402f92`, `e8205d4e8d33797b3990ef1c55284c2f59670c41`, `d0160246a36eb275ea54e3ae92d5d74b8da0f578`, `eec088cef7048f9a501c3679b68816d1ea8d0e94` — application, client, facade, API and WebUI source regression coverage.
- **User validation passed:** the bounded Python selection completed with **81 passed in 25.05s** on Python 3.14.4 / pytest 9.2.0. `node --test tests/test_toolbox_navigation.js` completed with **27 passed, 0 failed** in 476.66ms. The Python selection included the application, typed client, facade, Runtime Owner, and two selected API tests; the full `tests/test_api_server.py` module was not run.
- These results close the per-Tool any-chat authorization migration. No production changes were required after validation.
- Bounded validation commands (do not run the full `tests/test_api_server.py` module):
```bash
.venv/bin/python -m pytest \\
  tests/test_toolbox_application.py \\
  tests/test_toolbox_runtime_owner_client.py \\
  tests/test_toolbox_runtime_owner_facade.py \\
  tests/test_toolbox_runtime_owner.py \\
  tests/test_runtime_owner.py \\
  tests/test_api_server.py::test_api_any_chat_authorization_delegates_to_injected_runtime_owner \\
  tests/test_api_server.py::test_plugin_tool_availability_api_persists_global_and_chat_state
node --test tests/test_toolbox_navigation.js

**User-run result:** Python **81 passed in 25.05s**; Node **27 passed, 0 failed** in 476.66ms.
```


- Do not run the full `tests/test_api_server.py` module:
```bash
.venv/bin/python -m pytest \\
  tests/test_plugin_configuration.py \\
  tests/test_toolbox_application_context.py \\
  tests/test_toolbox_application.py \\
  tests/test_toolbox_runtime_owner_client.py \\
  tests/test_toolbox_runtime_owner_facade.py \\
  tests/test_toolbox_runtime_owner.py \\
  tests/test_runtime_owner.py \\
  tests/test_api_server.py::test_tool_auto_start_api_updates_only_reserved_preference_through_owner \\
  tests/test_api_server.py::test_tool_auto_start_api_rejects_extra_fields \\
  tests/test_api_server.py::test_tool_auto_start_api_rejects_non_tool_component \\
  tests/test_api_server.py::test_api_tool_auto_start_preference_delegates_to_injected_runtime_owner
node --test tests/test_toolbox_navigation.js
```

### Per-Tool result-summarisation preference through the Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added the owner application operation `toolbox.tools.summary-preference.set`. It accepts exactly `plugin_id`, `component_id`, and `summary_enabled`; the latter must be an exact boolean or `null`. Extra fields and malformed values are rejected.
- The canonical `ToolboxApplicationContext` resolves the installed manifest, requires the target component to be a Tool, and writes the preference through its `ToolSummaryPreferenceStore`.
- The operation returns the manifest default, stored override, and effective value. Passing `null` deletes the override and restores the manifest default; this preserves the existing endpoint contract.
- Added typed Runtime Owner client/facade methods. The existing API POST route now delegates to the owner rather than resolving the manifest and mutating an API-local store directly. The in-process API test seam dispatches through the same application operation.
- The WebUI, endpoint path/payload, Tool-list read path, and runtime summarisation behavior are unchanged. This slice migrates only preference writes.
- Implementation commits:
  - `e93bc9daeca8c6d487310065e570f62b3e07ab1a` — canonical context mutation.
  - `b1992808b6e561b8a2f94ed3e959b588771ed7e2` — owner application dispatch.
  - `a0243c62868a0f4711229569249f68b758f72f4f` — typed owner client.
  - `5fb28bc6a93953696d7bcfdd34480ef28a7ab6b3` — owner facade.
  - `34e2a8b3d43e761e4f809f556f4c390740d6b8c5` — API adapter and route delegation.
  - `f72812b07e7432c42eefe0c5e2567e36d928f454`, `69a143582153a8ac333c1ca85ae00ec73012df1d`, `ca55d8f57e0176f8eca1075192bcbe779a7f8de5`, `a8b520ae58ba67cd9f45bd94626248226e719a50`, `5db68181dc67eb4ee4560652922620aa8690c3ba`, `ab77365013fe98d94c8055ba4572899eec613e5c` — context, application, client, facade, API, and WebUI source regression coverage.
- **User validation passed:** the bounded Python selection completed with **98 passed in 17.57s** on Python 3.14.4 / pytest 9.2.0. `node --test tests/test_toolbox_navigation.js` completed with **27 passed, 0 failed** in 641.92ms. The Python selection included the application context, owner application, typed client, facade, Runtime Owner, and the two selected API tests; the full `tests/test_api_server.py` module was not run.
- Bounded validation:
```bash
.venv/bin/python -m pytest \\
  tests/test_toolbox_application_context.py \\
  tests/test_toolbox_application.py \\
  tests/test_toolbox_runtime_owner_client.py \\
  tests/test_toolbox_runtime_owner_facade.py \\
  tests/test_toolbox_runtime_owner.py \\
  tests/test_runtime_owner.py \\
  tests/test_api_server.py::test_tool_summary_preference_api_resolves_manifest_default_and_user_override \\
  tests/test_api_server.py::test_api_tool_summary_preference_delegates_to_injected_runtime_owner

node --test tests/test_toolbox_navigation.js
```



### Sandbox-policy ownership through the Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Moved all four sandbox-policy store operations behind the authenticated Runtime Owner:
  - `toolbox.sandbox-policy.get`
  - `toolbox.sandbox-policy.global.set`
  - `toolbox.sandbox-policy.plugin.set`
  - `toolbox.sandbox-policy.plugin.clear`
- `ToolboxApplicationContext` now owns the operation methods and canonical `SandboxPolicyStore` access. Package-scoped set/clear operations require a registered package and validate its identifier before changing policy.
- Added a shared JSON-safe sparse policy parser/serializer in `sandbox_policy_store.py`. The API retains its existing HTTP parser and response shape; owner RPC receives only JSON-compatible values and reconstructs the policy dataclasses owner-side.
- Added typed Runtime Owner client and facade methods. The API GET/PUT/DELETE routes now use API adapters that delegate to the persistent owner; the in-process API test seam dispatches through the same owner application operations.
- Preserved the existing policy inheritance and resolution model, supported fields, filesystem baseline/capability metadata, atomic store writes, fail-closed store checks, endpoint paths and payloads, and HTTP error mapping. The API no longer reads or mutates `plugin_sandbox_policy_store` directly in the sandbox-policy routes.
- Implementation commits:
  - `4376aef5fbf8fdada810daf4555b22b0773cb11e` — shared JSON policy parser/serializer.
  - `16e1707344801ad53430af122027ad2a3e243245`, `edfe1c23c99bd91089da16ae68f8cc1ec71157e0` — canonical context operations and registered-package response preservation.
  - `f8aa494443d7fb0d7797e916bd913975d315c495` — allowlisted owner application operations.
  - `c826deb3e5230afc9d74a388032667ae16e9c7f4` — typed owner client.
  - `620be4cadc0116a5cdb039578513046df417a541` — owner facade.
  - `e385d606f40f3ff1b99aec52a20c5bba967ca5e2`, `8823faf4ae5ae999102be75d5553fb9bc3931ab1` — API adapters and route delegation.
  - `5b2e7eb1bf0f03190b9e74f4970b7733167d8819`, `86834c7ccedae0ae5acd4db35bd7b00dd8573db0`, `8af2a55a09fd757e6a957a55625ecc368bdf7a78`, `aef1cd3e6cc5b150ba1138bfb3e2654a5e845629`, `89984f703af025d67b307018282b04f8b93a961b`, `20918fbe6f23ac0c2e991939fe39bdcbfdf73825`, `03da7a7b7b24bd1f9e5464a5c91dfde89f17b110` — application, context, client, facade, API, and WebUI source regression coverage.
- **User validation passed:** the bounded Python selection completed with **124 passed in 29.19s** on Python 3.14.4 / pytest 9.2.0. `node --test tests/test_toolbox_navigation.js` completed with **27 passed, 0 failed** in 542.54ms. The Python selection included the sandbox policy behavior tests, owner context/application/client/facade/runtime tests, and three targeted API tests; the full `tests/test_api_server.py` module was not run.
- Bounded validation commands:
```bash
.venv/bin/python -m pytest \
  tests/test_plugin_sandbox_policy.py \
  tests/test_toolbox_application_context.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_api_server.py::test_plugin_sandbox_policy_api_persists_global_defaults_and_plugin_overrides \
  tests/test_api_server.py::test_plugin_sandbox_policy_api_rejects_unregistered_and_unsupported_settings \
  tests/test_api_server.py::test_api_sandbox_policy_adapters_delegate_to_injected_runtime_owner

node --test tests/test_toolbox_navigation.js
```

### Manifest-declared Tool configuration through the Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Migrated the existing package configuration GET/PUT operations behind authenticated Runtime Owner RPC:
  - `toolbox.plugin-config.get`
  - `toolbox.plugin-config.set`
- The canonical `ToolboxApplicationContext` now validates the registered package, resolves its installed manifest, validates each declared Tool component's `config_schema`, and performs the canonical `PluginConfigStore` read/write.
- The API GET/PUT routes are now HTTP adapters over the Runtime Owner. The API no longer reads or replaces `plugin_config_store` directly for these routes and no longer owns the Tool config-schema validation helper.
- Preserved the existing full-object replacement contract, response shape, package registration checks, JSON-object validation, config size/depth and filesystem safety errors, and schema validation behavior. Reserved host-managed fields remain in the submitted config object; this operation does not merge or rewrite them independently.
- Runtime graph config reads remain unchanged: the runtime continues to read the canonical config through the application context. The WebUI endpoint, payload shape, and rendering are unchanged.
- Implementation commits:
  - `f4d15e646a98f753f052c8ab497380baa02bd9de` — owner-context config validation and persistence.
  - `544cf55788aca5138bea891336ae3914380dd171`, `48d263c692fcbe251d47af35054c3a47a134e5e2` — allowlisted application dispatch and preservation of the adjacent global-settings read operation.
  - `214bcf03af3ceeefe413758311eafef7206bd412` — typed owner client.
  - `f9650ae6a94d5c2df75cfd6cb816bcbd3e869fb6` — owner facade.
  - `187b60d0d4b0e7ea4932461dfd128cb930ac0819`, `45f9b5d51e97ddfed5a8acbec0990d4272442ba9` — API adapters, route delegation, and removal of API-owned schema validation.
  - `4b0653bf86d2aa63f271d7ef85f585e4f36d64de`, `7974aa68248c8a0d750901adbe88b987d73224e9`, `77547c92c6d4a64ff067df1bfaf995991bb5c2c4`, `6545822729e5826f78721d2abe71af380a1f8850`, `433dbde4e8a2eb50a4dfbb6e50411d73118170ec`, `6d854c19d5e044e7e2d904ebe2fa03a9bfcda731`, `0a4e270d9c1279e4a6b47575bdaebe6f58ffb1b2`, `3979ec00346d934bccbe3dad6bcc1cc7abb5da9d`, `f450b6e5b905bfc9ee281488e76fc2cdc1615d5a` — context, application, client, facade, API, and WebUI source regression coverage.
- User-run validation passed on Python 3.14.4 / pytest 9.2.0:
  - Python focused selection: **110 passed in 28.13s**. This covered the application context, owner application, typed client, facade, Runtime Owner, and three targeted API tests; the full `tests/test_api_server.py` module was not run.
  - `node --test tests/test_toolbox_navigation.js`: **28 passed, 0 failed** in 356.88ms.
- The Python and Node validation suites are green. No production changes were needed after validation.

**User-run validation result:**
```text
Python 3.14.4 / pytest 9.2.0
110 passed in 28.13s

node --test tests/test_toolbox_navigation.js
28 passed, 0 failed in 356.88ms
```


**Bounded validation commands:**
```bash
.venv/bin/python -m pytest \\
  tests/test_toolbox_application_context.py \\
  tests/test_toolbox_application.py \\
  tests/test_toolbox_runtime_owner_client.py \\
  tests/test_toolbox_runtime_owner_facade.py \\
  tests/test_toolbox_runtime_owner.py \\
  tests/test_runtime_owner.py \\
  tests/test_api_server.py::test_plugin_api_reads_and_replaces_isolated_configuration \\
  tests/test_api_server.py::test_plugin_api_configuration_requires_registered_plugin_and_object \\
  tests/test_api_server.py::test_api_plugin_config_adapters_delegate_to_injected_runtime_owner

node --test tests/test_toolbox_navigation.js
```


### Global Integration instance CRUD and reads through the Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Migrated the global Integration instance collection and item operations behind authenticated Runtime Owner RPC:
  - `toolbox.integration-instances.list` — list all ready Integration instances or one declared component's inventory/readiness.
  - `toolbox.integration-instances.get` — read one exact instance.
  - `toolbox.integration-instances.create` — create an instance after manifest, catalog, cardinality, and config-schema checks.
  - `toolbox.integration-instances.update` — replace the complete config and enabled state after validating the existing record and cardinality.
  - `toolbox.integration-instances.remove` — remove the instance through the canonical store, preserving the usage-tracker barrier and atomic pruning of global selections, chat overrides, and config overlays.
- The canonical `ToolboxApplicationContext` owns manifest/catalog resolution, record projection, schema/cardinality validation, and all instance-store mutations. The API routes are HTTP adapters over typed client/facade methods; the in-process API test seam dispatches through the same owner application operations.
- Preserved endpoint paths, request/response shapes, non-secret config projection, adapter type, readiness response, default instance enabled state, complete-config replacement, cardinality behavior, active-use protection, and selection/overlay pruning.
- Removal validates that the package and Integration declaration remain registered but deliberately does not require the Integration component to be enabled or dependency-ready. This preserves the ability to remove a connection while its component is disabled or blocked; no disabled-connection Auto-start semantics are changed.
- Global selection management, chat-specific selection overrides, config overlays, Integration process lifecycle, and Service dependency leases remain outside this slice.
- Implementation commits:
  - `b75eb7194ada3bb940e9027c9a18c4cabf965c94`, `5023630c375fc490c317d063717ab639b1902ba1`, `8a6e63b7daa209045ebbfdee8fbc5777b9124362`, `c8b4c97cf8c7814cf66701010ff4c788c37ad020` — context-owned list/get/create/update/remove, disabled-safe removal, and missing-package error mapping.
  - `a5dc24ebe66e5dbd03ee4d2315c4a14d220cc346`, `559657d6d454b44ed02236bf08fefe5045de9d10` — allowlisted owner application operations.
  - `9e89864efd4825fcc8aa22ed340ccdb45054ad81`, `682faf55ed1958375dd678860071f34cf60dfb52` — typed owner client.
  - `611a401afa0a517709ca7c85c694136eca25c4ec`, `0329eb979d10b2d207cda87938e861eb8741a472` — owner facade.
  - `4f3c875c0d08a7f51bdc5b1ee5e99c8a29e56b21`, `e354d7081f3ae68ec8f51fc0a2ee25ba1eaeccdd`, `f0f441172bd0fabccdfcc3743efe568aa5f50527`, `204b4001fe31adc2700d0cca97c1e4aaadace1b8`, `aa3fe61cc2d301f5ac169eb32d936acaa348ac71` — API adapters and collection/item route delegation.
  - `9ec96867686ddee3b3dc0d1fc361293a66f2255f`, `29f5abb9d882feee7779fc9a75c5b9c5d0dd5817`, `bc68cb2c0cd24a78bae74fadee737f22c8b4732d`, `66cb3e1023ed015a00b8cd6e47c1da8586b831cc`, `365c864cf873f3d658be769f64675ba3ad6c4d05`, `846f4055dd75ed1cfa9e7d9668fb02e4fd69616d` — context, owner application, client, facade, API adapter, and WebUI source regression coverage.
- Follow-up fixes after the first user validation attempt:
  - The Python selection reported **116 passed, 1 failed**. The failure exposed that `IntegrationConfigStore.put_instance()` raises `IntegrationInUseError` directly during an active connection update. The context now translates that condition to the stable `IntegrationConfigError("integration_instance_in_use", ...)` contract, so both in-process and persistent-owner paths preserve the API's HTTP 409 mapping. Commit: `1922c5b2385efb0a16c0c396032c1174259a761c`.
  - The Node selection reported **27 passed, 2 failed**. Both failures were stale source assertions: one expected readiness assembly in the API instead of the canonical context; the other expected old API-owner call syntax for sandbox policy. Assertions now verify context-owned readiness and the Runtime Owner client delegation. Commit: `68a0c6c58e58698ab33fc4a4f1a1af6493f2319e`.
  - These are implementation/test corrections only; user validation remains pending.
- **Validation pending.** The user should run the bounded Python and Node selections below. Do not run the full `tests/test_api_server.py` module.
- Bounded validation commands:
```bash
.venv/bin/python -m pytest \\
  tests/test_toolbox_application_context.py::test_application_context_owns_global_integration_instance_crud \\
  tests/test_toolbox_application.py::test_application_dispatches_global_integration_instance_operations \\
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_integration_instance_operations_to_rpc \\
  tests/test_toolbox_runtime_owner_facade.py::test_facade_forwards_integration_instance_operations \\
  tests/test_toolbox_runtime_owner.py \\
  tests/test_runtime_owner.py \\
  tests/test_api_server.py::test_integration_instance_api_create_inspect_update_and_remove \\
  tests/test_api_server.py::test_integration_instance_api_enforces_manifest_cardinality_and_component_type \\
  tests/test_api_server.py::test_integration_instance_api_manages_connections_while_blocked_and_guards_active_mutation \\
  tests/test_api_server.py::test_integration_chat_config_overlay_api_reads_merges_and_resets_paths \\
  tests/test_api_server.py::test_integration_selection_api_supports_global_defaults_chat_overrides_and_reset \\
  tests/test_api_server.py::test_api_integration_instance_adapters_delegate_to_injected_runtime_owner

node --test tests/test_toolbox_navigation.js
```

- **User validation passed:** Python focused selection: **29 passed in 45.74s** on Python 3.14.4 / pytest 9.2.0. `node --test tests/test_toolbox_navigation.js`: **29 passed, 0 failed** in 644.63ms.
- The first validation attempt exposed an active-use error mapping gap on update and two stale JavaScript ownership assertions. The follow-up fixes are recorded above; the final bounded selections are green. No production changes were required after the corrected validation.

**Final user-run result:**
```text
Python 3.14.4 / pytest 9.2.0
29 passed in 45.74s

node --test tests/test_toolbox_navigation.js
29 passed, 0 failed in 644.63ms
```



### Global Integration defaults through the Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Migrated global Tool-to-Integration default listing, setting, and clearing behind authenticated Runtime Owner operations:
  - `toolbox.integration-selections.list`
  - `toolbox.integration-selections.set`
  - `toolbox.integration-selections.clear`
- The canonical `ToolboxApplicationContext` now builds the global selection inventory from the owner Integration component catalog and canonical `IntegrationConfigStore`; it owns global selection validation, persistence, resolution, and clear behavior.
- The API's global selection GET/POST/DELETE paths now delegate through typed Runtime Owner client/facade methods. Existing HTTP response shapes and error mapping are preserved.
- **Chat-specific Integration selection overrides remain outside this slice.** Requests carrying `conversation_id` continue through the existing API path and are not moved into the Runtime Owner. Chat config overlays and runtime selection resolution are unchanged.
- The API's in-process owner test seam passes its canonical catalog provider into the context, preserving test/runtime catalog injection without moving chat-specific behavior.
- Implementation commits:
  - `2194bfbfbd43f29891c83f96713aa8982b1e37da` — owner context global selection inventory/set/clear.
  - `80313ac722b2d29fbb03322f72d6dd1cef0fb812` — allowlisted owner application operations.
  - `f36f2fe070fb7f98013af534c3a0a0f2aa908c20` — typed Runtime Owner client.
  - `493e1a7418c808329394382dde4243ecc0bb9c21` — Runtime Owner facade.
  - `68c36022486dfc37bc6cc61376dbce6c1ff02edf`, `86e1edd4ef8cd8eeb3c41bc65a1239b2e702203b`, `abcbbcb0ae0d1658bbc51e833051bee9117aa49a` — API adapters, global route delegation, and catalog-provider test seam.
  - `0e4a361018b6ceda0776c1ac278c1685e323c5c6`, `e5aa7f3ebc609388c098604192f887c1ab8bfda9`, `33f9a532245190d0729c5c5fa22884491cf3c5d6`, `5f3d615048444277d0379a325dab51b4c83b4983`, `2e3d39078cd887aed8786520ada7e831e7eb8e07`, `9fcf8228968fa6ab3e3c524fba1bb36e3330a7f5` — dispatch, client, facade, API adapter, and WebUI source regression coverage.
  - `0af6ef9230c6e34f61103219576145f9d6dd9390` — canonical catalog-provider selection in context.
  - `1a9223d2a9bbbeede0ccce27dbefeeb704625c18` — list RPC now sends an explicit empty object payload, matching the strict client contract.
  - `66753bf817abbe5060505ad0c0d63242075cc2fe` — fail-closed catalog-unavailable handling for global writes.
- **Validation pending.** Do not run the full `tests/test_api_server.py` module.
- Bounded validation commands:
```bash
.venv/bin/python -m pytest \\
  tests/test_toolbox_application.py::test_application_dispatches_global_integration_selection_operations \\
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_global_integration_selection_operations_to_rpc \\
  tests/test_toolbox_runtime_owner_facade.py::test_facade_forwards_global_integration_selection_operations \\
  tests/test_toolbox_runtime_owner.py \\
  tests/test_runtime_owner.py \\
  tests/test_api_server.py::test_api_global_integration_selection_adapters_delegate_to_injected_runtime_owner \\
  tests/test_api_server.py::test_integration_selection_api_supports_global_defaults_chat_overrides_and_reset \\
  tests/test_api_server.py::test_integration_selection_api_remains_readable_when_dependency_is_blocked \\
  tests/test_api_server.py::test_integration_selection_api_rejects_disabled_or_undeclared_instances

node --test tests/test_toolbox_navigation.js
```

- **User validation passed:** Python focused selection: **26 passed in 23.64s** on Python 3.14.4 / pytest 9.2.0. `node --test tests/test_toolbox_navigation.js`: **30 passed, 0 failed** in 432.94ms.
- The first Python attempt reported **25 passed, 1 failed** because the typed-client test expected an explicit empty object while the list operation correctly sent a null/empty RPC payload. The test expectation was corrected; the production implementation was unchanged. The rerun passed. No production changes were required after validation.

**Final user-run result:**
```text
Python 3.14.4 / pytest 9.2.0
26 passed in 23.64s

node --test tests/test_toolbox_navigation.js
30 passed, 0 failed in 432.94ms
```


### API shutdown and startup rollback preserve the persistent Runtime Owner

<badge color="info">IMPLEMENTED · USER VALIDATION PENDING</badge>

- API shutdown and startup rollback no longer call local PluginRuntimeService, Integration connection/process, or Managed Service cleanup when the API is attached to an installation with a canonical installation_manager_state_store.path.
- The persistent Runtime Owner owns those processes and leases. Stopping the HTTP listener, or rolling back a failed listener/worker startup, must not terminate owner-managed processes or affect another API client.
- Retained the legacy in-process cleanup path only for the explicit _toolbox_lifecycle_owner test/embedded seam and pathless partial adapters.
- Startup rollback preserves its prior cleanup scope: it stops the local Plugin Runtime and Integration processes, and only stops Managed Services when Integration cleanup succeeds. It does not newly call integration_connections.stop_all().
- Added a focused API regression test proving that a persistent-owner API skips all local process cleanup calls.
- Implementation commits:
  - 7f305fb407e4af6ed21f6d884aafdc5049ee8a4c — guard API shutdown and startup rollback cleanup.
  - 4e78d350b0e3ef56194c55895af7098c344c1754 — preserve startup rollback cleanup scope.
  - 29d19d306c1e3eb5b3a375058a6dc63e8645db94, 2f732fc486200dc220aafcb4c578f94866502a02 — add and refine regression coverage.
- **User validation passed:** the bounded Python selection completed with **22 passed in 22.88s** on Python 3.14.4 / pytest 9.2.0. `node --test tests/test_toolbox_navigation.js` completed with **30 passed, 0 failed** in 589.85ms. The Python selection included the two targeted API lifecycle tests, Runtime Owner application tests, and low-level Runtime Owner tests; the full `tests/test_api_server.py` module was not run.
- No production changes were required after validation. This closes the API lifecycle cleanup ownership slice.

- Bounded validation commands:
```bash
.venv/bin/python -m pytest \
  tests/test_api_server.py::test_api_shutdown_cleanup_leaves_persistent_runtime_owner_untouched \
  tests/test_api_server.py::test_api_start_rolls_back_when_thread_start_fails \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py

node --test tests/test_toolbox_navigation.js
```

**Final user-run result:**
```text
Python 3.14.4 / pytest 9.2.0
22 passed in 22.88s

node --test tests/test_toolbox_navigation.js
30 passed, 0 failed in 589.85ms
```

### Component readiness catalogue through the Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added the allowlisted owner operation `toolbox.components.catalog`. The canonical application context builds and serializes the component readiness catalogue, including nested dependency state, blocker errors, cycle detection, and the existing depth limit.
- Added typed Runtime Owner client and facade methods. The API `GET /v1/plugins/components` route now delegates to the persistent owner and retains the existing `{"data": [...]}` response and 503 error contract.
- The API's explicit in-process lifecycle-owner test/embedding seam dispatches the same owner operation. It supplies the existing component-catalogue provider so lightweight tests and embedded adapters retain their replaceable catalogue behavior.
- This is a read-side ownership migration only. It does not change component resolution, enablement, dependency rules, Integration connection Auto-start behavior, or chat-scoped Integration selection.
- Implementation commits:
  - `e87c3b21805d3e2288af6c4ca076c13af8efc7e0`, `0c09b58b2368b4e55c3c6299cac493487be3a5f4` — context-owned catalogue projection and canonical provider support.
  - `3f2490935cd428e1715b5a49e2fb07e89ba9411f` — owner application operation.
  - `4bd770880f3b8e83490099ac216f8aac0a3d6fb3` — typed client.
  - `2e4bda7c7f3fa1258c2d4b6c6be14ace4b560beb` — owner facade.
  - `937c91e1ea7055fb1a4274ecc23d78f47eb54ca2`, `b80387d4f54f09ceb2be9aa6beb9e07f45f48a78` — API adapter, route delegation, and in-process seam.
  - `6aca6f2339bf20b86513d506b7c503e681d133e8`, `061210147ae400eec48c65f29a0ca3eb191a6fe3`, `ecf5422021682e2c2631552b5ff5dc2fb711da4d`, `e628be24c02714c77de84bc77e6846e8a4d9beea`, `29077c70de17cfb18253cf542b7db5058f444f5c`, `0d13c06c533d7e922fad62b64d5de3b027ad98f1` — application, client, facade, API, WebUI source, and context projection regression coverage.
- Do not run the full `tests/test_api_server.py` module.
- Bounded validation commands:
```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application_context.py::test_application_context_serializes_component_readiness_catalogue \
  tests/test_toolbox_application.py::test_application_dispatches_component_catalog_read \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_component_catalog_read_to_rpc \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_rejects_invalid_component_catalog_result \
  tests/test_toolbox_runtime_owner_facade.py::test_facade_forwards_component_catalog_read \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py \
  tests/test_api_server.py::test_plugin_component_readiness_api_exposes_blocker_chain \
  tests/test_api_server.py::test_api_component_catalog_adapter_delegates_to_injected_runtime_owner

node --test tests/test_toolbox_navigation.js
```


- **User validation passed:** focused Python selection: **26 passed in 15.40s** (Python 3.14.4, pytest 9.2.0). `node --test tests/test_toolbox_navigation.js`: **31 passed, 0 failed** in 754.77ms.
- No production changes were required after validation. The catalogue ownership slice is closed.

### Plugin-suite regression triage after Tool configuration and Integration ownership migrations

<badge color="info">IMPLEMENTED · BROAD PLUGIN VALIDATION PENDING</badge>

The broad plugin suite exposed stale test seams after Tool invocation moved behind the Runtime Owner. The fixes preserve the production owner boundary:

- `_invoke_owner_tool_action` now retains the established in-process invocation adapter only when the API has no Installation Manager state path. That pathless case has no canonical installation identity and cannot attach to a persistent owner; normal installations continue to use authenticated Runtime Owner IPC.
- The real-runtime chat integration fixture explicitly uses its local Toolbox application runtime for inventory requests, rather than accidentally attaching to an unrelated persistent installation owner.
- Model Tool dispatch unit tests now stub the owner-dispatch boundary and assert request-owned Tool identity, call order, and approval short-circuiting.
- Manifest Tool config schema tests now call `ToolboxApplicationContext.set_plugin_config`, the canonical validation/persistence path, rather than the removed API-owned `_validate_plugin_component_config` helper.

Implementation commits:
- Pathless embedded invocation compatibility: `15ee86e1e1c1e1f302f44a4d8f2ebd02d5103340`
- Model Tool dispatch test seam: `790c02e0a2e4a7c458bf687c5db5de31f266f349`, `45368ef3b12b526924eba51efb4f971568ea2116`
- Config schema test ownership: `57b7d5abeb5d2149a3e5c8d07b1b806892d92dbe`
- Chat fixture lifecycle-owner selection: `bf774b63f1065e51cfbd3a8c42de396c7202b9ae`

Validation is pending. Re-run the focused chat integration, model dispatch, Integration dispatch, API, and full plugin suites before marking this regression-triage slice complete. No user test results are inferred from the implementation commits.


Follow-up after the first broad re-run: the original fixture correction did not resolve the failures because the test API's temporary Installation Manager state store still has a filesystem path. The dispatch adapter now gives the explicit `_toolbox_lifecycle_owner` seam precedence over that path, so explicitly embedded/test-owned application runtimes stay in-process while ordinary API instances continue through persistent owner IPC. The same run exposed that `GET /v1/plugins/tools` was falling through to the generic `/v1/plugins/{plugin_id}` handler; the Tool inventory GET route has now been restored, including conversation-scoped availability and manifest/default/override result-summary fields. The route and dispatch correction is committed as `83db8d61d6a685a31304b0a651b005d3ab4fd1fb`.

User validation completed after the follow-up fixes: `.venv/bin/python -m pytest tests/test_plugin_*.py -q --tb=short` passed **1,225 tests in 60.15s** on Python 3.14.4 / pytest 9.2.0. This covers the previously failing chat Tool integration paths, Tool inventory route, and the broader plugin suite. Status: **COMPLETE · USER-VALIDATED**.


### CLI standalone package recovery regression coverage

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- The local `toolbox manage install` handler calls `_recover_manage_package_state()` before `install_package()`, so interrupted Installation Manager transactions and committed-removal cleanup are reconciled in the CLI process without relying on API/WebUI startup.
- `PackageManagementService.install_package()` also performs recovery under the canonical Installation Manager operation lock and checks unresolved cleanup for the target package before creating a new install transaction. This preserves serialization and the target-package cleanup guard.
- Updated the local-install CLI test double to implement `recover()` and assert that recovery occurs before `install_package()`. Production behavior was unchanged.
- Commit: `86a4862169e43d21435dcc489c5b9b90aabae263` — test coverage for recovery-before-install.
- User validation: `.venv/bin/python -m pytest tests/test_package_management_service.py tests/test_cli_toolbox_package.py tests/test_cli_toolbox_inventory.py -q` → **45 passed in 3.80s** (Python 3.14.4, pytest 9.2.0).

This confirms the focused local package recovery/install coverage. It does not mark standalone update/uninstall complete; those remain gated on runtime-owner lifecycle coordination.


### CLI Integration connection CRUD through the persistent Runtime Owner

<badge color="success">COMPLETE · USER-VALIDATED</badge>

- Added Runtime Owner attachment for standalone CLI Integration administration. The CLI derives the canonical `installation_manager.json` state path from the shared `PackageManagementService` state store and connects through `ToolboxRuntimeOwnerFacade`; it does not call the WebUI API or mutate a CLI-local IntegrationConfigStore.
- Migrated `integrations list` and `integrations show` to the owner's authoritative Integration inventory. Filtered inventory retains the owner's readiness projection. Detailed output continues to show only non-secret configuration and explicitly states that credential values/bindings are not displayed.
- Added:
  - `integrations add PLUGIN/COMPONENT --instance INSTANCE [--config-file FILE] [--disabled]`
  - `integrations update PLUGIN/COMPONENT/INSTANCE [--config-file FILE] [--enable | --disable]`
  - `integrations enable PLUGIN/COMPONENT/INSTANCE`
  - `integrations disable PLUGIN/COMPONENT/INSTANCE`
  - `integrations remove PLUGIN/COMPONENT/INSTANCE`
- Configuration files must contain a JSON object. Update without `--config-file` preserves the current configuration; enable/disable also preserve the current configuration. Manifest schema validation, single/multiple cardinality, active-use lease protection, and selection cleanup remain in the canonical owner context/store. The CLI does not duplicate those rules.
- This slice does not change Integration Auto-start semantics, runtime process lifecycle, global Tool → Integration defaults, chat-specific overrides, or credential management.
- Implementation commits:
  - `b020b0290dd7e04ad73759b2cf74552a8aaa5038` — owner-backed CLI Integration list/show and named connection CRUD/enablement commands.
  - `a35e8127ae8e4ddd080ab4250af68f60b97514ab` — CLI Integration command regression tests.
- Do not run the full `tests/test_api_server.py` module.
- Bounded validation (Python only; no WebUI files changed):
```bash
.venv/bin/python -m pytest \
  tests/test_cli_toolbox_inventory.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py
```
- User validation: **123 passed in 10.03s** (Python 3.14.4, pytest 9.2.0). No JavaScript validation was required or run.


### CLI global Tool-to-Integration defaults

<badge color="info">IMPLEMENTED · USER VALIDATION PENDING</badge>

- Added standalone CLI commands:
  - `toolbox integrations defaults list` — reads the Runtime Owner's declared Tool dependency/default projection, including Tool and Integration readiness plus selection status/source/error.
  - `toolbox integrations defaults set TOOL_PLUGIN/TOOL_COMPONENT INTEGRATION_PLUGIN/INTEGRATION_COMPONENT INSTANCE`
  - `toolbox integrations defaults clear TOOL_PLUGIN/TOOL_COMPONENT INTEGRATION_PLUGIN/INTEGRATION_COMPONENT`
- All reads and mutations use the persistent Runtime Owner's existing global Integration selection operations. The CLI does not open or mutate IntegrationConfigStore, does not call the WebUI API, and does not duplicate manifest dependency, enabled-instance, or selection validation. Invalid CLI reference syntax is rejected before connecting to the owner; semantic validation remains owner-side and fails closed if the catalog is unavailable.
- Clearing an explicit default leaves normal fallback/selection resolution behavior to the canonical IntegrationConfigStore.
- No WebUI files changed. No JavaScript validation is needed for this slice.
- Implementation commits:
  - `c90ecdf491aef9f358ec74359201a95a3ac7e171` — CLI defaults list/set/clear commands.
  - `7e51e38e4c13623a2e543e6f1e8b7ee0ecd542a9` — CLI command regression tests.
- Bounded validation:
```bash
.venv/bin/python -m pytest \
  tests/test_cli_toolbox_inventory.py \
  tests/test_toolbox_runtime_owner_client.py \
  tests/test_toolbox_runtime_owner_facade.py \
  tests/test_toolbox_application.py \
  tests/test_toolbox_runtime_owner.py \
  tests/test_runtime_owner.py
```

- **User validation passed:** the bounded Python selection completed with **130 passed in 11.42s** on Python 3.14.4 / pytest 9.2.0. This includes CLI Integration inventory/defaults, typed owner client/facade, owner application, and Runtime Owner tests. No JavaScript validation was required because no WebUI files changed.
- The initial 130-test attempt had one failure because the empty-inventory CLI test unnecessarily launched a detached Runtime Owner. The test was corrected to inject an empty owner result; production code was unchanged. Commit `ad79a9fcc8e75dbe4eea2ebe050e7f98c01e80c4` contains that test-only correction.




### Installed package inventory through the Runtime Owner

<badge color="info">IMPLEMENTED · USER VALIDATION PENDING</badge>

- Added canonical package inventory projections to `ToolboxApplicationContext`: registered package identity/version/install timestamp, validated status/manifest/error fields, and orphan directory name/status. Filesystem paths are not exposed over IPC.
- Added allowlisted owner operations `toolbox.plugins.list` and `toolbox.plugins.get`, with strict empty-payload and plugin-ID validation.
- Added typed Runtime Owner client and facade methods. The API `GET /v1/plugins` and `GET /v1/plugins/{plugin_id}` adapters now use those methods instead of discovering packages from the API instance's local registry/root.
- Preserved the existing HTTP response shape, including the separate `orphans` collection and 404 for an unknown package. The API's explicit in-process lifecycle test seam dispatches through the same Toolbox application operations.
- This is a read-side ownership migration only. It does not change package install/update/uninstall transactions, discovery validation, package runtime lifecycle, or the Tool inventory route (`GET /v1/plugins/tools`), which remains a separate follow-up.
- Implementation commits:
  - `4a5dcb5`, `6efd822` — context inventory projection and allowlisted application operations.
  - `9a580df`, `6758c7c` — typed owner client and facade.
  - `55605f8`, `e5dfc84` — API inventory delegation and bounded detail identifier.
  - `c9f564e`, `0e88193`, `3fab7d5`, `52d035b`, `99baf1c` — application, client, facade and API regression coverage.
- Bounded validation:
```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py::test_application_dispatches_installed_plugin_inventory_reads \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_installed_plugin_inventory_reads_to_rpc \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_rejects_invalid_installed_plugin_inventory \
  tests/test_toolbox_runtime_owner_facade.py::test_facade_forwards_installed_plugin_inventory_reads \
  tests/test_api_server.py::test_plugin_inventory_api_delegates_to_injected_runtime_owner \
  tests/test_api_server.py::test_plugin_api_installs_registers_lists_and_looks_up_package \
  -q --tb=short
```
- No WebUI files changed; no JavaScript validation is needed.



### Tool inventory through the Runtime Owner

<badge color="success">IMPLEMENTED · USER VALIDATED</badge>

- Moved installed Tool declaration projection into `ToolboxApplicationContext.tool_inventory_snapshot(conversation_id)`. The projection combines installed manifests with canonical availability/readiness state and Tool result-summary defaults/overrides.
- Added the allowlisted `toolbox.tools.list` application operation. Its optional conversation scope is validated but remains ephemeral, preserving the existing CLI/API distinction: the owner operation does not require the scope ID to be a persisted conversation.
- Added typed Runtime Owner client and facade reads. `GET /v1/plugins/tools` now delegates to the Runtime Owner and retains the existing query validation, response shape, and error mapping.
- Removed the shadowed API-local Tool inventory implementation. API in-process test fixtures now configure the Toolbox context seam rather than patching API-owned discovery.
- Existing Tool availability, any-chat authorization, and summary-preference mutation endpoints are unchanged; their owner operations were already migrated in earlier slices.
- Implementation commits:
  - `979e79c`, `1684546` — canonical context projection and application operation.
  - `1e6ce8c`, `ffa5f6a`, `0937e40` — typed client, facade, and API route delegation.
  - `122a86f`, `0fffc36`, `dd1a505`, `46bb86c`, `d60f206`, `bbf1c47` — application/client/facade/API coverage, compatibility fixture migration, and removal of the legacy API projection.
- Bounded validation:
```bash
.venv/bin/python -m pytest \
  tests/test_toolbox_application.py::test_application_dispatches_tool_inventory_reads \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_tool_inventory_reads_to_rpc \
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_rejects_invalid_tool_inventory \
  tests/test_toolbox_runtime_owner_facade.py::test_facade_forwards_tool_inventory_reads \
  tests/test_api_server.py::test_plugin_tool_inventory_api_delegates_to_injected_runtime_owner \
  tests/test_api_server.py::test_plugin_tool_availability_api_persists_global_and_chat_state \
  tests/test_api_server.py::test_tool_list_exposes_manifest_default_effective_value_and_override \
  -q --tb=short
```
- User validation on Python 3.14.4 / pytest 9.2.0: the bounded seven-test application/client/facade/API selection passed **7/7 in 70.04s**. This includes global/chat-scoped availability and manifest-default/effective Tool-summary projection. No WebUI files changed; no JavaScript validation is needed.


### Chat-scoped Tool availability through the Runtime Owner

<badge color="success">IMPLEMENTED · USER VALIDATED</badge>

- Added the allowlisted owner operation `toolbox.tools.availability.chat.set`. Its payload contains only the Tool identity, persisted conversation identity, and nullable `active` override. `null` clears the chat override and restores global availability behavior.
- Conversation existence is now checked inside `ToolboxApplicationContext` using the owner's canonical conversation database provider. The owner then delegates installed-manifest validation, installation identity, global-disable protection, persistence, and effective-state projection to its canonical `ToolAvailabilityService`.
- Added typed Runtime Owner client/facade methods and an API adapter. The existing `POST /v1/plugins/tools/availability` payload and response remain unchanged. The API no longer reads its conversation database or mutates its local Tool availability service for chat-scoped updates.
- Missing conversations retain HTTP 404 with `conversation_not_found`; globally disabled Tools retain the existing conflict behavior. Clearing an override with `active: null` is preserved.
- Implementation commits:
  - `40216af`, `9be6d7b` — canonical context validation and application operation.
  - `61f1876`, `0fc1d87`, `7b36fcd` — typed client, facade and API delegation.
  - `089196c`, `5565abc`, `150559b`, `e4e69c8`, `260653d`, `a9b4aa1`, `5ed1b8b`, `24c1182` — application/context/client/facade/API regression coverage and fixture corrections.
- Bounded validation:
```bash
.venv/bin/python -m pytest \\
  tests/test_toolbox_application.py::test_application_sets_chat_tool_availability_through_context \\
  tests/test_toolbox_application_context.py::test_application_context_validates_conversation_before_setting_tool_chat_availability \\
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_maps_chat_tool_availability_to_allowlisted_rpc \\
  tests/test_toolbox_runtime_owner_client.py::test_typed_owner_client_rejects_non_object_chat_tool_availability_result \\
  tests/test_toolbox_runtime_owner_facade.py::test_facade_forwards_chat_tool_availability \\
  tests/test_api_server.py::test_api_chat_tool_availability_delegates_to_injected_runtime_owner \\
  tests/test_api_server.py::test_plugin_tool_availability_api_persists_global_and_chat_state \\
  tests/test_api_server.py::test_plugin_tool_availability_api_rejects_chat_enable_when_global_disabled \\
  -q --tb=short
```
- No WebUI files changed; no JavaScript validation is needed.

- User validation on Python 3.14.4 / pytest 9.2.0: the bounded eight-test application/context/client/facade/API selection passed **8/8 in 23.02s**. No WebUI files changed; no JavaScript validation is needed.


### Remaining API-side Toolbox references audit

- Follow-up finding: API startup still contained a second implementation of package-journal recovery and committed-removal cleanup, duplicating `PackageManagementService`. Replaced it with a thin `_recover_installation_manager_state()` adapter that constructs the shared service and calls its locked `recover()` method. Removed the API-owned recovery/bootstrap implementation and its duplicate credential/configuration cleanup logic. Tool-inventory preparation now uses the same shared recovery path.
- Implementation commits: `d6bed32` (shared recovery adapter and removal of API duplicate), `a551a6d` (startup and recovery regression tests), `6d0d0cf` (Tool inventory preparation follows shared recovery).
- Focused validation pending:
```bash
.venv/bin/python -m pytest \\
  tests/test_api_server.py::test_api_startup_uses_shared_package_recovery_before_tool_auto_start \\
  tests/test_api_server.py::test_api_startup_recovers_committed_plugin_removal \\
  tests/test_api_server.py::test_api_startup_defers_credential_cleanup_when_secret_service_is_unavailable \\
  tests/test_api_server.py::test_api_start_waits_for_an_in_progress_stop_then_restarts \\
  -q --tb=short
```

<badge color="success">AUDITED · OWNER PATHS VERIFIED</badge>

- Tool component configuration reads now call `get_plugin_config()`, which delegates to the Runtime Owner in the normal persistent-owner path. The API-local `PluginConfigStore` remains only in the explicitly injected in-process application compatibility path.
- Tool-result summary preference resolution now consumes the canonical `list_plugin_tools()` projection. It no longer independently resolves a manifest or reads the API-local summary-preference store. If inventory resolution fails, summary generation fails closed (disabled) and logs the reason.
- User validation:
  - `test_tool_component_settings_read_package_config_from_runtime_owner`: **1 passed in 9.68s**.
  - Native Worker summary preference, missing-manifest-default, and inventory delegation selection: **3 passed in 29.48s**.
- The remaining direct references to `plugin_action_authorization`, `plugin_tool_availability`, and `plugin_runtime_service` are in the API's explicitly in-process compatibility/fallback path or the deliberate functional-test execution mode. The normal persistent Runtime Owner approval path delegates to `resolve_tool_approval()`; normal Tool invocation delegates to `invoke_tool_action()`. The API retains only Worker continuation delivery and HTTP response adaptation.
- No WebUI files changed; no JavaScript validation is needed.
