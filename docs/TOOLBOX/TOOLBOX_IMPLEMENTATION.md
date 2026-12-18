# Toolbox Implementation

**Status:** Structure created. Current implementation details and test evidence will be migrated from the temporary P6 design and slice records section by section.

This document is the implementation record for the Toolbox subsystem. It describes what exists in the repository, where it lives, its API and persistence contracts, and the evidence and limitations of the implemented behavior.

## 1. Implementation map

The implementation is distributed across the plugin subsystem, API/application coordination, inference protocol adapters, model Worker/Scheduler, WebUI, and focused tests. These are separate ownership boundaries; the presence of a module in this map does not mean every planned capability is complete.

### Plugin and Toolbox domain

The application-owned plugin subsystem lives in `vramd/plugins/`:

| Area | Principal modules |
|---|---|
| Manifest and package validation | `manifest.py`, `validation.py`, `package.py`, `config_schema.py` |
| Discovery and registry | `discovery.py`, `registry.py` |
| Install/update/uninstall transactions | `installation.py`, `transaction.py`, `updates.py`, `uninstallation.py` |
| Components and Integrations | `components.py`, `integrations.py`, `integration_config.py` |
| Plugin configuration and Tool availability | `configuration.py`, `tool_availability.py` |
| Credentials and private delivery | `credentials.py`, `credential_channel.py`, `credential_linux.py`, `credential_windows.py`, `unix_credential_channel.py` |
| Runtime host and RPC | `runtime.py`, `runtime_service.py`, `host.py`, `rpc.py`, `process_connection.py` |
| Sandbox and Linux enforcement | `sandbox_policy.py`, `bubblewrap.py`, `landlock.py`, `seccomp.py`, `cgroup_v2.py`, `linux_launcher.py`, `linux_sandbox.py`, `linux_sandbox_launcher.py`, `sandbox_bootstrap.py` |
| Model-facing catalogue and authorization | `model_tool_catalog.py`, `action_authorization.py`, `chat_continuations.py` |

### Application, inference, and Worker integration

- **API and application boundary:** `vramd/api/server.py` wires plugin discovery, package lifecycle, runtime services, Tool availability, authorization, conversation activity, and the HTTP endpoints. It is the integration point, not a replacement for the domain contracts in `vramd/plugins/`.
- **Application lifecycle and scheduling:** `vramd/core/manager.py` owns application component lifecycle; `vramd/core/scheduler.py` owns queue dispatch and automatic Sleep decisions.
- **Inference protocol:** `vramd/inference/tool_adapters.py` defines the structured Tool-call adapter contract; backend-specific inference remains under `vramd/inference/`.
- **Worker ownership and handoff:** `vramd/worker/` contains Worker IPC, process/pool management, and live turn registry. In particular, `turn_registry.py` correlates approval/event identities with an already-running Worker turn. The Worker owns the logical inference turn; Toolbox execution remains separate.
- **Conversation orchestration:** `vramd/plugins/chat_continuations.py` and the API/Worker boundary coordinate the application-side Tool-result continuation and approval relay. The API transports events and decisions; it does not replace Worker ownership of the native logical turn.

### WebUI

The current WebUI is implemented primarily in:

- `vramd/web/app.js`: Toolbox Manage and Settings rendering, chat Tool selector/configuration, approval and activity presentation, and API interaction.
- `vramd/web/style.css`: shared application styling and Toolbox/chat presentation.
- `vramd/web/index.html`: application page structure and navigation entry points.
- `vramd/web/chat-context.js`, `streaming.js`, and related focused frontend modules: chat context and streaming behavior used by the shared chat experience.

Toolbox UI behavior is not a separate execution engine. It calls the application API and displays the resulting package, settings, availability, approval, and activity state.

### Automated test coverage

The focused test surface is distributed across:

- Package/manifest/registry lifecycle: `tests/test_plugin_manifest.py`, `test_plugin_package.py`, `test_plugin_discovery.py`, `test_plugin_registry.py`, `test_plugin_installation.py`, `test_plugin_transaction.py`, `test_plugin_updates.py`, and `test_plugin_uninstallation.py`.
- Components, configuration, Integrations, and credentials: `test_plugin_components.py`, `test_plugin_config_schema.py`, `test_plugin_configuration.py`, `test_plugin_integrations.py`, `test_plugin_integration_config.py`, `test_plugin_credentials.py`, and credential-channel tests.
- Runtime and sandbox: `test_plugin_runtime.py`, `test_plugin_runtime_service.py`, `test_plugin_host.py`, `test_plugin_rpc.py`, process-connection tests, and Linux sandbox/Landlock/seccomp/cgroup/credential-channel tests.
- Tool catalogue, authorization, events, and chat orchestration: `test_plugin_model_tool_catalog.py`, `test_plugin_action_authorization.py`, `test_plugin_approval_resolution.py`, `test_plugin_invocation_events.py`, chat continuation/delivery/loop tests, and `tests/test_api_server.py`.
- Worker, Scheduler, and protocol integration: Worker IPC/turn/pool tests, Scheduler tests, and `tests/test_tool_protocol_adapters.py`.
- WebUI contract: `tests/test_toolbox_navigation.js` and the focused WebUI chat interaction tests.

The deterministic mock runtime/model integration is test-only under `tests/fixtures/mock_test_tool/`. It is not a user-facing Toolbox page or a production direct-invocation path.

The following sections describe the current implementation contracts and acceptance evidence in more detail. Open scope and unverified platform behavior are explicitly identified rather than inferred from the presence of these modules.

## 2. Package discovery and lifecycle

### Implemented modules

Package lifecycle is implemented in the following modules:

- `vramd/plugins/manifest.py` and `validation.py`: strict manifest loading and manifest v1 validation.
- `package.py`: read-only `.bvrplugin` ZIP inspection and validated package inventory.
- `discovery.py`: registry-backed installed-package discovery, manifest revalidation, and orphan reporting.
- `registry.py`: persistent installed-package registry.
- `installation.py`: managed-root preparation, private staging, safe package materialization, and filesystem commit.
- `transaction.py`: installation plus registry registration as one application-level transaction with identity-checked rollback.
- `updates.py`: validated package replacement, version checks, quarantine/restore behavior, and registry update.
- `uninstallation.py`: package removal, registry update, optional configuration/credential cleanup, and recovery reporting.

### Package inspection and manifest validation

A package is a `.bvrplugin` ZIP containing a root `manifest.json` and declared payload files. Inspection is read-only: it does not extract files into the managed plugin directory or execute plugin code. Manifest parsing rejects duplicate JSON keys, non-standard constants, unknown/invalid fields, and excessive nesting. Package identity and version are derived from the validated manifest, never from the source filename.

The inspector validates the archive inventory, normalized relative paths, regular-file types, CRC values, and bounded sizes before installation. Current limits include:

- 256 ZIP entries.
- 64 MiB maximum compressed archive size.
- 16 MiB maximum individual file and 64 MiB maximum total uncompressed content.
- 256 KiB maximum manifest and maximum JSON nesting depth 32.
- 100:1 maximum compression ratio.
- 1024-character maximum path and 255-character maximum path segment.

Only supported ZIP storage/deflate compression methods are accepted. Unsafe paths, links/special entries, duplicate normalized paths, malformed archives, and CRC/size mismatches fail validation. The inspector returns a normalized inventory used by the installer; it does not trust archive paths as destination paths.

### Managed installation and registry

The managed plugin root defaults to:

- Linux: `$XDG_DATA_HOME/bettervramd/plugins`, falling back to `~/.local/share/bettervramd/plugins`.
- Windows: `%LOCALAPPDATA%/betterVRAMd/plugins`.

The registry is separate from plugin payloads:

- Linux: `$XDG_CONFIG_HOME/bettervramd/installed_plugins.json`, falling back to `~/.config/bettervramd/installed_plugins.json`.
- Windows: `%APPDATA%/betterVRAMd/installed_plugins.json`.

Registry schema v1 records plugin ID, installed version, validated relative installation directory, and UTC installation timestamp. The manifest is authoritative for display metadata and component declarations; the registry is authoritative for whether an installation is registered and managed.

Installation materializes the validated inventory into a private staging directory under the managed root. Destination containment and parent paths are checked independently, files are created exclusively, unsafe links/reparse points are rejected, and a per-root lock serializes cooperating package operations. The completed package is committed by same-volume directory rename. The transaction then registers the installation. Success is reported only after both filesystem commit and registry persistence succeed. If registration fails, rollback removes only the exact directory created by that transaction.

The HTTP upload route has a separate 16 MiB package-body limit. This transport limit is stricter than the package inspector's 64 MiB compressed archive ceiling; the inspector limits still apply to every accepted upload.

### Discovery and broken/orphaned states

`GET /v1/plugins` returns registered package records with validated manifest data and discovery status, plus a separate orphan list. `GET /v1/plugins/{plugin_id}` returns one registered package record.

Discovery revalidates the installed manifest and compares its identity with the registry. A registered package with a missing or invalid installation is reported as broken. A plugin directory without a registry entry is reported as an orphan and is not automatically adopted, executed, or deleted. Discovery is observational; it does not silently repair or clean up package state.

### API lifecycle surface

The current package routes in `vramd/api/server.py` are:

| Operation | Route | Behavior |
|---|---|---|
| List installed packages | `GET /v1/plugins` | Returns registered packages and orphan summaries. |
| Inspect one package | `GET /v1/plugins/{plugin_id}` | Returns the registered package's manifest and discovery status. |
| Install package | `POST /v1/plugins/install` | Accepts a Base64-encoded local package upload and calls `install_and_register()`. |
| Start package runtime | `POST /v1/plugins/{plugin_id}/start` | Starts the application-supervised package runtime. |
| Stop package runtime | `POST /v1/plugins/{plugin_id}/stop` | Stops the package runtime. |
| Update package | `PUT /v1/plugins/{plugin_id}/package` | Validates and transactionally replaces the package. |
| Uninstall package | `DELETE /v1/plugins/{plugin_id}` | Removes the package; `data_policy` is `retain` by default or `delete`. |

The API install/update upload accepts a Base64 body up to the transport cap, decodes it, writes a temporary package file, and delegates to the same package inspection and transaction functions. Temporary uploads are removed after the operation where possible. API handlers translate known validation/lifecycle failures into bounded status/error responses; unexpected filesystem/registry failures are logged and surfaced as safe operation failures.

### Update behavior

Update is package-level and requires the replacement manifest to identify the same plugin. The replacement version must satisfy the update version policy. The operation validates and stages the replacement before committing it, uses a same-root lock/quarantine strategy, and preserves the prior valid installation on pre-commit failure. Existing plugin configuration and credentials are preserved.

The API wraps update in `PluginRuntimeService.mutation_guard(plugin_id, stop_if_active=True)`. This serializes package mutation with runtime start/stop and requests an orderly stop before replacement. If the process cannot be confirmed stopped/reaped, the update is rejected and package files remain untouched. Update remains available from the UI while the package is running or stopped; the backend performs the guarded stop.

### Uninstall and data retention

Uninstall is package-level and serialized with runtime/package mutation. The API accepts `data_policy="retain"` by default or `"delete"`. Retain removes the installed package while preserving its associated configuration and credentials. Delete removes those data stores as part of the application-owned cleanup path.

The uninstall implementation quarantines the package tree before committing registry removal. If registry persistence fails, it attempts identity-checked restoration. After registry removal commits, cleanup failures are reported as `removed_cleanup_pending` rather than pretending the package is still registered. Unregistered/orphan directories are not silently removed by normal discovery.

### Deferred package capabilities

Online catalogues/download distribution, publisher identity, package signing/provenance, payload-hash manifests, package-defined runtime entrypoints beyond the current supported contract, and automatic orphan/staging recovery remain deferred. The current implementation is a validated local-package lifecycle, not a trusted online marketplace.

## 3. Manage implementation

### Frontend implementation

The Manage page is rendered in `vramd/web/app.js` by the Toolbox Manage renderer and its package-operation handlers. The page uses one package card per registered plugin:

- Manifest package name and description.
- Plugin ID and installed version.
- Runtime status from the runtime service.
- Package-level Start/Stop, Update, and Uninstall controls.
- A collapsed native `<details>` disclosure labelled **Advanced**, containing the manifest-declared component list.

The Advanced list shows each component's name and description. Tool components receive an independent Auto-start switch; Integration components do not. The page does not create separate top-level component cards or component-level runtime Start/Stop controls.

Broken registered packages can display their discovery error. Orphan directories are reported separately with a warning that they are not adopted or executed automatically. Runtime failure/cleanup details are surfaced on the relevant package row.

### Data loading and runtime status

`refreshToolboxManage()` loads the installed package inventory from `GET /v1/plugins` and package runtime snapshot from `GET /v1/plugins/runtime`. It then reads each package's host-managed configuration to obtain the reserved `bettervramd_auto_start_tools` preference map before rendering the list.

The runtime state shown on the package row comes from the runtime snapshot, not from Tool availability or Auto-start preferences. The Start/Stop button is disabled when the runtime service is unavailable, the package is not in the valid installed state, cleanup is pending, or the runtime is already transitioning. The Update action is disabled during a transition or pending cleanup, but remains available while the package is running or stopped. The backend mutation guard performs the orderly stop before package replacement. Uninstall is disabled unless the runtime is stopped and cleanup is not pending.

### Package actions

- **Start / Stop:** `setToolboxPluginRuntime()` calls `POST /v1/plugins/{plugin_id}/start` or `POST /v1/plugins/{plugin_id}/stop`, then refreshes the Manage inventory/runtime state.
- **Update:** the file picker accepts a local `.bvrplugin`; the selected file is read as Base64 and sent through `PUT /v1/plugins/{plugin_id}/package`. The backend performs the runtime mutation guard and package update transaction. The UI refreshes after success and reports failure without optimistically changing the package version.
- **Uninstall:** the custom confirmation dialog offers **Keep data**, **Delete data**, and **Cancel**. The chosen policy is sent as `data_policy: "retain"` or `"delete"` to `DELETE /v1/plugins/{plugin_id}`. On success, Manage and the chat Tool selector are refreshed.
- **Install:** the Add/Install form accepts a local `.bvrplugin`, reads it as Base64, and sends `POST /v1/plugins/install`. On success, Manage and the chat Tool selector are refreshed.

The handlers show operation success/error notices and refresh the package inventory after runtime and package lifecycle actions. They do not execute plugin code directly.

### Auto-start preference persistence

The Advanced Tool switch updates only that Tool component's preference. The frontend first reads the existing plugin configuration, updates the reserved `bettervramd_auto_start_tools` object, and writes the full configuration through `PUT /v1/plugins/{plugin_id}/config`. This preserves unrelated plugin configuration fields. The preference is stored per Tool component, while the actual runtime remains package-level.

### Focused UI coverage

`tests/test_toolbox_navigation.js` includes source/contract tests for:

- Toolbox navigation and Manage/Settings page shells, with Manage as the default destination.
- The package-row layout and collapsed Advanced component list.
- Package-level Start/Stop, Update, and Uninstall actions.
- Independent per-Tool Auto-start controls.
- Removal of the retired Mock-test page and direct-invocation surface.

The Manage design and simple-list presentation were confirmed by the user in the browser. The design reference is `docs/simple-list.png`; it defines the list structure, while the implementation retains the existing betterVRAMd visual system.

## 4. Settings implementation

### WebUI rendering

Toolbox Settings is implemented in `vramd/web/app.js`:

- `refreshToolboxSettings()` loads the global Auto-start master, live Tool inventory, installed manifests, and each relevant plugin's saved configuration.
- `renderToolboxSettings()` renders one collapsed `<details>` section per Tool, with its name, package/component identity, global availability state, global availability switch, and independent Auto-start switch.
- Tool-declared `config_schema` properties are rendered dynamically rather than through Tool-specific hardcoded forms.
- The current renderer supports boolean switches, enum selects, integer/number inputs with schema minimum/maximum bounds, and text inputs. Titles, descriptions, defaults, and supported constraints are taken from the declared schema.
- `saveToolboxPluginSetting()` reads the current full plugin configuration, changes only the requested field, and writes the full object back. If saving fails, the input is restored to its prior/default value and an error notice is shown.
- A Tool without a configuration schema remains valid and simply has no schema-driven settings fields.

### API contract

The Settings page uses these application endpoints:

| Operation | Route | Contract |
|---|---|---|
| Read global Toolbox settings | `GET /v1/plugins/settings` | Returns `auto_start_enabled`. |
| Update global Auto-start master | `POST /v1/plugins/settings` | Accepts exactly one strict boolean field, `auto_start_enabled`. |
| Read live Tool inventory | `GET /v1/plugins/tools` | Returns installed Tool components with current global/chat availability and dependency readiness. Optional `conversation_id` requests conversation-specific state. |
| Update global Tool availability | `POST /v1/plugins/tools/availability` | Accepts plugin ID, component ID, and strict boolean `enabled`. |
| Update per-chat Tool activation | `POST /v1/plugins/tools/availability` | Uses plugin ID, component ID, conversation ID, and `active`; chat-scoped updates cannot write global `enabled`. |
| Read/write plugin settings | `GET/PUT /v1/plugins/{plugin_id}/config` | Reads or replaces the full bounded non-secret plugin configuration object. |

The API rejects unsupported fields and invalid types. Global availability and per-chat activation are separate request shapes and are persisted separately.

### Persistence ownership

Settings are stored in their owning application stores rather than one combined UI preference object:

- **Global Auto-start master:** the application-owned Tool availability SQLite store, in the `toolbox_settings` table. It defaults to `false`.
- **Global Tool availability:** the same application-owned SQLite store, keyed by plugin ID, component ID, and installation identity.
- **Per-chat activation/overrides:** the same store, keyed additionally by conversation ID.
- **Per-Tool Auto-start:** the host-managed plugin configuration under the reserved `bettervramd_auto_start_tools` object, keyed by component ID.
- **Tool-declared configuration fields:** the ordinary per-plugin configuration store, in that plugin's `config.json`.

Ordinary plugin configuration is stored under:

- Linux: `$XDG_CONFIG_HOME/bettervramd/plugin-config/<plugin-id>/config.json`, falling back to `~/.config/bettervramd/plugin-config/<plugin-id>/config.json`.
- Windows: `%APPDATA%/betterVRAMd/plugin-config/<plugin-id>/config.json`.

The configuration store accepts a bounded JSON object (256 KiB maximum, depth 32), rejects duplicate keys, non-standard constants, non-finite numbers, invalid values, and unsafe linked/special files, and writes atomically. Missing configuration reads as an empty object. Reads do not silently rewrite or merge values; writes replace the full object. The UI therefore performs read-modify-write to preserve unrelated fields.

### Schema validation and defaults

Tool component `config_schema` uses the shared JSON Schema Draft 2020-12 validation contract. The schema is validated when the manifest is validated, and persisted configuration is validated against the declared schema at the application boundary. Remote schema references are not accepted; supported local references are resolved within the schema.

Defaults are presentation/write behavior, not an implicit mutation on read. The Settings UI may display a declared default when no stored value exists; saving a user change persists the resulting full configuration. Invalid values are rejected by the backend and the UI restores the previous/default value rather than silently accepting an invalid setting.

The Tool configuration store is separate from Integration instance configuration and credential storage. Tool settings never contain resolved credential values.

### Focused test coverage

Relevant automated coverage includes:

- `tests/test_plugin_tool_availability.py`: global availability, per-chat overrides, and global Auto-start master persistence/validation.
- `tests/test_plugin_configuration.py`: ordinary plugin configuration storage and safety.
- `tests/test_plugin_config_schema.py`: manifest Tool schema acceptance, validation, and configuration preservation.
- `tests/test_api_server.py`: Settings, availability, and plugin configuration API contracts.
- `tests/test_toolbox_navigation.js`: Settings page structure, separation of settings, and schema-driven field rendering.

The user confirmed the Toolbox Settings fields in the browser. The global Auto-start master and per-Tool preferences are configuration only; manager-owned application startup orchestration is described in Section 5.

## 5. Startup auto-start orchestration

### Manager-owned lifecycle integration

Automatic Tool startup is implemented by `_ToolAutoStartComponent` in `vramd/api/server.py`. When `BetterVRAMdAPI` is constructed while the manager is still stopped, it registers the `tool_auto_start` component with `VRAMdManager`. The adapter's `start()` delegates to `BetterVRAMdAPI.start_auto_start_tools()`.

The application entry point constructs the manager and API before calling `manager.start()`, so Toolbox Auto-start runs as part of the manager's normal managed-component startup sequence, before the HTTP listener is opened. Startup ownership is therefore in the application manager lifecycle, not in the HTTP server's listener startup or an independent ad hoc call from `main()`.

### Eligibility and startup algorithm

`start_auto_start_tools()` follows this sequence:

1. Read the global `auto_start_enabled` master preference from `ToolAvailabilityStore`.
2. If the preference is false, log the intentional skip and return without plugin discovery or runtime starts.
3. Check plugin runtime availability. If the runtime is disabled, shutting down, or unavailable on the current platform, log the reason and skip automatic startup.
4. Discover installed plugins through the validated registry/manifest discovery path.
5. Ignore broken/unregistered installations and manifests without a valid component list.
6. Collect declared component IDs whose manifest type is `tool`. Integration components do not independently trigger package Auto-start.
7. Read the package's host-managed plugin configuration and inspect `bettervramd_auto_start_tools`.
8. Select only Tool component IDs whose preference is the exact boolean `true`. Missing, false, malformed, or non-boolean values do not qualify.
9. If at least one Tool in the package qualifies, start that package runtime once. Multiple Auto-start Tools in the same package never cause duplicate package starts.
10. Skip a package that is already active. Isolate a start/configuration/discovery failure and continue considering other packages.

Auto-start is a startup preference, not a Tool availability or chat-activation decision. The startup algorithm does not enable Tools globally or select them in conversations. Manual package Start/Stop remains available independently.

### Diagnostics and failure isolation

The startup path emits INFO-level diagnostics for the global master decision, runtime availability, installed-plugin discovery count/root, eligible Tool components, enabled per-Tool preferences, already-active skips, successful starts, and final counts. Failures to read a preference or start one package are logged and isolated; they do not prevent the application or other eligible packages from starting.

If the plugin runtime is disabled or unavailable, automatic startup is skipped without affecting API startup. The application does not fall back to an unsandboxed process launch.

### Focused validation and user acceptance

`tests/test_api_server.py` covers the global master gate, package-level de-duplication when multiple Tools request Auto-start, false/missing preferences, broken installations, failure isolation, and registration of the manager-owned startup component.

The user ran the focused manager-owned startup tests successfully: **2 passed, 208 deselected**. The user also confirmed the live WSL behavior:

- Global master enabled and at least one Tool Auto-start preference enabled: the package starts.
- Global master disabled: discovery/startup is skipped.
- Global master enabled but no Tool component has Auto-start enabled: the package does not start.

Terminal INFO diagnostics showed the expected decisions and completion messages. Slice 101 records the final implementation and user verification.

## 6. Chat and Tool integration

> [Placeholder: availability, activation, Tool selection, approvals, activity events, and Worker transport.]

## 7. Configuration, credentials, and persistence

> [Placeholder.]

## 8. API and frontend contracts

> [Placeholder.]

## 9. Tests and acceptance evidence

> [Placeholder: focused automated tests and user-validated browser/runtime behavior.]

## 10. Known gaps and deferred work

> [Placeholder: MCP management UI, connection adapters, sandbox controls, cancellation, CLI parity, and other remaining scope.]

## 11. Related documents

- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
- [Toolbox Design](TOOLBOX_DESIGN.md)
- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
- [P6 Architecture Addendum](TOOLBOX/TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn)
- [Roadmap](ROADMAP.md)
