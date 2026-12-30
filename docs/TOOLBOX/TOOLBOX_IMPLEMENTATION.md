# Toolbox Implementation

**Status:** Permanent implementation record. Repository module mapping, package and runtime contracts, Toolbox UI/API behavior, persistence, Worker integration, and current acceptance evidence are maintained here. This document describes implemented behavior and its evidence; the active future-work backlog is maintained separately in [Toolbox Next Tasks](../TOOLBOX_NEXT_TASKS_TEMP.md).

This document is the implementation record for the Toolbox subsystem. It describes what exists in the repository, where it lives, its API and persistence contracts, and the evidence and limitations of the implemented behavior. P6 is partially implemented, not closed: work was paused while Context Management limitations affected the intended Tool workflows. With P8 now complete, P6 is the next phase to resume. The backlog remains authoritative for unfinished work; resumption begins by reconciling those items against the current code and validating them rather than assuming P8 automatically resolves every prior blocker.

## 1. Implementation map

The implementation is distributed across the plugin subsystem, API/application coordination, inference protocol adapters, model Worker/Scheduler, WebUI, and focused tests. These are separate ownership boundaries; the presence of a module in this map does not mean every planned capability is complete.

### Plugin and Toolbox domain

The application-owned plugin subsystem lives in `vramd/plugins/`:

| Area | Principal modules |
|---|---|
| Manifest and package validation | `manifest.py`, `validation.py`, `package.py`, `config_schema.py` |
| Discovery and registry | `discovery.py`, `registry.py` |
| Install/update/uninstall transactions | `installation.py`, `transaction.py`, `updates.py`, `uninstallation.py` |
| Components and Integrations | `components.py`, `integrations.py`, `integration_config.py`, `integration_adapters.py`, `integration_launch.py`, `integration_process.py`, `managed_integration_process.py`, `mcp_stdio.py`, `integration_provider_resolution.py` |
| Plugin configuration and Tool availability | `configuration.py`, `tool_availability.py` |
| Credentials and private delivery | `credentials.py`, `credential_channel.py`, `credential_linux.py`, `credential_windows.py`, `unix_credential_channel.py` |
| Runtime host and RPC | `runtime.py`, `runtime_service.py`, `host.py`, `rpc.py`, `process_connection.py`, `managed_service.py`, `managed_service_runtime.py`, `service_archive_environment.py`, `linux_integration_launcher.py` |
| Sandbox and Linux enforcement | `sandbox_policy.py`, `bubblewrap.py`, `landlock.py`, `seccomp.py`, `cgroup_v2.py`, `linux_launcher.py`, `linux_sandbox.py`, `linux_sandbox_launcher.py`, `linux_integration_launcher.py`, `sandbox_bootstrap.py` |
| Model-facing catalogue and authorization | `model_tool_catalog.py`, `action_authorization.py`, `chat_continuations.py` |

### Application, inference, and Worker integration

- **API and application boundary:** `vramd/api/server.py` wires plugin discovery, package lifecycle, Tool runtime, managed Service and Integration process lifecycles, provider endpoint handoff, Tool availability, authorization, conversation activity, and HTTP endpoints. It is the integration point, not a replacement for the domain contracts in `vramd/plugins/`.
- **Application lifecycle and scheduling:** `vramd/core/manager.py` owns application component lifecycle; `vramd/core/scheduler.py` owns queue dispatch and automatic Sleep decisions.
- **Inference protocol:** `vramd/inference/tool_adapters.py` defines the structured Tool-call adapter contract; backend-specific inference remains under `vramd/inference/`.
- **Worker ownership and handoff:** `vramd/worker/` contains Worker IPC, process/pool management, and live turn registry. In particular, `turn_registry.py` correlates approval/event identities with an already-running Worker turn. The Worker owns the logical inference turn; Toolbox execution remains separate.
- **Continuation support:** `vramd/plugins/chat_continuations.py` provides bounded, single-use, in-memory continuation snapshots for the retained deterministic Demo/test path. Persistent native chats use `vramd/worker/turn_registry.py` and the Worker-owned turn contract; the API transports events and approval decisions rather than owning that logical turn.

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

The former Mock-test page, direct-invocation path, disposable mock runtime harness, and dedicated mock Tool fixture have been removed. The accepted live-model campaign remains historical acceptance evidence; it does not depend on retaining those development tools.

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

The Manage design and simple-list presentation were confirmed by the user in the browser. The implementation retains the existing betterVRAMd visual system.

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

Terminal INFO diagnostics showed the expected decisions and completion messages.

## 6. Chat and Tool integration

### Tool inventory, availability, and chat activation

The application builds Tool inventory from validated installed manifests and the application-owned availability service.

- `GET /v1/plugins/tools` returns declared Tool components from registered, valid installations. It excludes broken/unregistered packages and non-Tool components.
- The optional `conversation_id` query resolves chat-specific activation state and validates that the conversation exists.
- `ToolAvailabilityService` and `ToolAvailabilityStore` in `vramd/plugins/tool_availability.py` keep global availability and per-chat activation separate. Persistent keys include plugin ID, component ID, installation identity, and, for chat overrides, conversation ID.
- `POST /v1/plugins/tools/availability` accepts a global update using `enabled`, or a chat-scoped update using `conversation_id` and `active`. The API rejects mixed/unsupported fields.
- A chat cannot enable a globally disabled Tool or bypass dependency readiness. New chats can hold pending client-side selection overrides before a conversation ID exists; the UI applies them after the first message creates the conversation and before dispatch.

The live model catalogue is assembled by `build_model_tool_catalog()` in `vramd/plugins/model_tool_catalog.py`. It includes only installed Tools that pass the application availability check for the current conversation. Each exposed function name is an ephemeral random lookup key privately bound to the exact installed plugin/component/action identity. The model and client never provide that trusted identity.

### Chat selector and start-on-activation behavior

The chat Tools selector and Configure summary are rendered in `vramd/web/app.js`. They use the live Tool inventory and runtime snapshot. A Tool is shown OFF when its package runtime is stopped, even if a prior chat selection exists.

When a user switches on a Tool whose package is stopped but which is globally enabled and dependency-ready, the UI asks for confirmation to start the package globally and enable that Tool in the current chat. Confirming calls the package Start route and then persists the chat activation; cancelling changes neither. Globally disabled or dependency-blocked Tools remain disabled and do not offer a start prompt.

Chat-specific remembered-approval review is a separate Configure surface. It requires a saved conversation ID but does not gate Tool inventory, selection, the first message in a new chat, or model-driven Tool execution.

### Structured model Tool protocol

`vramd/inference/tool_adapters.py` defines a backend/protocol adapter registry and common structured Tool-call representation. The production native path uses the OpenAI Chat Completions structured `tool_calls` adapter for the supported llama.cpp backend/protocol combination.

The adapter owns native call normalization and reverse continuation encoding. It does not own the trusted catalogue, authorization, approval, execution, or conversation state. Ordinary assistant prose or JSON-looking content is never parsed as an executable Tool call. Unsupported backend/model/template combinations do not receive a heuristic text fallback.

The request catalogue is attached to the originating scheduled request and its logical turn. The application validates the complete returned call batch, resolves each ephemeral function name against that exact catalogue, validates JSON-object arguments against the trusted action schema, and rechecks current availability before dispatch.

### Authorization and approval

`vramd/plugins/action_authorization.py` implements `ActionAuthorizationService` and `ActionApprovalStore`.

- Action identity and permission declarations are resolved from the currently installed manifest, not from model or client input.
- The trusted execution context includes the chat scope and the Tool's global/per-chat availability state.
- Ordinary actions require approval by default, including actions with an empty permission list. The narrowly scoped Web Search auto-approval exception is supplied only by trusted application policy; a plugin cannot declare itself auto-approved.
- **Allow once** applies to the exact pending invocation. Pending approvals and one-time tokens are bounded, expiring in-memory records.
- **Always allow** stores an exact action grant for the current chat, bound to the normalized permission fingerprint. A changed permission declaration invalidates the remembered grant.
- **Deny** prevents dispatch. The denial outcome can be returned to the originating Worker turn so the model can continue without executing the denied action.
- Remembered approvals are persisted in the separate `action-approvals.sqlite3` store, can be listed by scope and revoked by exact action identity, and do not authorize replay of historical events.

The API exposes approval resolution and review/revocation routes. The WebUI renders the Tool and Action identity, a collapsed Tool-call argument disclosure, Allow once/Always allow/Deny, and chat-scoped remembered-approval review. Agent-scoped availability and approval review remain deferred.

### Durable Tool activity and Worker handoff

Tool activity is persisted as conversation events and correlated with the originating request, native Worker turn, model Tool-call ID, and approval request. Persisted event states include pending, awaiting approval, running, completed, failed, cancelled, and interrupted; a user denial is a cancelled event whose model-facing outcome is denied. The API transports events and user decisions; it does not own the native model turn.

For native inference:

- `vramd/worker/turn_registry.py` provides `LiveWorkerTurnRegistry`, binding approval/event identities to the still-running Worker turn.
- `vramd/worker/` owns Worker IPC and process/pool lifecycle.
- `vramd/core/scheduler.py` owns request queueing, terminal logical-turn completion, and the automatic Sleep/dispatch decision.
- The Worker owns inference rounds, streaming, Tool-call handoff, approval waits, Tool-result/failure receipt, and continuation until the final assistant response.
- Toolbox remains the separate application-owned action execution boundary. Plugin execution never runs inside the model Worker.

A Tool result or denial is submitted to the original live Worker turn. The Worker continues that same turn with the correlated Tool outcome. Intermediate Tool calls, approval waits, and executions do not complete the request or trigger automatic Sleep. After the Worker reports terminal turn completion, the Scheduler applies the queue/Sleep policy and the Worker performs actual Sleep when instructed.

The Worker-owned architecture and full Mermaid turn-flow are documented in Section 11 of the Toolbox Architecture document.

### Conversation history and restart behavior

Tool events retain their lifecycle in conversation history: pending approval, running, completed, denied, failed, or interrupted. Raw arguments and results are collapsed by default in the WebUI. Completed events remain historical and are not re-executed when history is restored.

On application startup, pending approvals and running Tool events are marked interrupted according to the recovery contract. Pending approvals are not restored as executable requests, running operations are not resumed or retried, and remembered approvals remain separate persistent grants subject to current action/fingerprint validation.

### Focused test and live acceptance surface

Relevant coverage includes:

- `tests/test_plugin_tool_availability.py`, `test_plugin_model_tool_catalog.py`, and `test_plugin_model_tool_dispatch.py`.
- `tests/test_plugin_action_authorization.py`, `test_plugin_approval_resolution.py`, and `test_plugin_invocation_events.py`.
- Chat continuation, Tool delivery, Tool loop, and fake-model/runtime integration tests.
- `tests/test_tool_protocol_adapters.py`, Worker IPC/turn tests, Scheduler tests, and `tests/test_api_server.py`.
- `tests/test_toolbox_navigation.js` and focused WebUI chat interaction tests.

The revised live acceptance campaign was completed and user-accepted for the tested native llama.cpp path, including approval and denial, Tool failures, repeated Tool use, multiple calls in one turn, history restoration, and queue/Sleep ordering. The tested Qwen3-VL path passed repeated-call and multi-call reruns. This acceptance must not be generalized to every model/template/backend. Qwen Coder remains a model-specific compatibility caveat, and the exact runtime-selected chat-template identity remains an evidence gap. Full interactive CLI Tool approval/activity parity remains incomplete.

## 7. Configuration, credentials, and persistence

### Ordinary plugin configuration

`vramd/plugins/configuration.py` implements `PluginConfigStore` for bounded, non-secret per-plugin configuration. The default root is:

- Linux: `$XDG_CONFIG_HOME/bettervramd/plugin-config/<plugin-id>/config.json`, falling back to `~/.config/bettervramd/plugin-config/<plugin-id>/config.json`.
- Windows: `%APPDATA%/betterVRAMd/plugin-config/<plugin-id>/config.json`.

The store requires the plugin to be registered, accepts only a JSON object, limits each configuration to 256 KiB and nesting depth 32, rejects duplicate keys/non-standard constants/non-finite values, and rejects unsafe linked or special files. Writes use a private per-plugin directory and atomic replacement. Missing configuration reads as an empty object; corrupt or unsafe data returns an error rather than being silently replaced. The API uses full-object GET/PUT, not a partial merge.

Tool component `config_schema` is validated by `vramd/plugins/config_schema.py` using JSON Schema Draft 2020-12. The Tool settings UI reads the schema from the installed manifest and persists non-secret values through this store. Auto-start uses a reserved host-managed key in the same object and the UI preserves other fields when updating it.

### Integration instances and configuration

`vramd/plugins/integrations.py` defines component/instance identities, validates instance records, resolves selections, and tracks active use. `IntegrationUsageTracker` provides acquire/release leases and blocks normal instance removal while an operation is using that instance.

`vramd/plugins/integration_config.py` implements `IntegrationConfigStore`. Its default path is `integrations.json` alongside the installed-plugin registry under the platform application configuration directory. The store is bounded to 1 MiB and 256 instances, uses strict JSON parsing, rejects duplicate keys and non-standard constants, and persists through an atomic write path with private POSIX permissions. Symlink/reparse-point and special-file paths are rejected.

Stored instance records include the exact plugin/component/instance reference, Integration type, enabled state, non-secret configuration, schema fingerprint, and opaque credential bindings. The store rejects secret-looking configuration keys/values; secret values belong only in the native credential store.

Selection precedence is chat-specific override, then global default, then automatic selection only when exactly one eligible enabled instance exists. Missing, disabled, stale, invalid, or ambiguous explicit selection fails closed. The API and UI now expose both global defaults and chat-specific instance selection.

The API in `vramd/api/server.py` exposes list, create, inspect, complete-replacement update, and removal operations for Integration instances. It derives the Integration type and cardinality from the installed component manifest, requires the component to be enabled and dependency-ready for writes, and rejects unsupported list-filter combinations. `single` cardinality is checked at the API boundary and enforced again atomically by `IntegrationConfigStore.put_instance`, preventing concurrent writes from exceeding the declared limit. Update preserves existing credential bindings while replacing non-secret configuration and enabled state. API responses omit credential-binding names and opaque references. Active-use leases block update/removal; removal prunes global selections and per-chat overrides that referenced the instance in the same store transaction.

The Toolbox **Integrations** subview provides the user-facing instance-management experience. It discovers installed manifest-declared Integration components, displays readiness and configured connections, and creates named instances using fields generated exclusively from the component's declared `config_schema`. Existing instances display enabled/disabled state, schema validity/migration state, validation issues, and non-secret configuration. Each connection can be enabled or disabled independently; updates preserve the existing configuration. The UI respects manifest cardinality: a single-cardinality component cannot add another connection, while a multiple-cardinality component can create additional named instances. The API remains authoritative for validation and cardinality.

The subview is separate from Manage's package lifecycle and Settings' global Tool preferences. It does not execute package-authored UI or code. The Integrations subview includes a global default selector for each Tool → Integration dependency; it offers only enabled, schema-valid instances that do not require migration, and distinguishes an explicit global default from automatic selection when exactly one eligible instance exists.

Per-chat selection is presented in **Chat → Configure → Tools → Integrations**. It shows the effective connection and its source, allows a chat-specific connection override, and provides **Use global default** to clear that override. The composer Tools picker remains Tools-only. Existing-chat changes persist immediately. For a new chat, a chosen connection is held pending and persisted after the first message creates the conversation, before that first turn is dispatched. The UI says **“Choice saved for new chat”** while the choice is pending.

The API exposes `GET /v1/plugins/integrations/selections` (optionally scoped by `conversation_id`), `POST` to save a global or chat-specific selection, and `DELETE` to clear the selected scope. Responses expose selection status/source and non-secret eligible-instance metadata, not configuration values or credentials. The selection API tests cover global defaults, chat overrides, reset-to-global, and rejection of disabled or undeclared instances. The complete JavaScript suite passed 183/183 and the complete Python suite passed 2,917/2,917 after the A4 UI and persistence changes. Chat-specific configuration overlays use `GET`, `PUT`, and `DELETE` at `/v1/plugins/integrations/instances/{plugin_id}/{component_id}/{instance_id}/config-overlay`. GET returns the saved base config, sparse chat overlay, merged effective config, and fingerprint; PUT replaces the sparse overlay; DELETE resets the whole overlay or a selected object-key path. All require an existing `conversation_id`, and responses never expose credential bindings or secret values. The store uses schema version 2 and persists overlays separately from instance records, keyed by conversation and exact Integration instance reference. Recursive merge, merged-schema validation, deterministic SHA-256 effective-config fingerprints, full/path reset, instance-removal pruning, and conversation-deletion cleanup are covered by regression tests.

Integration configuration schemas use JSON Schema Draft 2020-12. Defaults are applied only during explicit writes or migration, not silently on reads. The store fingerprints the normalized schema; a changed/missing fingerprint requires an explicit migration even if existing values still validate. Migration is blocked while the instance is in use, and failed migration preserves the prior record. Plugin-supplied migration code is not executed.

### Integration adapter registry

`vramd/plugins/integration_adapters.py` defines the protocol-neutral `IntegrationAdapter` invocation contract and application-owned `IntegrationAdapterRegistry`, keyed by the manifest's `adapter_type`. The registry exposes `builtin`, `http.api`, and `mcp.stdio` as distinct implementation choices; `integration_type` remains the capability identity. The `mcp.stdio` registration wraps the existing `IntegrationConnectionManager` and retains its instance/effective-configuration identity, leases, credential delivery, and shutdown lifecycle. `builtin` and `http.api` are application-hosted registrations without executable handlers yet. They can be declared and configured without a consuming Tool, but dispatch fails closed with `integration_adapter_unavailable`; there is no MCP fallback or placeholder success. Legacy manifests without `adapter_type` retain `mcp.stdio` behavior. The Toolbox Integrations view displays both capability and adapter identities.

No arbitrary HTTP request executor is implemented. A future non-MCP Tool must define a bounded operation mapping, and HTTP execution must first define and enforce SSRF/network-target restrictions. Actual built-in operations are likewise deferred until an application-owned capability is specified.

### Native credential store

`vramd/plugins/credentials.py` implements `PluginCredentialStore` over approved native OS credential backends:

- Linux: Secret Service through `credential_linux.py`.
- Windows: Windows Credential Manager through `credential_windows.py`.

There is no generic keyring or plaintext-file fallback. An unavailable or locked native store is reported as unavailable; the application does not silently weaken credential storage.

Credential references are opaque, versioned identifiers (currently `bvr1_`-prefixed) scoped to the owning plugin. Integration instances bind named credential references to their configuration. Ordinary configuration stores only references, never secret values. Credentials are excluded from manifests, model context, conversation history, logs, command-line arguments, environment variables, and ordinary plugin files.

### Private credential delivery

The application resolves the credentials required for an Integration instance only for the authorized invocation. `ResolvedIntegrationCredentials` exposes short-lived values through read-only memory views and is explicitly closed after use.

The private frame contract is implemented in `credential_channel.py` and the Linux transport in `unix_credential_channel.py`:

- Maximum 64 credentials per delivery.
- Maximum 2500 bytes per credential value.
- Maximum 256 KiB per frame.
- Bounded delivery timeout.
- Frame identity binds delivery to the intended plugin; Linux peer authentication verifies the launched process identity using kernel peer credentials.
- The Linux launcher uses an inherited Unix-domain socket pair. The private channel is separate from plugin JSON-RPC/stdin/stdout and must not be replaced with secrets in environment variables, arguments, or ordinary files.

The Linux private channel is implemented and covered by focused tests. Windows Credential Manager storage exists, but Windows sandbox enforcement and protected process-bound credential delivery are not yet implemented as a complete supported runtime path.

### Approval and availability persistence

Remembered action approvals are stored separately from conversations in `action-approvals.sqlite3`, implemented by `ActionApprovalStore` in `vramd/plugins/action_authorization.py`. Records are scoped to exact plugin/component/action identity and chat/agent scope, and include a permission fingerprint. Current live behavior is chat-scoped; agent identity/UX remains deferred.

Pending approval requests and Allow-once tokens are in-memory, bounded, and expiring. They are not restored after restart. A remembered grant does not make an old invocation runnable and cannot authorize replay of a historical Tool event.

Global Tool availability, chat overrides, and the global Auto-start master are persisted separately in `tool-availability.sqlite3` by `ToolAvailabilityStore`, as described in Section 4. Per-Tool Auto-start and ordinary Tool configuration remain in the plugin's host-managed `config.json`.

### Durable conversation Tool events

`vramd/db/database.py` implements Tool event persistence in the conversation database through `create_tool_event()`, `update_tool_event()`, `get_tool_event()`, `list_tool_events()`, and `mark_incomplete_tool_events_interrupted()`.

The database enforces forward-only lifecycle transitions. Stored statuses are `pending`, `awaiting_approval`, `running`, `completed`, `failed`, `cancelled`, and `interrupted`. A user denial is persisted as a `cancelled` event with the `user_denied` error code; the approval/Worker continuation layer translates that into a denied outcome for the model. The event status must not be confused with the model-facing Tool outcome label.

Event data is bounded: arguments up to 256 KiB, results up to 1 MiB, and errors up to 16 KiB. Events are tied to a conversation and update its activity timestamp. On startup, pending, awaiting-approval, and running events are marked interrupted. Completed events remain historical; no event is resumed or automatically re-executed.

### Focused test coverage

Relevant persistence and credential coverage includes:

- `tests/test_plugin_configuration.py` and `tests/test_plugin_config_schema.py`.
- `tests/test_plugin_integration_config.py` and `tests/test_plugin_integrations.py`.
- `tests/test_plugin_credentials.py`, `tests/test_plugin_credential_channel.py`, and `tests/test_plugin_unix_credential_channel.py`.
- `tests/test_plugin_tool_availability.py`, `tests/test_plugin_action_authorization.py`, and `tests/test_plugin_invocation_events.py`.
- `tests/test_conversation_tool_events.py` and `tests/test_conversation_database.py`.

The Architecture document owns the full data-boundary and secret-handling requirements. This section records the concrete stores and current implementation limits.

## 8. API and frontend contracts

### API ownership

The Toolbox HTTP API is implemented in `vramd/api/server.py` and is exposed by the existing application API server. It delegates to the plugin domain services and conversation database; it does not duplicate package validation, runtime supervision, authorization, or persistence logic in route handlers.

The primary plugin/Tool endpoints are:

| Method | Route | Purpose |
|---|---|---|
| GET | `/v1/plugins` | Discover registered packages and report orphan directories separately. |
| GET | `/v1/plugins/{plugin_id}` | Read one registered package's manifest and discovery state. |
| POST | `/v1/plugins/install` | Install a validated local `.bvrplugin` upload. |
| PUT | `/v1/plugins/{plugin_id}/package` | Update a package under the runtime mutation guard. |
| DELETE | `/v1/plugins/{plugin_id}` | Uninstall with retain/delete data policy. |
| GET | `/v1/plugins/runtime` | Read the package runtime snapshot. |
| GET | `/v1/plugins/{plugin_id}/runtime` | Read one package runtime state. |
| POST | `/v1/plugins/{plugin_id}/start` | Start the package runtime. |
| POST | `/v1/plugins/{plugin_id}/stop` | Stop the package runtime. |
| GET / PUT | `/v1/plugins/{plugin_id}/config` | Read or replace the full non-secret plugin configuration object. |
| GET | `/v1/plugins/settings` | Read the global Toolbox Auto-start master preference. |
| POST | `/v1/plugins/settings` | Update the strict boolean global Auto-start master. |
| GET | `/v1/plugins/tools` | Read the live installed Tool inventory; optional `conversation_id` returns chat-specific state. |
| POST | `/v1/plugins/tools/availability` | Update either global Tool availability or one chat's activation. |
| GET | `/v1/plugins/integrations/selections` | List each Tool → Integration dependency, eligible instance metadata, global selection, and effective selection; optional `conversation_id` resolves chat precedence. |
| POST | `/v1/plugins/integrations/selections` | Save a global default or chat-specific Integration instance selection. |
| DELETE | `/v1/plugins/integrations/selections` | Clear the global default or chat override and restore the applicable inheritance/automatic-selection behavior. |
| GET | `/v1/plugins/approvals` | List remembered approvals for an existing chat scope. |
| POST | `/v1/plugins/approvals/resolve` | Resolve the exact pending Tool event/request with allow-once, remember, or deny. |
| POST | `/v1/plugins/approvals/revoke` | Revoke a remembered grant by exact action and scope identity. |

Legacy approval helper routes `/v1/plugins/approvals/approve-once` and `/v1/plugins/approvals/remember` remain in the API implementation; the live chat approval relay uses the exact event-correlated `/resolve` path. Approval review currently accepts chat scope only.

Route handlers validate method-specific payload shape and strict types, delegate to the corresponding service, and translate known domain errors into stable HTTP status/error responses. Unexpected failures are logged and returned as safe operation errors. Client-provided plugin/action identities never replace the trusted installed manifest or request catalogue.

### Frontend page and navigation contract

`vramd/web/index.html` provides the Toolbox navigation entry and the Manage/Settings page shells. `vramd/web/app.js` owns page activation, history/title/active navigation state, data refresh, and user interactions. The Toolbox navigation exposes Manage and Settings and defaults to Manage. The former Mock-test product surface and its direct invocation path have been removed.

The frontend uses the same API contracts for both Toolbox management and chat Tool use. It does not import plugin modules, execute plugin code, parse model output into Tool calls, or independently authorize actions. It renders application-provided inventory, runtime, availability, approval, and event state.

### Chat transport and event contract

The chat submission/streaming path carries model output and application Tool activity through the existing API/Worker transport. Structured Tool calls are normalized by the inference adapter and resolved against the private request catalogue on the application side. The frontend receives activity/approval state for display; user approval decisions are sent back with the exact request and Tool event identities.

For native Worker turns, approval resolution is relayed to the existing live Worker turn through `LiveWorkerTurnRegistry`. It is not submitted as a new inference request and does not create a second client-side Tool loop. The Worker owns continuation; the API transports the event and decision.

### Frontend regression coverage

`tests/test_toolbox_navigation.js` checks the Toolbox page shells, navigation/default destination, global settings group exposure, Manage/Settings rendering contracts, removal of the Mock-test page, and the live chat selector/Configure/activity contracts. Additional chat interaction tests cover popover focus/dismissal, approval UI, streamed Tool outcomes, and native Worker-turn behavior.

API and frontend tests are not interchangeable: source/DOM contract tests do not prove package runtime enforcement or live native model compatibility. Those require the focused backend/runtime tests and the user-validated end-to-end scenarios recorded in Section 9.

## 9. Tests and acceptance evidence

### Package and plugin foundation

Focused automated coverage exists for the package lifecycle and plugin runtime boundaries:

- Manifest validation and bounded ZIP inspection: `tests/test_plugin_manifest.py`, `test_plugin_package.py`.
- Discovery, registry, installation, transactions, update, and uninstall: `test_plugin_discovery.py`, `test_plugin_registry.py`, `test_plugin_installation.py`, `test_plugin_transaction.py`, `test_plugin_updates.py`, and `test_plugin_uninstallation.py`.
- Component catalog and dependency readiness: `test_plugin_components.py`.
- Runtime host, JSON-RPC, process connection, and lifecycle: `test_plugin_host.py`, `test_plugin_rpc.py`, `test_plugin_process_connection.py`, `test_plugin_runtime.py`, and `test_plugin_runtime_service.py`.
- Linux sandbox launch and enforcement: Bubblewrap, Landlock, seccomp, cgroup v2, launcher, bootstrap, and credential-channel test modules.
- Configuration, Integration instances, and credentials: plugin configuration/schema, Integration config, Integration selection/leases, native credential store, and private credential-channel suites.

The user ran focused package, runtime, configuration, credential, API, authorization, and sandbox suites throughout implementation. The relevant Integration and sandbox acceptance evidence is summarized below.

### Toolbox Manage and Settings

The user confirmed the Manage simple-list presentation in the browser: one package row, package-level Start/Stop, Update and Uninstall, and a collapsed Advanced component list with independent per-Tool Auto-start.

The user also confirmed the Toolbox Settings fields in the browser, including collapsed Tool settings sections, global availability, per-Tool Auto-start, and Tool-declared schema settings. The global Auto-start master is disabled by default and manager-owned startup orchestration was subsequently verified.

Relevant frontend coverage is in `tests/test_toolbox_navigation.js`; API/configuration coverage is in `tests/test_plugin_tool_availability.py`, `test_plugin_config_schema.py`, `test_plugin_configuration.py`, and `tests/test_api_server.py`. The user also verified JavaScript syntax with `node --check vramd/web/app.js`.

### Automatic startup acceptance

The manager-owned startup integration was user-validated. The focused user-run API tests passed: **2 passed, 208 deselected**. Live WSL checks confirmed all three expected cases: master plus per-Tool Auto-start enabled starts the package; master disabled skips startup; master enabled with no Tool preference enabled does not start the package. Startup diagnostics reported the decisions and final result.

### Authorization, activity, and persistence

Focused tests cover global/chat availability, action-level authorization, Allow once/remember/deny, exact approval resolution/revocation, durable event transitions, restart interruption, and no replay. Relevant suites include:

- `tests/test_plugin_action_authorization.py`
- `tests/test_plugin_approval_resolution.py`
- `tests/test_plugin_invocation_events.py`
- `tests/test_conversation_tool_events.py`
- `tests/test_plugin_chat_tool_delivery.py`
- `tests/test_plugin_chat_continuations.py`

The user validated the conversation activity and approval UI, including history restoration and exact correlation of approval outcomes with the original Tool event/Worker turn.

### Native model and Worker acceptance

The deterministic mock-runtime harness and its dedicated tests were development tooling, not production behavior. They have been removed now that the Mock-test feature and its supporting harness are retired. Generic dependency-injection seams and focused tests for production components remain.

The native Worker path has focused coverage across Worker IPC, turn dispatch/registry, Scheduler completion/Sleep decisions, API event transport, and approval handoff. The revised live campaign was user-accepted for the tested native llama.cpp path, including:

- Structured Tool request and result continuation in the same logical Worker turn.
- Allow, Deny, and Tool execution failure outcomes.
- Repeated Tool use across turns and multiple Tool calls in one turn.
- Worker remains awake during approval and Tool execution.
- Conversation history restoration and durable Tool event correlation.
- Queue dispatch and post-turn Sleep ordering.
- Non-VRAM Tool execution leaves model residency unchanged until Scheduler's terminal decision.

The tested Qwen3-VL path passed repeated-call and multi-call reruns. This is not a blanket claim for all models, templates, backends, or operating systems. Qwen Coder native Tool-call compatibility remains model-specific/open, and the exact runtime-selected chat-template identity remains an evidence gap (E-006). A single combined automated native Worker-to-Toolbox-to-Worker regression remains optional follow-up; focused boundary tests and live acceptance are already present.

The accepted live campaign covered all planned phases:

| Phase | Scenario | Accepted result |
|---|---|---|
| 0 | Environment and baseline inventory | PASS; baseline captured |
| 1 | Tool availability baseline (originally exercised with a disposable mock fixture) | PASS; historical campaign evidence |
| 2 | Real-model native Tool-call selection and formatting | PASS overall; Qwen Instruct produced a genuine native call. Qwen Coder emitted JSON-like ordinary text and remains a model-specific caveat. |
| 3 | Browser-owned WebUI Allow and same-turn continuation | PASS |
| 4 | Denial and controlled Tool-execution failure continuation | PASS |
| 5 | Repeated Tool use across turns in one conversation | PASS on Qwen3-VL rerun |
| 6 | Multiple Tool calls in one logical turn | PASS on Qwen3-VL rerun |
| 7 | Queue continuation and Sleep ordering | PASS for lifecycle and Scheduler ordering; model response-quality caveats remain |
| 8 | WebUI/CLI Worker-turn lifecycle parity | PASS for shared lifecycle ownership, not full interactive CLI Tool parity |
| 9 | Restore/reload and historical Tool activity | PASS; terminal events remained historical and were not replayed |
| 10 | Final cleanup and acceptance review | PASS; no pending approvals, active requests, or queued work remained |

The campaign's accepted scope is the tested native llama.cpp path and scenarios, including Qwen3-VL repeated-call and multi-call reruns. Earlier failed attempts remain historical evidence and are superseded by the successful revised/rerun scenarios; they are not erased or generalized into universal model compatibility.

### Worker readiness and retained Sleep/Wake acceptance

The Worker readiness gate is implemented and user-validated. Inference is dispatched only when the Worker is tracked and alive, running, not quarantined, awake, and connected to a ready backend. The final Manager-side gate and native model-turn dispatch both enforce this readiness contract.

The related retained-worker corrections are also complete and user-validated:

- A sleeping Worker enters the normal WAKE path before any backend readiness probe; an unavailable asleep-state probe must not trigger unload/replacement.
- Once runtime settings and GPU policy still match, a retained GPU-backed Worker's launch-time layer placement remains authoritative for WAKE. Replacement is a recovery path only when WAKE itself fails; multimodal admission still checks its validated profile.
- A retained CPU-only Worker launched with GPU policy `off` remains reusable for a later permissive `auto` inference request rather than being unnecessarily replaced.
- Chat inference preparation reuses a healthy retained Worker's launch settings (GPU policy, context size, parallel capacity, and threads) instead of overriding Manage Advanced settings with application-wide defaults.
- Tool-turn lease release verifies the Worker's resulting `sleeping` state rather than treating the successful `None` return from `sleep_model()` as failure. Retained-worker limit enforcement is invoked using its correct no-argument contract.

Focused regression coverage includes `WorkerProcess.is_ready_for_inference()`, wake-before-readiness-probe behavior, CPU-only retained reuse, retained launch-setting reuse, Tool-turn Sleep acknowledgement, and retained-limit enforcement. The user confirmed the readiness-gate work and its validation complete. This supersedes the stale temporary note that validation was pending.

### Integration and sandbox foundation acceptance

The Integration configuration and credential foundation was user-validated through the following focused runs:

| Implemented capability | User-run result |
|---|---|
| Integration instance identity, deterministic selection, and active-use leases | 13 passed |
| Persistent instances, global defaults, chat selection overrides, strict/atomic storage | 20 passed |
| Draft 2020-12 Integration schema validation and bounded local references | 49 passed |
| Schema-aware writes, explicit defaults, non-destructive reads and invalidity reporting | 51 passed |
| Schema fingerprints and explicit, atomic migration | 55 passed |
| Integration instance management API and atomic cardinality enforcement | 4 passed |
| Toolbox Integrations UI navigation, schema-driven connection creation, readiness/cardinality, enablement, and presentation regressions | 22 passed; user browser-validated |
| Global/per-chat Integration selection UI source-contract coverage and complete WebUI suite | 183 passed; user-run full suite |
| Complete Python regression suite after A4 implementation | 2,917 passed; user-run full suite |
| Plugin-scoped credential bindings and short-lived resolution bundles | 52 passed |
| Bounded private credential frame and process-bound channel contract | 64 passed |
| Immutable sandbox policy and global/per-plugin resolution semantics | 39 passed |
| Strict Python runtime entrypoint and trusted launch-spec resolution | 84 passed |
| Generic Integration adapter registry, manifest/catalogue/configuration/dispatch, MCP connections, Managed Service, Web Search, and credential-channel regressions | 257 passed (user-run) | 
| Integration API and instance-selection regressions | 35 passed (user-run) |
| Integration launch/lifecycle regressions | 17 passed (user-run) |
| Toolbox Integrations adapter-identity UI regression | 24 passed (user-run); live Integrations view confirmed |

The cross-platform enforcement design was consolidated in Architecture. The Linux enforcement implementation: WSL Bubblewrap acceptance passed **25 tests**, including real filesystem/network/process denials, credential authentication, and process-tree cleanup; focused delegated-cgroup/launcher tests passed **26 tests**; registry-backed resolver/launcher tests passed **54 tests**. Earlier focused runs also validated the capability probe (21), Landlock/seccomp (33/38), private credential transport (37), process connection (52), and Bubblewrap command construction (9). These are separate focused runs, not one aggregate suite.

The Linux launcher was subsequently wired into application lifecycle management and user-validated in the application runtime integration work. The launcher is owned by the main application process, not a WebSocket-bound thread, so WebSocket closure does not kill its parent or implicitly terminate the sandbox process. Real WSL acceptance verified the integrated Bubblewrap/Landlock/seccomp isolation path, filesystem/network/process restrictions, credential endpoint authentication, and process-tree cleanup. Focused fixture tests cover cgroup v2 configuration and lifecycle, but a real writable delegated cgroup v2 subtree and actual kernel memory/process enforcement have not been demonstrated in WSL. CPU quota/percentage enforcement is not provided by `RLIMIT_CPU`. Windows sandbox and protected credential delivery remain unimplemented.

### Acceptance boundary

Passing a package, runtime, API, UI, fake-model, or protocol-adapter test proves only that boundary. The real-model native acceptance applies only to the tested llama.cpp/Qwen3-VL scenarios. The Integration subprocess and Service endpoint handoff, persistent MCP connection manager, authorized Tool dispatch, Integration instance selection/leases, installed Web Search chat path, and operation-level Cancel/Force Quit for native and MCP Tool actions are implemented and user-verified. Slice 06 lifecycle verification also covers provider graph planning, Service-before-Integration launch and endpoint injection, package update/uninstall, shared-provider retention and leases, recovery, and shutdown ordering through focused tests. Remaining independent gaps include the workspace-restricted Files Tool, full CLI interaction, component Force Shutdown, delegated cgroup acceptance, Windows sandbox, and VRAM-intensive Tool coordination.

### P6 C1: Operation cancellation and Force Quit

Operation-level controls are implemented for package-runtime Tool actions and MCP Integration Tool actions. The application registers active operations against durable Tool-event identity, exposes conversation/event-scoped Cancel and Force Quit endpoints, and rejects stale or mismatched controls. Cooperative cancellation is confirmed by the execution transport before the durable event becomes `cancelled`; a normal completion wins a cancellation race. Native JSON-RPC cancellation and MCP `notifications/cancelled` are delivered independently of the blocked response reader. Force Quit targets the exact operation process tree and reports success only after exit/reaping is confirmed. Managed Integration Service dependency leases are released only after confirmed process exit; uncertain cleanup retains the lease and reports failure. Durable Force Quit outcomes become `interrupted`. The WebUI exposes running-operation Cancel and confirmed Force Quit controls, with Force Quit remaining available after a Cancel request. These controls are separate from chat-generation Cancel and component/package Stop or Force Shutdown.

User-accepted validation on 2026-12-30:
- Focused operation/API Python modules: **382 passed in 263.32s**.
- Complete Python regression suite: **3,003 passed in 1020.15s**.
- Complete JavaScript suite: **187 passed**.
- User live-browser acceptance covered the operation controls and escalation while component Stop waits.

### Installation Manager provider-environment acceptance

Implementation Slices 04 and 05 establish the initial verified Python provisioning path. Slice 04 supplies the strict lockfile, exact upstream wheel acquisition, SHA-256 verification, and verified content-addressed cache. Slice 05 consumes that cache to stage a private CPython 3.14/Linux x86_64 environment, install the exact validated wheel closure without pip or package-authored code execution, and atomically publish the environment with operation/provider ownership metadata. Rollback removes only identity-derived staging or a published environment whose marker and manager-owned path are verified. The cache remains independent of provider cleanup.

User-run focused validation evidence:

| Checkpoint | Focus | Result |
|---|---|---|
| Slice 05 B | Provider environment staging, lockfile/cache foundations, package-carried runtime regression | **70 passed in 0.68s** |
| Slice 05 C | Verified wheel-set installation and provider staging/cache regressions | **75 passed in 0.60s** |
| Slice 05 D | Ownership marker, atomic publication, collision handling, rollback, unsafe-path rejection | **23 passed in 0.40s** |

### Provider-backed Integration launch acceptance (Implementation Slice 06)

Slice 06 adds read-only resolution of a committed provider environment for an Integration component and an explicit provider-backed launch mode. The launch uses the provider venv interpreter and only its validated purelib/platlib directories. The trusted bootstrap runs with isolated interpreter flags, excludes app-venv, user-site, arbitrary `PYTHONPATH`, and other-provider imports, and mounts the provider environment read-only through Bubblewrap with the corresponding Landlock grant. Existing package-backed launch behavior and package-carried dependency materialization remain unchanged.

User-run focused validation evidence:

| Checkpoint | Focus | Result |
|---|---|---|
| Slice 06 B | Committed provider/consumer resolution and published environment verification | **90 passed in 2.88s** |
| Slice 06 C | Provider-backed launch specification, bootstrap, Bubblewrap, and legacy regressions | **159 passed in 2.95s** |
| Slice 06 D | Real WSL/Linux published-provider environment launch through Bubblewrap/Landlock/seccomp; provider-only import, write denial, and STDIO/process lifecycle | **1 passed, 16 deselected in 2.41s** |

The real smoke test stages a provider environment, installs a pinned locally generated wheel fixture, publishes and resolves the environment, then launches a fixture Integration through the actual Linux sandbox path. It confirms the module came from the selected provider environment, rejects app/user/other-provider import paths, denies writes to the provider root, and verifies stdin/stdout, stderr diagnostics, and clean process exit.

The provider-backed launch mode is explicit; it does not silently migrate existing Integrations. The package-carried runtime materializer and launch path remain a compatibility path for older declarations. Web Search/SearXNG uses provider requirements and package-time lock generation. Its Service startup, generic endpoint injection, Integration subprocess ownership, MCP connection management, Tool dispatch, instance selection, and active-use lease path are implemented. The Installation Manager coordinates journaled package/provider install, update, and removal transactions, including graph commit, compensation/recovery, and shared-provider retention. Slice 06 lifecycle verification used the actual Web Search manifest for provider-graph planning and API Integration launch/endpoint injection, alongside focused transaction, retention, recovery, and shutdown tests.

### Package/provider transaction acceptance (Installation Manager Implementation Slice 07)

The Installation Manager now owns the `.bvrplugin` package install, shared-aware removal, and update transaction paths. Operations stage package payload and required providers, journal operation-owned side effects, commit provider/resource/consumer graph changes atomically with the durable commit marker, and use compensation only before commit. Registry publication and cleanup are recoverable post-commit follow-up; shared providers remain while committed consumers still reference them. Package-authored code remains non-executable during provisioning, and the package-carried wheel materializer remains a compatibility path for older declarations.

User-run validation:
- Package update coordinator and execution/recovery regressions: **72 passed in 1.79s** (`tests/test_plugin_installation_manager_execution.py`).
- Package update API route focused regressions: **4 passed, 221 deselected in 6.33s**.
- Full API server module, including package install/update/removal and startup recovery routes: **225 passed in 120.74s** (`tests/test_api_server.py`).

The actual Web Search manifest is separately covered by provider-graph planning and API launch/endpoint-injection regressions. The installed Web Search Tool → MCP Integration → managed SearXNG Service chat path and wider shared-provider lifecycle were user-verified under Integration Connections Slice 06. These Integration runtime checks are not prerequisites for, or part of, the package-update API test claim.
### Managed Service and Integration activation handoff (Implementation Slice 02)

The API now starts the committed Service providers required by an installed Integration before launching that Integration through the Linux Integration Bubblewrap launcher. It resolves the Integration's provider-isolated Python environment, mounts the installed package and provider environment read-only, and passes a generic JSON provider-ID-to-loopback-endpoint map through the allowlisted environment variable BETTER_VRAMD_SERVICE_ENDPOINTS. The package-owned SearXNG entrypoint resolves its declared provider ID and validates that the endpoint is loopback HTTP.

ManagedIntegrationProcessHost owns the Integration child process and retains the Integration component's Service references until the child exits or is stopped. Unexpected exit is observed on refresh; shutdown closes the process before releasing Service dependencies. API shutdown stops Integration children before the shared Service runtime. Package update and uninstall use an Integration mutation guard so a new child cannot start while package payload is being replaced or removed.

Focused tests cover Integration process lifecycle, API endpoint injection, and the package-owned SearXNG endpoint adapter. The user has also verified the installed `.bvrplugin` runtime and real-model Web Search Tool path, including the MCP STDIO wrapper, managed SearXNG Service, sandbox DNS/network access, and result return. Slice 06 adds actual-manifest provider-graph planning and launch-order regressions, with the wider lifecycle boundaries covered by focused provider transaction, shared-reference, lease, uninstall-retention, recovery, and API startup/shutdown tests.

## 10. Known gaps and deferred work

### Incomplete first-milestone capabilities

The plugin foundation and tested native Worker path are implemented, but the broader agreed first milestone is not complete. The following capabilities remain open:

- **Integration adapter execution:** the generic adapter contract and registry are implemented for `builtin`, `http.api`, and `mcp.stdio`. The native MCP STDIO registration is wired into the existing authorized dispatch and lifecycle path. The built-in and HTTP/API registrations are discoverable/configurable but intentionally have no executor yet; bounded non-MCP operation mapping, HTTP SSRF/network-target policy and actual built-in operations remain deferred until a concrete Tool capability requires them.
- **Integration configuration experience:** the Toolbox Integrations subview for creating/configuring named Integration instances, managing enabled state, and selecting global defaults is implemented and user-verified. Per-chat instance selection is available in Chat → Configure → Tools → Integrations; existing-chat and new-chat persistence are user-validated. The same Configure area provides a schema-driven chat overlay editor for saved conversations, showing inherited values, saving sparse differences, and resetting individual fields or all overrides. Browser validation confirmed the editor behavior and its absence before a conversation exists. Focused Python Integration/config/API tests passed 61/61, and the WebUI chat-interaction suite passed 88/88. A combined dispatch/connection-manager mock regression passed 1/1: distinct chat-effective configurations start isolated connections, repeated identical configuration reuses its connection, dispatch receives the correct effective values, usage leases are released, and the saved instance configuration remains unchanged. Credential-binding mutation and invalidation of all running process variants remain deferred.
- **Initial Web Search Tool and Integration:** implemented and user-verified end to end through the installed SearXNG-backed MCP path. Its narrow application-owned automatic-approval exception must not be generalized to other actions.
- **Workspace-restricted read-only Files Tool:** implement and verify access restricted to the betterVRAMd workspace. Broader folder selection and write/delete access are not part of this initial capability.
- **Dependency and effective-policy explanation:** implemented and user-validated. Manage/Settings explains dependency readiness and effective Tool availability; package-runtime sandbox Settings provide persistent global defaults, per-plugin overrides, inheritance/reset, and the effective-policy precedence summary. Integration and Managed Service policies remain separate.
- **Component Force Shutdown:** complete the explicit dependent-operation interruption flow, confirmation, event outcomes, and cleanup/error behavior. Normal shutdown remains blocked while active-use leases exist.
- **CLI interaction parity:** complete interactive Tool selection, approval, activity/result, cancellation, and Force Quit behavior. CLI submission and streaming through Manager are verified, but full interactive Tool parity is not.
- **VRAM-intensive Tool coordination:** implement the application-owned Sleep → resource grant/Tool execution/release → Wake coordinator, including failure, cancellation, and same-turn continuation. VRAM-intensive Tools remain unsupported until this exists and is accepted.

### Platform and security validation gaps

- Real memory and process-count enforcement through a writable delegated cgroup v2 subtree has not been demonstrated in the user's WSL environment. Fixture tests and controller discovery are not equivalent to actual kernel enforcement.
- CPU percentage/quota enforcement is not implemented. `RLIMIT_CPU` provides cumulative CPU time, not a scheduler quota.
- Windows plugin sandbox enforcement and protected process-bound credential delivery are not implemented. AppContainer, ACL, Job Object, and named-pipe approaches remain design direction.
- Broad cross-platform sandbox acceptance remains open.

The current production plugin runtime is Linux-only and fails closed when its required sandbox prerequisites are unavailable. There is no unrestricted fallback.

### Model/backend compatibility qualifications

The live native acceptance campaign applies to the tested llama.cpp/Qwen3-VL path and scenarios. Qwen Coder native Tool-call compatibility remains model-specific/open; the exact runtime-selected chat-template identity remains an evidence gap (E-006). Neither qualification should be misreported as a general application dispatch failure or as universal model support.

### Deferred work and parked investigations

Actionable next tasks and deferred priorities are tracked separately in [Toolbox Next Tasks](../TOOLBOX_NEXT_TASKS_TEMP.md).

The following are intentionally deferred or explicitly parked:

- Online package catalogue/download distribution, publisher identity verification, package signing/provenance, and update trust infrastructure.
- Agent-specific availability, permissions, settings, and approval review. A chat-created agent remains bounded by its parent chat.
- Capability-based matching across different Integration components beyond exact manifest v1 component references.
- General filesystem access beyond the initial workspace-restricted read-only Files capability.
- VRAM-intensive Tool execution before the application-owned resource coordinator is implemented and accepted.
- The historical plugin SIGKILL symptom is resolved: Bubblewrap launch ownership is held by the main application process, independent of WebSocket-bound thread lifetime. This was a process-lifecycle ownership defect, not an unexplained kernel/OOM kill.

## 11. Related documents

- [Toolbox Architecture](TOOLBOX_ARCHITECTURE.md)
- [Toolbox Design](TOOLBOX_DESIGN.md)
- [Worker-owned model-turn architecture](TOOLBOX_ARCHITECTURE.md#11-worker-owned-model-turn)
- [Main application architecture](../ARCHITECTURE.md)
- [Roadmap](../ROADMAP.md)
