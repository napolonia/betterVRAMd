# P6 Toolbox Implementation Slices

**Status:** Active working plan. This is a temporary execution checklist for resumed P6 work. It records the current slice, implementation decisions, validation evidence, and the remaining sequence. Permanent accepted behavior belongs in `docs/TOOLBOX/`; remove completed slice detail here only after reconciling the useful decisions and evidence.

**Working rules**
- Work on `napolonia/betterVRAMd`, branch `vmm-sleep-wake`.
- Implement one small, independently testable slice at a time.
- Inspect current code and permanent Toolbox docs before each change. Do not infer behavior from old slice notes.
- Preserve the existing Integration process isolation, provider lifecycle, Service endpoint injection, and authorized Tool-dispatch boundaries.
- Keep chat-specific Integration instance selection separate from chat-specific configuration-value overlays.
- Do not claim validation until the user supplies the local test results.
- After each accepted slice, update permanent Toolbox documentation and this checklist before moving on.

## Workstream A: Integration configuration experience

### Slice A1: Multiple Integration instance selection at runtime
<badge color="success">IMPLEMENTED · VALIDATED</badge>

**Goal**
Allow Tools whose Integration dependency declares `instances.cardinality: "multiple"` to resolve the correct configured Integration instance using the existing global selection and per-chat override model.

**Changes committed**
- Runtime cardinality validation now accepts `single` and `multiple`.
- The implicit `default` instance is created only for `single` cardinality. Multiple-cardinality Integrations must use configured instances and explicit selection when more than one eligible instance exists.
- Existing selection resolution is retained, including global selection and chat-specific override.
- Single-cardinality Integrations still reject more than one configured instance.
- Added API regression tests for missing selection with multiple instances, global selection plus chat override, and rejection of multiple instances for a single-cardinality Integration.

**Commits**
- `bf2b482a6c046341a7b6ba7f7407787fd2604249` runtime cardinality behavior.
- `8ab0b7bc9cd2a39c8ca82f79188683193d800d2b` initial regression tests.
- `21c1c19a9c72b308f25aff1132a90ed8202728c8` use the precise authorization exception in assertions.

**Validation**
- User-reported focused API/cardinality tests: **3 passed, 259 deselected in 6.01s**.
- User-reported Integration configuration suite: **49 passed in 0.80s**.
- A1 is validated. Proceed to Slice A2; do not reopen A1 unless a regression is found.

### Slice A2: Integration instance management API
<badge color="success">IMPLEMENTED · VALIDATED</badge>

**Changes committed**
- Added `GET /v1/plugins/integrations/instances` to list instances belonging to ready Integration components; optional `plugin_id` and `component_id` filters must be supplied together.
- Added `POST /v1/plugins/integrations/instances` to create an instance. The Integration type is derived from the installed manifest, never accepted from the caller.
- Added item `GET`, `PUT`, and `DELETE` routes at `/v1/plugins/integrations/instances/{plugin_id}/{component_id}/{instance_id}`.
- Identifiers are validated. Creation and update require an installed Integration component that is enabled and dependency-ready, with a valid manifest-declared type and `single` or `multiple` cardinality.
- Single-cardinality limits are checked in the API and enforced again atomically inside `IntegrationConfigStore.put_instance`, so concurrent creates cannot exceed the declared limit.
- PUT is a complete replacement of non-secret configuration plus enabled state. Existing credential bindings are preserved by the store.
- List/read/create/update responses expose non-secret instance configuration and validation state, but never credential-binding names or opaque credential references.
- Active-use leases block update and removal. Removal uses the existing store transaction, which prunes both global selections and chat-specific overrides that referenced the removed instance before committing.
- Added API coverage for create/list/read/update/delete, secret-binding redaction and preservation, global/chat selection cleanup, manifest cardinality, unknown/unavailable components, and active-use mutation rejection. Added a store regression for atomic cardinality enforcement.

**Commits**
- `0a79278d` expose Integration instance management API.
- `8c83a762` keep updates on PUT only.
- `1b7ceb1c` validate identifiers and manifest cardinality.
- `e274df67` enforce cardinality atomically in the store.
- `ea1f6152` test atomic cardinality enforcement.
- `ade5c0b8` reject unsupported list filters.
- `1e672bf8` map invalid configuration input to a client error.

**Focused validation command**
```bash
.venv/bin/python -m pytest \
    tests/test_api_server.py::test_integration_instance_api_create_inspect_update_and_remove \
    tests/test_api_server.py::test_integration_instance_api_enforces_manifest_cardinality_and_component_type \
    tests/test_api_server.py::test_integration_instance_api_rejects_unavailable_component_and_active_mutation \
    tests/test_plugin_integration_config.py::test_put_instance_enforces_component_cardinality_inside_store_transaction
```

**Validation**
- User-reported focused validation: **4 passed in 8.25s**.
- A2 is validated. Proceed to Slice A3; do not reopen A2 unless a regression is found.

### Slice A3: Toolbox Integration instance UI
<badge color="success">CLOSED · USER-VALIDATED</badge>

- Added a dedicated **Integrations** subview to the Toolbox navigation, separate from package lifecycle in Manage and global Tool preferences in Settings.
- The view discovers installed manifest-declared Integration components and requests their configured instances from the A2 API. Components that are not enabled/dependency-ready remain visible with the API's readiness error; connection creation is disabled until they are ready.
- Added named connection creation. The instance ID is the user-visible connection name and follows the API's identifier constraints.
- Configuration inputs are generated only from the Integration component's declared `config_schema`; no package-authored UI or code is loaded. Scalar fields, booleans, enums, numeric bounds, and JSON-valued structured fields are supported. The API remains authoritative for schema validation.
- Existing connections show enabled/disabled state, schema validity/migration state, validation issues, and their non-secret configuration. Each connection has an explicit Enable/Disable control that preserves its configuration.
- Single-cardinality Integrations cannot create a second instance; multiple-cardinality Integrations can create additional named instances.
- Connection rows place the connection name on the left and state/action controls together on the right. Enabled state uses green, disabled state neutral grey; Disable and Enable use restrained red and green treatments respectively, with responsive layout.
- WebUI regression coverage verifies navigation, component discovery, schema-driven fields, readiness/cardinality behavior, per-connection enablement, preserved configuration, and status/action styling.
- **User validation:** `node --check vramd/web/app.js` passed; `node --test tests/test_toolbox_navigation.js` passed **22/22**. Browser validation confirmed the single-cardinality SearXNG Integration exposes its existing `default` connection without an Add connection form; a test-only multiple-cardinality Integration accepted two independent named connections (`north-test` and `south-test`) with separate configuration; enabling/disabling a connection updated its state without losing configuration; and the final status/action layout was visually accepted.
- A3 is closed and user-validated. Field-level per-chat configuration-value overlays remain separate follow-up work.

### Slice A4: Global and per-chat Integration instance selection UI
<badge color="success">CLOSED · LIVE VALIDATED</badge>

- Toolbox → Integrations exposes a global default selector for every declared Tool → Integration dependency. Only enabled, schema-valid instances that do not require migration are offered. The selector distinguishes a saved global default from automatic selection, which is permitted only when exactly one eligible instance exists.
- Per-chat Integration instance selection lives in **Chat → Configure → Tools → Integrations**, not in the composer Tools picker. Each dependency has a full-width connection selector, shows the effective connection and its source, and offers **Use global default** when a chat override is active.
- Selection precedence remains chat override → global default → automatic only when exactly one eligible instance exists. Explicit invalid, disabled, stale, or ambiguous selections fail closed; the UI exposes unavailable/selection-required states rather than silently falling back.
- The composer Tools picker remains Tools-only. Integration connection controls are kept in Configure.
- Existing chats persist a changed override immediately. New-chat choices are held pending and applied to the conversation after its first message creates the conversation, before that first turn is dispatched. The UI wording is **“Choice saved for new chat”**.
- The API exposes `GET /v1/plugins/integrations/selections` to list dependencies, eligible connection metadata, global selection, and effective selection (optionally scoped by `conversation_id`); `POST` saves a global or chat selection; `DELETE` clears it and restores inheritance.
- API regression tests cover global defaults, chat overrides, reset-to-global, and rejection of disabled or undeclared instances. User ran `pytest tests/test_api_server.py -k integration_selection_api -q`: **2 passed, 265 deselected**. The complete JavaScript suite passed **183/183**, including the two A4 WebUI source-contract tests; the complete Python suite passed **2,917/2,917**. Both full suites were rerun after the final A4 test correction.
- **User live validation:** with one eligible connection, only that connection is offered; with both `north-test` and `south-test` enabled, both are offered. Selecting `north-test` sets the global default. New-chat selection of `south-test` is persisted when the first message is sent. Existing-chat selection of `south-test` persists and displays **Chat override**. The user also confirmed that **Use global default** clears the chat override, restores `north-test` as the effective connection, identifies the source as **Global default**, and persists after reopening/refreshing the chat.
- A4 is closed. A5 remains the separate field-level chat-specific configuration-value overlay slice.

### Slice A5: Chat-specific configuration-value overlays
<badge color="success">CLOSED · USER-VALIDATED</badge>

**Goal**
Implement field-level chat-specific configuration-value overlays for Integration instances, keeping them distinct from per-chat instance selection.

**Initial audit (2026-12-28)**
- Inspected `vramd/plugins/integration_config.py`, the Tool→Integration dispatch path in `vramd/api/server.py`, `vramd/plugins/managed_integration_process.py`, and the permanent Toolbox Architecture and Design documents.
- Existing Integration instance configuration is persisted per instance. Chat-specific instance selection is implemented, but chat-specific configuration-value overlays and their merge/persistence behavior are not.
- The dispatch path resolves and binds the selected instance and acquires its usage lease, but the Integration process-start boundary does not accept or pass an effective configuration object or conversation context.

**Runtime audit (2026-12-29)**
- Inspected `integration_launch.py`, `linux_integration_launcher.py`, `integration_process.py`, `managed_integration_process.py`, `sandbox_bootstrap.py`, `bubblewrap.py`, `credential_channel.py`, `unix_credential_channel.py`, the API process lifecycle/dispatch path, and the Integration launch/connection/dispatch tests.
- Non-secret Integration instance configuration is not passed to the Integration process. `start_integration_process(plugin_id, component_id)` receives neither instance identity nor effective configuration; the Integration bootstrap receives only Service endpoint environment.
- The private credential-channel implementation exists, including socket-pair transport, kernel peer authentication, instance-bound credential framing, and secure bundle cleanup. However, the Integration launch path does not create, pass, authenticate, or use that channel. The existing Plugin process launcher demonstrates a separate descriptor-passing/bootstrap pattern, but Integration does not use it.
- `IntegrationConnectionManager` currently keys connections and managed process lifecycle by `(plugin_id, component_id)`; it separately remembers one currently bound instance. Binding a different instance stops the previous component connection when its usage lease is clear, and fails while that instance is in use. This prevents independent concurrent use of different instances.
- Integration Service dependency references and managed process records are also currently keyed by component identity, so those lifecycle keys must be reviewed when process ownership becomes instance/configuration-scoped.
- Existing launch/dispatch tests cover component-scoped startup, selected-instance binding, lease handling, and stop behavior, but do not cover per-instance process isolation, effective configuration delivery, or end-to-end Integration credential delivery.

**Agreed runtime direction (2026-12-29)**
- User approved instance-scoped managed Integration processes and MCP connections, refined to support chat-specific effective configurations.
- The process/connection identity is **`(plugin_id, component_id, instance_id, effective_config_fingerprint)`**.
- A process receives one application-resolved effective non-secret configuration at startup. Its configuration is immutable for that process lifetime.
- Calls selecting the same Integration instance and resolving to the same effective configuration reuse the same process and MCP connection. Different effective configurations, including those produced by different chat overlays, use separate isolated processes and connections. Identical effective configurations may be shared across chats.
- The fingerprint must be derived deterministically from the canonical effective non-secret configuration. It is an internal process identity, not a credential identity. Do not include secret material or credential references in the fingerprint.
- Instance selection remains chat/global selection state. It chooses the Integration instance; it does not mutate a running process configuration.
- Credentials remain instance-owned and are delivered privately over the authenticated channel to the exact launched process. Never put secret values or credential references in ordinary configuration, chat records, browser state, environment variables, command-line arguments, logs or diagnostics.
- Service dependency consumer/reference identity must follow each managed Integration process lifetime so stopping one instance/configuration process does not release another process's Service references. Shared Service provider processes may continue to be reference-counted across consumers.
- Package update/removal must stop every process/configuration variant supplied by the affected plugin before mutation.

**Additional persistence/lifecycle audit (2026-12-29)**
- The existing `integrations.json` store is strict schema version 1, with top-level `instances`, `global_selections`, and `chat_overrides` collections. Adding overlay persistence requires an explicit compatible store-schema migration; simply adding a key would currently make the store reject the file.
- The existing store already validates JSON values, rejects secret-like keys, applies instance schema defaults at save time, and detects schema changes without silently rewriting saved configuration. Overlay resolution should reuse these boundaries and validate the fully merged effective configuration against the current schema.
- The conversation database owns conversation deletion, while Integration settings are persisted separately. The API's conversation DELETE path currently removes the conversation and attachments but has no Integration-overlay cleanup. A5 must define and test cleanup of overlays when a conversation is deleted, without coupling the two persistence files into a falsely atomic transaction.
- `IntegrationConnectionManager` currently has one connection per component and one bound instance per component. The refactor must change both maps and lifecycle callbacks to support multiple instance/configuration identities, not merely change the dictionary key.

**Service dependency activation correction (2026-12-29; live validated)**

- Browser validation after the selections-endpoint fix showed the SearXNG MCP Integration still blocked with `service_not_running`, and the Web Search Tool consequently reported `tool_not_ready`.
- Runtime tracing found a lifecycle deadlock: the component catalog requires a live Service endpoint before an Integration is dependency-ready; Tool dispatch requires that Integration to be ready before it can create the Integration process; and the Service was only started from that process's startup path.
- Package-level component activation now starts the committed Service dependencies for each declared Tool→Integration target, using the existing component-scoped Service consumer identity. It does **not** pre-start an Integration process; the selected instance/effective-configuration process remains lazy until authorized chat dispatch.
- Package stop first stops Integration processes, then releases the package-level Service references. Shared Service providers remain governed by the existing reference counting and active leases.
- The Service dependency helper now returns immediately when the Integration has no committed Service providers, avoiding unnecessary Linux Service runtime initialization for ordinary Integrations.
- Added API coverage proving package activation starts Service dependencies without connecting an Integration, and package stop releases the Service references after stopping the Integration connection.
- **Commits:** `0eca38f0` runtime lifecycle fix; `c78b7748` regression coverage; `f4e52fb0` clarify Auto-start lifecycle documentation.
- The first live startup attempt exposed a separate launcher-contract error: `ManagedServiceHost` called the Integration-only `.launch()` method, which correctly requires an instance-bound credential bundle. Managed Services do not have a selected Integration instance and must not borrow Integration credentials. Added a dedicated `.launch_service()` contract and Linux implementation that uses the same validated Bubblewrap command construction and sandbox policy, but starts without an Integration credential bundle. The ordinary Integration `.launch()` path remains unchanged and continues to require resolved instance-bound credentials.
- Added regression coverage proving ManagedServiceHost uses the Service-specific launch method, Service launch supplies no Integration credentials, and Integration launch still rejects a missing instance-bound credential bundle.
- **Commits:** `9c0a138b` separate Managed Service launch contract; `17818490` credential-independent Linux Service launcher; `7f752f76` Managed Service host regression test; `b502f91b` Linux launcher and Integration credential-boundary tests; `b6eff8d2` documentation update.
- **User live validation (2026-12-29):** after restarting the app, Toolbox → Integrations reported **2 Integration components ready** and **3 configured connections**. The SearXNG MCP Integration showed **Ready**, with its enabled `default` connection. In Chat → Configure, Web Search showed the SearXNG Integration and automatic selection of that sole eligible connection. The user then asked for the latest Python version; the model dispatched Web Search, received the SearXNG results, and incorporated the returned content into its reply. The final factual answer was imperfect, which the user attributed to the small ~500 MB model, not to the Tool/Integration path. This is successful end-to-end live validation of Service readiness, Integration connection resolution, authorized Tool dispatch, result receipt, and result inclusion in the assistant message.
- The live result confirms the intended lifecycle boundary: package activation starts the committed SearXNG Service dependency; the selected MCP Integration process remains lazy until authorized Tool dispatch. **The Service dependency activation correction is live-validated.** The broader A5 chat-specific configuration-overlay work remains a separate scope and is not closed by this validation.

**Tool Auto-start now starts the selected Integration (2026-12-29; implementation in progress)**

- The previous lazy Integration lifecycle did not satisfy the agreed meaning of Tool Auto-start: a Tool must not be reported running while its selected Integration process is still stopped.
- `start_plugin_components` now starts Service dependencies first, resolves each selected Tool's global Integration connection, resolves its effective configuration, and connects/initializes the managed Integration before reporting success.
- Application Auto-start passes only Tool component IDs whose per-Tool Auto-start preference is enabled and whose global Tool availability is on. A missing, disabled, ambiguous, or invalid connection fails only that Tool startup and triggers rollback of resources created for that attempt; other opted-in Tools and packages continue starting.
- **Startup-order correction:** the first implementation attached Auto-start to Manager startup, which runs before the API has recovered and bootstrapped the Installation Manager dependency graph. Service dependencies therefore could not be resolved at the point Auto-start ran. Auto-start now runs during API startup, after operation recovery, dependency-graph bootstrap, and committed-removal recovery, but before the API begins serving requests. A regression test asserts this ordering.
- **Second startup-path defect found from live browser evidence:** `start_plugin_components()` returned immediately to `plugin_runtime_service.start()` whenever the package manifest declared a top-level `runtime`. Web Search declares such a package runtime, so the Service/Integration component activation code was bypassed entirely. The lifecycle now starts committed Service dependencies, connects the globally selected Integration instance, and only then starts the package runtime. Package stop performs the reverse ownership cleanup. A regression test covers the runtime-backed package path and asserts Service → Integration → Tool runtime ordering.
- **Third startup-path defect:** Auto-start was invoked during `_start_locked()` before the HTTP listener and queue workers were started. The same lifecycle works from the Manage Start button after the application is live, but startup-time Service/Integration/package activation could run too early. Auto-start now runs after the listener and workers are live. A regression test asserts the listener thread is alive when Auto-start is invoked.
- **Fourth startup-path defect, confirmed by the user's 20:54:26 startup log:** Auto-start read global Tool availability directly from `ToolAvailabilityStore.get_global()` using its default installation identity. The normal Tool availability service resolves the actual installed package identity, so globally enabled Tools installed under a non-default identity were incorrectly treated as disabled during Auto-start. Auto-start now obtains `global_enabled` through `plugin_tool_availability.review()`, which uses the canonical installation identity. Per-Tool logs now report both the Auto-start preference and resolved global availability. The API regression fixture verifies that Auto-start uses the availability service rather than the store's default-identity lookup. Commits: `f700285` and `5309f3e`.
- Package-level manual Start still starts the declared Tool Integration chains. Chat-specific overrides remain distinct and are started against their own instance/configuration when the chat activates the Tool. Saved chats pass their persisted override; New Chat passes its pending Integration selection to the start request, so a chat-specific selection can make a Tool selectable even when no global default exists.
- **User confirmation (2026-12-29):** after the installation-aware Auto-start correction, the user confirmed Auto-start is now working as intended. The exact policy semantics for Auto-start when an Integration connection is disabled are explicitly deferred for a later discussion; do not expand B1 to redesign that behavior.
- Added API tests for successful eager Integration connection, selected instance/config delivery, no-selection failure and Service rollback, plus Auto-start's per-Tool scope.
- Startup verifies that the connected MCP server actually exposes each declared Tool operation. Newly created connections are tracked atomically so a later startup failure rolls back only sessions created by that attempt; already-running sessions and package Service references are preserved. Failure detail is included in the plugin runtime snapshot for Toolbox Manage.
- **Key commits:** `88a8e2e2` eager Integration lifecycle; `f4163583` atomic connection creation status; `bdaba111` per-Tool Auto-start failure isolation; `61fc4004` pending chat selection resolution; `57f5f0ba` New Chat selected-instance startup; `493f9e4c` New Chat eligibility; `c83c5419` architecture documentation. Regression tests and API/UI refinements are in the subsequent commits on `vmm-sleep-wake`.
- **Validation pending:** user-run focused API/runtime tests and live restart/Auto-start verification. The earlier lazy-start live validation documents the previous behavior and is superseded by this change.

**Remaining design and implementation work**
- Overlay persistence identity is confirmed as `(chat_id, IntegrationInstanceRef)`, not Tool identity. The store layer now implements this identity.
- The chat-overlay API shape and per-chat Configure editor are implemented. The editor is shown beside the selected Integration in Configure → Tools → Integrations; it displays inherited versus overridden top-level fields, saves sparse recursive differences, and supports per-field and full-overlay reset.
- Integrate conversation deletion with the store's overlay cleanup operation, including explicit handling of cleanup failure after the conversation record has been deleted.
- **Agreed merge behavior:** recursively merge nested JSON objects. At each level, absent overlay keys inherit from the base; when both base and overlay values are objects, merge recursively. Arrays and scalar values replace the inherited value entirely. Explicit `null` is a scalar override. Clearing an override is a separate operation that removes the overlay key and restores inheritance.
- Validate the fully resolved configuration against the current Integration schema before it can be used to start or reuse a process.
- Switching selected instances activates that instance's own overlay; values must never transfer between instances. Removing an instance must remove or invalidate overlays that refer to it. Global/base instance configuration must never be mutated by chat edits.
- **Agreed by user (2026-12-29): recursively merge nested objects.** At each object level, keys absent from the overlay inherit from the base; keys present in the overlay are resolved recursively when both values are objects. Arrays and scalar values replace the inherited value as a whole. An explicit `null` is a scalar override, not an instruction to inherit. The API/UI must provide a distinct way to clear an override and restore inheritance.
- Credentials and credential references remain outside overlays. Credential bindings are resolved from the selected Integration instance and delivered through the private process-bound channel.

**Provisional implementation sequence**
1. Define overlay storage and merge semantics, including nested objects, deletion/reset behavior, schema-invalid overlays, and instance removal.
2. Add store-level effective-configuration resolution and deterministic fingerprinting, with focused persistence and isolation tests.
3. Thread the resolved instance, effective configuration and fingerprint through the Integration launch boundary; add authenticated private credential-channel delivery to the exact process.
4. Refactor managed process, MCP connection, active-use lease and Service consumer identities to support concurrent instance/configuration variants.
5. Update Tool dispatch to select/reuse the matching process and add lifecycle coverage for concurrent calls, configuration changes and package update/removal.
6. Add API and Configure UI for editing and resetting chat-specific fields, followed by end-to-end tests.

**Implementation checkpoint (2026-12-29)**
- Added Integration configuration store schema v2 with a backward-compatible read path for schema-v1 files. A v1 file is normalized in memory with an empty overlay collection and is not rewritten until a successful ordinary store mutation writes the v2 shape.
- Added sparse overlay persistence keyed by `(chat_id, IntegrationInstanceRef)`. Tool identity is deliberately not part of the overlay key because configuration belongs to the selected Integration instance.
- Added recursive effective-configuration resolution: nested objects merge recursively; arrays and scalar values replace; explicit null remains an override.
- Added full merged-configuration validation against the current Integration schema before an overlay is stored or effective configuration is returned.
- Added deterministic SHA-256 effective-configuration fingerprinting using canonical JSON (sorted keys, compact separators, UTF-8). Secret material and credential references are not inputs.
- Added whole-overlay reset and object-key path reset. Removing an Integration instance also removes overlays referencing it. Conversation DELETE now invokes the store cleanup operation after the conversation database deletion. Because the conversation DB and Integration store are separate persistence systems, cleanup failure is logged and does not turn an already-committed conversation deletion into an API failure; this can leave harmless orphan overlay data requiring later reconciliation.
- Added a 4,096-overlay store limit and retained existing atomic-write, private-permission and symlink protections.
- Added focused tests for recursive merge, array/scalar/null replacement, chat and instance isolation, persistence, canonical fingerprints, path reset/inheritance, schema validation, instance/conversation cleanup, and non-destructive v1 migration.
- Not yet runtime-integrated: Tool dispatch does not yet resolve and pass effective configuration into an instance/configuration-scoped Integration process. Process launch, authenticated credential-channel delivery, connection-manager identity and Service consumer identity remain subsequent A5 steps.
- Local validation update: `tests/test_plugin_integration_config.py` passed 43 tests. The combined Integration-config/API-server run reported 310 passed and two failures caused by the new API tests omitting `FakeManager.attachment_store`; after correcting the fixture, both affected tests passed (2 passed, 267 deselected). Together these results account for 312 passing tests.
- Runtime identity audit: `IntegrationConnectionManager` currently stores one connection and one selected instance binding per `(plugin_id, component_id)`. `bind_instance` actively stops the previous instance connection, so concurrent instances cannot coexist. Its lifecycle callbacks currently accept only plugin/component IDs.
- API managed-process state is also keyed by the two-part consumer string `plugin_id/component_id`. `start_integration_process` and `stop_integration_process` accept only those two IDs, and process startup currently receives neither instance identity nor effective configuration/fingerprint.
- Service dependency ownership and lease lookup also use the same component-scoped consumer ID. `ManagedServiceRuntime` validates exactly two consumer path segments, while provider processes themselves are shared and reference-counted across consumers. A5 must extend consumer identity to the managed process identity while preserving shared provider reference counting.
- Package mutation currently stops Integration connections first and then managed processes by plugin prefix. The stop-all path walks managed hosts directly. Both paths must enumerate every instance/configuration variant and release each matching Service consumer exactly once.
- Dispatch currently binds the selected instance, acquires an instance usage lease, then calls the component-scoped connection manager. The next runtime change must resolve effective config and fingerprint before connection lookup, pass the immutable config into launch, and hold the instance lease across the exact matching process invocation.
- Runtime identity refactor is now implemented through the manager and API launch path. `IntegrationConnectionManager` stores sessions by `(plugin_id, component_id, instance_id, effective_config_fingerprint)`; the selected instance no longer evicts another instance's connection, and distinct configuration fingerprints coexist independently.
- The manager canonicalizes effective non-secret JSON and computes SHA-256 itself, checking any supplied fingerprint against the values. Repeated calls with the same instance and configuration reuse the connection; different instances or effective configurations receive separate processes.
- Tool dispatch now resolves the chat/instance effective configuration and its fingerprint before connection lookup. The immutable effective configuration is passed through the process-start callback and exposed to the Integration process as `BETTER_VRAMD_INTEGRATION_CONFIG` in its sandboxed environment.
- Managed Integration process records and Service consumer references now use the same instance/configuration identity. `ManagedServiceRuntime` accepts the extended consumer key while continuing to share a provider process across all consumers through its existing reference counting.
- Package update/removal, component stop, shutdown and runtime snapshot paths were adjusted to handle all instance/configuration variants. The per-instance usage lease still blocks stopping a process while its Integration instance is in use.
- Added focused coverage for simultaneous instances/configurations, same-identity connection reuse, configuration delivery to the launch environment, and shared Service providers across multiple instance/configuration consumers.
- Focused validation completed locally by the user: `tests/test_plugin_integration_connections.py`, `tests/test_plugin_managed_service_runtime.py`, and selected Integration launch/dispatch tests passed (7 passed, 277 deselected). A prior single failure in component-wide stop error propagation was fixed by preserving the original `IntegrationConnectionError`; rerun passed.
- Credential-channel follow-up audit confirms the reusable primitives are already present: `create_unix_credential_channel`, kernel `SCM_CREDENTIALS` peer authentication, bounded binary frame encode/decode, one-shot frame delivery, and `ResolvedIntegrationCredentials` secure cleanup. The Unix transport also has a bounded plugin-side frame receiver.
- The Integration launch path still has no credential-channel creation, inherited child descriptor, peer handshake, or frame receive. `build_integration_sandbox_bootstrap_argv` currently applies Landlock/seccomp without the credential bootstrap used by Plugin processes; `LinuxBubblewrapIntegrationLauncher` currently returns only a plain `IntegrationProcess`.
- The existing Plugin launcher provides a proven host-side sequence to adapt: create socketpair and status pipe, pass child descriptor through `pass_fds`, await Bubblewrap startup status, authenticate the actual bootstrap PID using kernel peer credentials, then deliver a wipeable frame. Integration process identity must use the authenticated sandbox PID, not the outer Bubblewrap PID.
- Integration's trusted bootstrap currently resets `sys.path` to the package/provider dependency roots before running the entrypoint. There is no existing package-facing API for reading resolved Integration credentials. A5 must define this contract before wiring delivery; secrets must remain process memory only and never be added to environment, argv, files, MCP messages, or logs.
- The API has a lazy `plugin_credential_store` backed by the native credential store and `IntegrationConfigStore.resolve_credentials(catalog, instance_ref, credential_store)` already returns an instance-bound bundle holding a usage lease. The launch path must resolve the catalog and store, deliver the bundle to the authenticated process, and close it on every failure path.
- Credential binding changes must invalidate/restart all process variants for the affected Integration instance. Credential refs/material must remain excluded from the effective-config fingerprint; instance-scoped process reuse is safe only while the instance's credential bindings remain unchanged.
- The Integration entrypoint credential contract is now defined: the trusted bootstrap passes a reserved `__bettervramd_credentials__` mapping into `runpy.run_path` globals. Values are bytes keyed by declared credential name. Package code may read the mapping at module startup; secrets remain in process memory and are not added to environment variables, arguments, files, MCP messages, or logs.
- The Integration Bubblewrap builder now accepts the private credential descriptor and status descriptor and validates that they match the trusted bootstrap arguments. The Integration launcher uses the existing transactional Linux launcher primitive to create the Unix socket pair, pass only the child endpoint, await Bubblewrap startup status, and authenticate the actual bootstrap sender using kernel peer credentials.
- The trusted Integration bootstrap announces itself, receives one bounded binary frame, and validates plugin, component, and instance identity before exposing credential bytes to the entrypoint. The host delivers the resolved instance-bound bundle only after authentication; buffers and the short-lived credential bundle are cleared on success and failure. The one-shot authenticated credential channel closes immediately after delivery; the Bubblewrap status descriptor remains owned by the Integration process handle until it exits and is closed.
- `BetterVRAMdAPI.start_integration_process` resolves credentials from the native credential store for the exact selected instance and passes the bundle through `ManagedIntegrationProcessHost` to the Linux launcher. Empty bindings are also delivered as an empty instance-bound frame, so Integration startup always follows the same authenticated handshake.
- Component-package activation no longer attempts to pre-connect an Integration without a Tool/chat selection. It marks the package ready; the first authorized Tool dispatch lazily starts the selected instance/effective-config process. This avoids an invalid component-only startup path and supports chat-specific overlays.
- Added focused tests for component/instance frame-recipient validation, API credential resolution/handoff, bootstrap contract, and real Bubblewrap smoke delivery of a secret to `__bettervramd_credentials__` when Linux sandbox prerequisites are available.
- Local validation update (2026-12-29): the user ran the credential/process lifecycle group with **55 passed**, and the focused API launch/lazy activation group with **3 passed**. The authenticated Integration credential handoff and lazy activation tests are green.
- Added `GET`, `PUT`, and `DELETE` chat-overlay API operations under `/v1/plugins/integrations/instances/{plugin_id}/{component_id}/{instance_id}/config-overlay`. GET returns base, sparse overlay, effective config and fingerprint; PUT replaces the sparse overlay; DELETE clears the full overlay or a selected object-key path. All operations require an existing `conversation_id`, and the API never returns credential bindings or secret values.
- Added an API regression test for recursive effective values, per-chat isolation, nested path reset/inheritance, full reset, missing-chat handling, and credential non-disclosure. Local execution remains pending.
- Chat Configure UI implementation: the overlay GET response includes the Integration's declared `config_schema`; `app.js` renders the editor only for a saved chat with a selected Integration instance, uses the existing schema-driven field builder, saves only differences from the instance base config, and provides per-field/full reset actions. `style.css` adds the editor layout. Added a Node regression test in `tests/test_webui_chat_interactions.js`; local Node execution and browser/live validation remain pending.
- Added a dispatch regression test proving that chat-specific overlays are resolved before connection lookup, distinct chat configurations produce distinct fingerprints, repeated identical effective configuration produces the same fingerprint, and the persisted instance base configuration remains unchanged. Existing connection-manager coverage separately verifies concurrent isolated processes for distinct instance/configuration identities and reuse for identical identities.
- User-reported focused validation (2026-12-29): Integration configuration/dispatch/connection and related API tests passed **61/61**. The WebUI chat-interaction suite passed **88/88** after correcting its `config_schema` source-contract assertion in commit `8a7e9e9d`.
- User browser validation confirmed the per-chat editor appears in a saved chat after selecting an Integration instance, shows inherited values, saves chat-specific values, and supports resetting overrides. The user confirmed the editor is intentionally absent before the conversation exists.
- Added a combined mock regression in `tests/test_plugin_integration_dispatch.py` that runs `_invoke_declared_tool_action` through the real `IntegrationConnectionManager` with a mock process/connection. It asserts chat A and chat B launch distinct effective-config identities, repeated chat A dispatch reuses its connection, each call receives the correct chat-specific endpoint, leases are released, and the saved instance base configuration is unchanged. **Commits:** `5c530046`, `5044418f`, and `292904b` (normalized Tool argument expectations).
- User-reported focused execution of `.venv/bin/python -m pytest -q tests/test_plugin_integration_dispatch.py::test_chat_overlay_dispatch_uses_isolated_connection_identities`: **1 passed in 0.74s**. A5's combined dispatch/connection-manager mock regression is validated.
- A live model Tool invocation is not required for A5 acceptance. Browser validation covered the editor's inherited values, save, reset, and saved-chat-only availability. Credential-binding mutation still has no API route; before introducing one, define process invalidation for every running variant of the affected Integration instance so no process continues with stale credentials. This remains a separate follow-up, not an A5 requirement.

### Slice A6: Generic built-in and direct HTTP/API Integration adapter options
<badge color="success">CLOSED · USER-VALIDATED</badge>

**Scope decision**
- There are currently no product Tools that need a built-in or direct HTTP/API Integration. A6 must therefore establish generic, reusable adapter options that future Tools can depend on; it must not invent a provider-specific integration or a demo/model-facing Tool just to exercise them.
- Both strategies must be represented as first-class Integration adapter types alongside the existing native MCP STDIO strategy. They must be discoverable and usable when defining/configuring Integration components and instances, even before a Tool consumes them.
- "Generic" means a stable application-owned adapter contract and registration/selection mechanism, not an unrestricted arbitrary-URL HTTP request Tool and not a fake adapter that reports successful operations without doing work.
- The direct HTTP/API adapter must remain capability-bound: a future Tool's declared action contract and application policy will determine which operation can be invoked. Do not expose arbitrary methods, URLs, headers, or request bodies to the model by default. Define SSRF/network-target restrictions before implementing request execution.
- The built-in adapter is an application-maintained extension point for future application-owned capabilities. Do not add a placeholder action or claim it performs a capability until a real built-in operation is defined.

**Implementation**
- [x] Add the protocol-neutral `IntegrationAdapter` invocation contract and application-owned `IntegrationAdapterRegistry`, keyed by manifest `adapter_type`.
- [x] Register `builtin` and `http.api` as discoverable, application-hosted adapter choices without executable handlers. Register `mcp.stdio` through a wrapper around the existing `IntegrationConnectionManager` as a managed-process adapter; preserve the MCP connection/session lifecycle.
- [x] Add `adapter_type` to validated Integration manifests and the component catalogue. Keep `integration_type` as the capability identity, independent of transport selection.
- [x] Surface the declared adapter type in Integration instance and Tool-selection API data, and show it in Toolbox Integration settings so generic adapter choices remain visible while configuring instances.
- API regression validation (user-reported, 2026-12-29): `tests/test_plugin_integrations.py tests/test_plugin_integration_adapters.py tests/test_api_server.py -k integration` passed **35/35** after fixing the instance-inspection and chat-overlay handler variable scopes.
- [x] Preserve legacy manifests by normalizing a missing `adapter_type` to `mcp.stdio`. Declare the Web Search adapter explicitly.
- [x] Route Tool dispatch through the registry. An adapter type without an executable handler fails closed with `integration_adapter_unavailable`; there is no placeholder success path.
- [x] Keep adapter selection separate from Integration component identity, configured instance identity, and provider implementation details. Preserve effective-config fingerprints, chat overlays, instance leases, credential delivery, and MCP shutdown behavior.
- [x] Allow generic adapter instances to be configured without a consuming Tool; creating an unused instance does not start a process or make a network request.
- Deferred by design: define a bounded non-MCP action mapping only when a real Tool needs a built-in or HTTP/API Integration.
- Deferred by design: define and enforce SSRF/network-target restrictions before adding direct HTTP/API request execution. Never expose arbitrary methods, URLs, headers, or request bodies to the model.
- Deferred by design: add actual built-in operations only when an application-owned capability is defined. Do not add placeholder actions.

**Tests and acceptance**
- [x] Add adapter registry/interface tests for built-in, direct HTTP/API, and MCP STDIO registrations and resolution.
- [x] Add manifest, component-catalogue, and Integration instance-configuration coverage for generic adapter types without a consuming Tool.
- [x] Verify that unbound HTTP/API dispatch fails closed and cannot invoke the existing MCP connection manager.
- [x] User-reported focused manifest, component-catalogue, adapter, instance-configuration, dispatch, MCP connection, Managed Service, Web Search, and credential-channel regressions: **257 passed in 2.38s** (2026-12-29).
- [x] User-reported Integration launch/lifecycle regression: `tests/test_plugin_integration_launch.py` passed **17/17** (2026-12-29). Credential-channel and Managed Service lifecycle regressions are included in the 257-test focused run above.
- HTTP execution and end-to-end non-MCP Tool dispatch tests remain deferred until a concrete Tool action contract is introduced.

## Workstream B: Tool capability and policy UX

### Slice B1: Dependency and effective-policy explanation
<badge>CLOSED</badge>

**Scope and boundaries**
- Provide read-only explanations in Toolbox Manage and Settings. Do not add policy-editing controls or persistence here; persistent global defaults and per-plugin overrides belong to B2.
- Keep these independent states visible: global Tool enablement, declared dependency readiness, required Integration instance selection, package Tool-runtime readiness, per-chat Tool activation, and effective eligibility.
- Dependency explanations must identify the actual blocked component/Service or unresolved Integration selection where possible. Do not call a Tool available merely because its global switch is on.
- Explain the current application-owned restrictive sandbox baseline and its actual enforcement state. Distinguish package-level Tool runtime policy from the separate Integration and Managed Service process policies.
- A policy may be described as enforced only for a successfully running process whose launcher applied it. When stopped, describe it as the policy that will be applied on launch; when runtime/platform prerequisites are unavailable, state that it is not currently enforced.
- Do not claim memory/process-count enforcement where no delegated cgroup is configured, or describe CPU time as a CPU quota.

**Implementation**
- [x] Add authoritative component dependency/Integration selection diagnostics and separate chat-selection eligibility from effective execution readiness in the Tool inventory API.
- [x] Surface component dependency readiness and blocker chains in Toolbox Manage.
- [x] Surface global enablement, dependency/selection blockers, package runtime readiness and effective execution eligibility in Toolbox Settings. Keep the global preference independently editable while blocked.
- [x] Explain the read-only package-runtime sandbox policy and distinguish active enforcement, next-launch policy, unavailable runtime, and separate Integration/Managed Service policies.
- [x] Add focused API, Tool-availability and WebUI regression tests. User-reported local validation (2026-12-29): `tests/test_api_server.py`, `tests/test_plugin_tool_availability.py`, and `tests/test_plugin_integration_config.py` passed **345/345**; `tests/test_toolbox_navigation.js` passed **26/26**; `node --check vramd/web/app.js` passed.
- **User live validation (2026-12-29):** with the SearXNG `default` Integration connection disabled while its Service remained running, Web Search stayed **Eligible for chat selection**; component dependencies remained **ready**; global Integration selection became **unavailable**; execution readiness became **blocked**; dependency details identified `SearXNG MCP Integration: ready · connection unavailable` and `SearXNG Engine Service: ready`; the UI explained that an enabled, valid Integration connection must be created or enabled. This confirms unresolved Integration selection is kept separate from chat-selection eligibility and Service dependency readiness.
- **Follow-up live validation (2026-12-29):** stopping `web.search` correctly exposed the full blocked chain: Web Search → SearXNG MCP Integration → SearXNG Engine Service (`service_not_running`). It also exposed a selection dead end: the chat switch was disabled even though explicitly starting Web Search starts its required Service dependencies. Added a distinct `activation_ready` state: a Tool remains execution-blocked while its Service is stopped, but can be selected when every blocker is a stopped Service that package activation can start. Missing dependencies, cycles, disabled components and other blockers remain ineligible. The existing confirmation/start flow is reused; Integration processes remain lazy. Focused API, availability and WebUI tests were updated, pending user-run validation.
- **Sandbox disclosure follow-up (2026-12-29):** the user identified that Integration/Service packages only showed one generic paragraph, unlike package-level Tool runtimes which had a collapsible policy disclosure. Toolbox Manage now renders a separate **Sandbox permissions** disclosure under every Integration and Managed Service component. Integration details show read-only package/provider mounts, allowlisted configuration and conditional Service endpoint environment, conditional network access, denied child-process execution, and the explicit limitation that the current component inventory does not expose live Integration process state. Service details show read-only package/runtime/source, private writable data/configuration, network grant, denied child-process execution, and only claim enforcement when the Service's live endpoint readiness check succeeds. Both disclose the absence of configured resource limits. Focused navigation source-contract coverage updated; browser and local test validation pending.
- **Integration-selection eligibility correction (2026-12-29):** User clarified that a globally enabled Tool must not be selectable or model-visible without an enabled Integration connection to execute against. Fixed the effective chat-selection calculation to require a resolved Integration selection, except for the explicitly activatable `blocked` state where an enabled connection exists but its Service dependency is stopped. The resolver now reports `unavailable` when no enabled connection candidate exists, even if the Service dependency is also blocked; a stopped Service must not make a disabled/missing connection appear startable. Chat selector counts, checkbox eligibility, and start confirmation now use the same effective eligibility field. Updated availability, resolver, and WebUI source-contract tests. Local validation pending.
- **Full-suite validation (2026-12-29):** user-reported `.venv/bin/python -m pytest` passed **2,961/2,961** in 834.70s, and `node --test tests/*.js` passed **186/186** in 1.39s. This validates the current local Python and JavaScript test suites, including the B1 API, availability, and WebUI regression coverage. Browser review of the latest eligibility and actionable-explanation corrections remains the final B1 acceptance step.
- **Actionable dependency explanations (2026-12-29):** Manage and Settings now translate missing dependencies, dependency cycles, stopped Services, excessive dependency depth, unavailable component inventory, and missing Tool components into explicit next-step guidance rather than exposing only internal status/error identifiers. Manage traverses the actual nested component `dependencies` payload as well as Tool-inventory `blockers`; Settings continues to show the full dependency chain. Existing API tests already cover missing and cyclic graph cases; WebUI source-contract tests assert the actionable copy. Local validation and browser review remain pending.
**User live validation (2026-12-29):** Toolbox Manage now displays independent disclosures under Mock Integration, SearXNG MCP Integration, and SearXNG Engine Service. The Mock Integration correctly reports network denied because it has no Managed Service endpoint dependency; SearXNG MCP Integration reports network granted and its endpoint map allowlisted because it depends on the SearXNG Service. Both Integration disclosures state that the component inventory cannot confirm whether the lazy process is alive, and neither claims active enforcement. The running SearXNG Service reports enforcement only after sandboxed launch and live endpoint readiness; its filesystem grants and network/child-process policy are visible. All three report no configured resource limits. User also reran `tests/test_toolbox_navigation.js` (**26/26 passed**) and `node --check vramd/web/app.js` successfully. The component-level sandbox disclosure change is locally and browser validated.

**User browser acceptance (2026-12-29):** the user had already completed the requested Manage/Settings browser review; this validation was missing from the checklist, not outstanding.
- Manage sandbox disclosures were checked live: the Mock Test Tool while stopped reports **Not active now**; the SearXNG MCP Integration is lazy/inactive and makes no active-enforcement claim; the running SearXNG Engine Service reports enforcement active only after successful sandboxed launch and readiness verification. Tool, Integration, and Service permissions are visibly distinct, and the UI does not claim resource caps that are not configured.
- Settings healthy-state review: Web Search showed **eligible**, global enablement on, dependencies ready, Integration selection resolved, runtime not required for selection, and execution ready.
- The observed disabled `default` Integration connection/chat-visibility behavior was discussed and explicitly accepted as working as intended for now. Its semantics are deferred; do not reopen or change that behavior unless the user asks.
- The user also confirmed the earlier Manage/Settings dependency-chain, blocker, stopped/running enforcement, and selection-versus-execution distinctions in the live browser. Together with the focused tests and full-suite result above, B1 browser acceptance is complete.

**Acceptance**
- [x] Global enablement, chat activation, dependency readiness, Integration selection and runtime readiness remain independent; none silently overrides another.
- [x] Missing, cyclic, blocked Service and unresolved Integration-selection cases have actionable explanations.
- [x] Unsupported/unavailable runtime and stopped runtime states never claim active enforcement.
- [x] User validates the Manage/Settings presentation in the browser.

### Slice B2: Persistent global sandbox defaults and per-plugin overrides
<badge color="success">CLOSED · USER VALIDATED</badge>

**Agreed scope**
- The persistent policy system applies to package-level plugin runtimes only. Integration and Managed Service processes retain their existing independent policies and launch paths.
- Resolution order is fixed application baseline → global defaults → explicit per-plugin override. Omitted per-plugin fields inherit the global default.
- Filesystem roots remain application-resolved and fixed: installed package read-only, private plugin data read/write, and private plugin workspace read/write. This slice does not permit custom filesystem roots.
- User-configurable controls cover network, child-process execution, environment-variable allowlists, open-file limits and cumulative CPU-time limits. CPU seconds are not a CPU quota.
- System information, device access, clipboard and desktop automation remain denied/unsupported. Memory and process-count caps still require a configured delegated cgroup v2 root and are not exposed in the Settings UI.
- Changes apply on the next package-runtime start; they do not alter an already-running process. Runtime remains disabled by default and launch continues to fail closed.

**Implementation**
- Added SandboxPolicyStore, separate from plugin-authored configuration, with strict schema validation, private directory/file permissions, atomic replacement, duplicate-key rejection, symlink/special-file refusal, and fail-closed handling of corrupt state.
- Wired global and per-plugin policy resolution into PluginRuntimeService using the requested plugin identity.
- Added GET/PUT /v1/plugins/sandbox-policy, PUT /v1/plugins/{plugin_id}/sandbox-policy, and DELETE /v1/plugins/{plugin_id}/sandbox-policy.
- Added Toolbox → Settings controls for global defaults, per-plugin inheritance/overrides, reset-to-global, and an effective-policy summary.
- Updated permanent Toolbox Architecture documentation with the policy scope and current enforcement boundaries.

**Implementation commits**
- f004c8d3 persistent sandbox policy store.
- 22124744, 90cbb128 runtime policy wiring and plugin-identity binding.
- cd417f86 policy settings API.
- 29215b9c, 8d074bd2, f1cc5259, d9785fa7 Settings UI and styling.
- feddc390, c707a512, 7c884600, 0905b652, f63f01cb, 6182e2d3, c53f9d6f, be539ee8 persistence, runtime, API and UI regression coverage.
- 987ea923, 3041dfc5, c5449f7b, 7eb8ff07, ea6f5938, d9c9a58a follow-up UI resilience, inherited-limit preservation, and policy validation fixes.
- d8cb5fc3, ca08d92e, ca997f76, bf172337, 3dd97923, 3b9fb536, 495ffc99, 138c8ff6, 34cb6500, 9668c9e5, 64920072 final inheritance, wording, effective-source, determinism and test cleanup refinements.
- 1bacb29b, 5d82dbae, dc10c3ed, 3a729657, af337861 clarify trusted-runtime read-only baseline and denied host paths.
- c1faf26e, fbc3fbba permanent architecture documentation.

**Focused validation commands**
```bash
.venv/bin/python -m pytest \
    tests/test_plugin_sandbox_policy.py \
    tests/test_plugin_sandbox_policy_store.py \
    tests/test_plugin_runtime_service.py \
    tests/test_api_server.py -k 'sandbox_policy or plugin_runtime'
node --check vramd/web/app.js
node --test tests/test_toolbox_navigation.js
```

**Validation completed**
- [x] Focused Python sandbox-policy/runtime/API selection: **71 passed, 270 deselected**.
- [x] `node --check vramd/web/app.js` passed.
- [x] `node --test tests/test_toolbox_navigation.js`: **26 passed, 0 failed**.
- [x] Full JavaScript suite: **186 passed, 0 failed**.
- [x] Full Python suite: **2,983 passed, 0 failed** in 27m 29s.
- [x] User ran the full Python suite after focused fixes: **2,983 passed, 0 failed**.
- [x] User ran the full JavaScript suite after focused fixes: **186 passed, 0 failed**.
- [x] Browser validation confirmed global settings persist after refresh/restart and plugin overrides persist independently.
- [x] Browser validation confirmed inheritance and reset-to-global behavior, with the effective-policy summary reflecting fixed baseline → global defaults → per-plugin override precedence.
- [x] User confirmed the Settings wording and layout, including package-runtime scope, the fixed filesystem baseline, unsupported capabilities, and conditional cgroup v2 controls.
- [x] User browser-validated the Plugin runtime sandbox Settings submenu collapse/expand behavior.
- [x] The lifecycle regression test passed three consecutive isolated runs after excluding unrelated startup/recovery work from its timing window.

## Workstream C: Operations and CLI parity

### Slice C1: Operation cancellation and Force Quit
<badge color="success">IMPLEMENTED · CLOSED · USER-ACCEPTED</badge>

**Scope and ownership**
- Controls target one durable Tool operation, identified by its application-generated `tool_event_id`. They do not cancel the entire inference request or logical Worker turn.
- The API/orchestration layer owns operation registration, identity checks, event transitions and the user-facing control endpoints. The execution host owns the actual cancellation/termination mechanics.
- Cover both package-runtime Tool actions and Tool actions dispatched through an MCP Integration. Do not silently substitute component Stop or C2 Force Shutdown.
- A cancellation request is cooperative and must not be recorded as terminal `cancelled` until execution has actually stopped. If the operation finishes before cancellation takes effect, its real completion outcome wins.
- Force Quit is the explicit escalation for the exact active operation's execution process. Confirm process exit/reaping before reporting that it stopped; retain cleanup-pending/error information if reaping fails.
- Release Integration active-use leases and dependent Service references only after the corresponding Integration process has actually exited. Do not interrupt unrelated component instances or sibling operations.
- No cancellation, timeout, transport failure or Force Quit path may retry or replay the action. The existing Worker turn receives one correlated terminal Tool outcome and remains responsible for continuation.

**Implementation checkpoints**
1. Define a bounded in-memory active-operation registry keyed by `tool_event_id`, with conversation/request/Tool-call correlation, race-safe state transitions and control callbacks bound only by the trusted dispatch path.
2. Define and implement cooperative cancellation for both the native plugin JSON-RPC action protocol and MCP `notifications/cancelled`. The current transports serialize request reads and do not yet expose an operation-cancellation contract; notification writes must not block behind the outstanding action request.
3. Refactor runtime/connection locking so an operation can be cancelled or force-quit while its invocation is waiting, without allowing concurrent action dispatch or racing package mutation.
4. Implement exact-process Force Quit with process-tree cleanup, bounded wait/reap, dependency/lease release ordering and truthful partial-failure reporting.
5. Add application-owned API routes that accept the exact conversation and Tool-event identity, reject stale/terminal/foreign operations, and distinguish cancel-requested from confirmed terminal outcomes.
6. Add WebUI operation controls and live activity updates; preserve the existing chat-generation Cancel and approval flow as separate controls.
7. Add deterministic concurrency/lifecycle, Integration lease, API authorization/race, durable event and UI regressions; update permanent Toolbox architecture/implementation docs after acceptance.

**Initial audit**
- Durable Tool events already support `pending`, `awaiting_approval`, `running`, `completed`, `failed`, `cancelled` and `interrupted`; the database rejects invalid terminal-state replay.
- Native package actions currently hold `PluginRuntimeService`'s lock while waiting in `PluginProcessHost.call_action`; the host serializes actions and the process connection serializes request/response reads. Those boundaries currently prevent an independent cancellation request from reaching the in-flight action.
- MCP Integration calls likewise hold the connection/client locks across the blocking request. The MCP transport has no exposed active-request cancellation method yet.
- Existing plugin Stop already implements graceful shutdown → terminate → kill/reap. C1 Force Quit must remain an operation-specific immediate escalation, not reuse the component/package Stop route.
- Existing Integration active-use leases and managed-process ownership are authoritative; operation interruption must preserve their release ordering.

**Implementation checkpoint · 2026-12-30**
- Native package-runtime actions carry the durable Tool event ID through the runtime service and host. The runtime service no longer holds its global lock while waiting for plugin code, so operation controls can reach the active host concurrently.
- Native JSON-RPC tracks the outstanding request and writes `$/cancelRequest` independently of the response wait. The host exposes exact-operation cooperative Cancel and process-tree Force Quit; Force Quit confirms child/process-scope reaping and fails closed when cleanup is uncertain.
- MCP STDIO now tracks the active `tools/call` request and Tool event ID. `notifications/cancelled` is written through a separate write lock while the request reader remains blocked. MCP error code `-32800` is distinguished as a confirmed cancellation.
- IntegrationConnection and IntegrationConnectionManager carry the operation ID, maintain a bounded-to-active-operation lookup, and route Cancel/Force Quit to the exact connection. Normal Stop still waits for an in-flight call; Force Quit serializes against component Stop and removes the retired connection only after its managed process is reaped.
- Managed Integration Force Quit is wired to the existing process host. Its Service dependency lease is released only after process exit is confirmed; a failed kill/reap retains the dependency reference and surfaces an error.
- Added application-owned Cancel and Force Quit routes requiring the exact conversation ID and durable Tool event ID. Active callbacks are registered only by trusted dispatch, and stale, terminal, foreign-conversation or mismatched events are rejected.
- Cancel is only a request. The durable event remains `running` until the execution host confirms cancellation. A normal result wins if the Tool completes despite the request. A confirmed cooperative cancellation is persisted as `cancelled`; successful Force Quit is persisted as `interrupted` after the execution thread observes process termination.
- Failure exceptions now retain the durable Tool event ID into the Worker activity/result handoff, so terminal outcomes remain correlated to the original Tool call and the existing Worker turn continues through its normal failure-result path.
- Live activity now receives the durable Tool event ID only after the native/MCP request has actually been written and its active request ID is available. This avoids exposing controls during the small registration-to-dispatch window. Approval-resumed operations publish the same activity update through the still-open Worker stream.
- Native runtime Stop no longer holds the service-wide lock while waiting for the process. A per-plugin lifecycle-control count blocks restart during Stop/Force Quit, and service dependency release is guarded so concurrent Stop and Force Quit release it once. Package-mutation stop also releases the service lock while waiting, leaving Force Quit reachable.
- Integration Force Quit uses a separate active-operation lock rather than the connection-map lock. This lets it kill an operation even when normal component Stop is holding the connection-map lock while waiting for the in-flight call. Added a regression test for that escalation path.
- Live WebUI Cancel and Force Quit controls are shown on running Tool activity. Force Quit uses the application's confirmation dialog. After Cancel is requested, Force Quit remains available as escalation; neither control changes chat-generation Cancel or the approval flow.
- Added focused tests for native/MCP request-start callbacks, MCP notification delivery/cancellation errors, Integration routing and Force Quit during Stop, native Force Quit during Stop, API conversation/event identity, durable cancelled/interrupted event outcomes, and WebUI control wiring. The first user-run batch exposed an incomplete `object.__new__` RPC test fixture and a slow Integration Stop-escalation test that unnecessarily used a real Bubblewrap process. Both were corrected with explicit lock initialization and deterministic synchronization fakes with bounded joins.
- **User validation · 2026-12-30:** all nine focused Python modules passed: `382 passed in 263.32s`. This includes host, process connection, runtime service, MCP STDIO, Integration connections, managed Integration process, Integration adapters, Integration dispatch and API server. The complete JavaScript suite also passed: `187 passed`. Earlier isolated compatibility failures were resolved and included in the clean 382-test run.
- **User validation · 2026-12-30:** complete Python regression suite passed: `3001 passed in 1230.35s` (20m 30s). The earlier focused 382-test run and complete 187-test JavaScript suite also remain green.
- **User acceptance · 2026-12-30:** live-browser review of the running-operation Cancel and confirmed Force Quit controls completed, including the escalation path while component Stop waits. The user accepted the behavior; no further C1 race/cleanup work remains open.
- **Final regression validation · 2026-12-30:** complete Python suite passed: `3003 passed in 1020.15s` (17m). Complete JavaScript suite passed: `187 passed` (`node --test tests/*.js`). C1 is closed.

**Recorded focused validation commands**
```bash
.venv/bin/python -m pytest \
  tests/test_plugin_host.py \
  tests/test_plugin_process_connection.py \
  tests/test_plugin_runtime_service.py \
  tests/test_plugin_mcp_stdio.py \
  tests/test_plugin_integration_connections.py \
  tests/test_plugin_managed_integration_process.py \
  tests/test_plugin_integration_adapters.py \
  tests/test_plugin_integration_dispatch.py \
  tests/test_api_server.py

node --check vramd/web/app.js
node --test tests/*.js
```
The focused commands passed in the user's 2026-12-30 validation run (382 Python tests; 187 JavaScript tests). The final complete regression run passed 3,003 Python tests and 187 JavaScript tests.

### Slice C2: Dependent-component Force Shutdown
<badge color="success">COMPLETE</badge>

- Implement the distinct dependent-component Force Shutdown flow, confirmation, interruption behavior and cleanup/error contract.
- Normal shutdown must remain blocked while active-use leases exist.
- Add lease, dependency, interruption and cleanup tests.

**Implementation checkpoint · 2026-12-30**
- Added a separate `POST /v1/plugins/{plugin_id}/force-shutdown` route. The existing normal `/stop` route and its lease protections are unchanged.
- Force Shutdown resolves the installed component dependency graph, computes the transitive reverse-dependency closure of the target package's components, and identifies active Tool operations owned by those dependent components.
- Active operation records now carry dispatch-ready and completion signals. Force Shutdown waits until a registered operation has actually entered dispatch or completed, escalates through the existing exact-operation Force Quit path, waits for operation cleanup, and verifies that every affected durable Tool event has reached a terminal state before proceeding. Integration operation completion is signalled only after its Integration-instance lease has been released.
- Added a component dispatch barrier so new dependent Tool operations cannot race into dispatch while Force Shutdown is in progress.
- Dependent Integration processes are stopped after affected operations have exited; their Service references are released through the existing managed-process lifecycle. The target package is then stopped through the existing normal component-stop path.
- Native package runtimes and individual Integration processes are shared execution scopes. If multiple active Tool operations share one process, or force-quitting an affected native operation would also terminate an unrelated active operation in that package process, Force Shutdown fails closed before interrupting anything.
- Added a confirmed **Force Shutdown** action to Toolbox → Manage for running packages. It reports the number of dependent operations interrupted and refreshes runtime state after completion.
- Added focused API regression coverage for dependency interruption, dependent Integration cleanup, shared native-runtime protection, lease-stop failure and operation completion signalling, plus WebUI wiring assertions.
- **Validation · 2026-12-30:** user ran `.venv/bin/python -m pytest tests/test_api_server.py` with **288 passed**, and `node --test tests/*.js` with **188 passed**. User also confirmed that Force Shutdown has the correct behaviour in the browser. C2 is complete.

### Slice C3: Use Toolbox Tools from the interactive CLI
<badge color="warning">PAUSED · P9 PREREQUISITE</badge>

C3 is deliberately split into small, independently testable tasks. It covers using Toolbox Tools from `vramd run` and `vramd chat`; it is **not** a general port of the WebUI or a reopening of the completed P3 CLI baseline. Resume C3 after P9 delivers the authoritative `vramd toolbox` administration surface, because Tool activation must reuse Toolbox's Plugin/Integration/Service relationships, configured connections, enabled state, and lifecycle services.

**Shared boundaries**
- Keep chat-history browsing, selection, and management WebUI-only. The CLI does not gain a History feature.
- P9 must be completed first. Its `vramd toolbox` command is the CLI counterpart of the complete WebUI Toolbox, not only package building/inspection. Audit and expose all applicable WebUI Toolbox capabilities, including package lifecycle, Plugin/component settings and runtime controls, global Tool availability, Integration connection administration and selection, dependency readiness, and operation controls. Reuse existing Toolbox services and persisted settings; do not create a parallel configuration system.
- After P9, selecting a Tool by its user-facing name (through `-t, --tools` or chat interaction) must start/enable the Tool and its required Plugin → Integration → Service dependency chain through Toolbox-owned lifecycle services. Users must not select or enable dependency components individually. Invocation-scoped selection must not silently rewrite global Toolbox preferences.
- Both `vramd run` and `vramd chat` use identical `-t, --tools` aliases. Create one ephemeral Tool session per command invocation; when the option is omitted, use Toolbox defaults.
- Preserve the P6 Manager → Scheduler → Worker ownership model and the existing application-owned Tool-operation lifecycle. Do not duplicate Worker-turn orchestration in the CLI.
- Preserve current CLI chat behavior, normal text/thinking streaming, attachments, and Ctrl+C request cancellation.
- Each task must add focused CLI tests; user-run full-suite and interactive-terminal acceptance are required before closing C3.

#### C3.1: Tool discovery and invocation-scoped activation
<badge color="warning">PAUSED · AFTER P9</badge>

**Implementation**
- Extracted the installed Tool inventory into BetterVRAMdAPI.list_plugin_tools(), shared by the existing HTTP endpoint and CLI adapter. It retains the existing manifest validation, global selection, per-chat override, Integration dependency review, runtime readiness, and Tool-summary preference data.
- Added CLIToolSession in the CLI inference layer. Each vramd chat invocation creates one cli-<UUID> scope ID, without creating a ConversationDatabase row or exposing a History entry. The ID is passed to the existing ToolAvailabilityService; global Toolbox settings remain untouched.
- The current /tools presentation and command interface need revision before C3.1 can be considered accepted. The normal list should be deliberately concise: `n. <Tool name> : <what it is>`. Do not expose plugin/component IDs or detailed dependency diagnostics in the default list.
- Identify/enable Tools by their user-facing Tool names, not by requiring users to know plugin/component IDs. A Tool selection should resolve and activate its required Plugin, Integration, and Service dependency chain through existing Toolbox lifecycle/availability services. Do not require users to enable dependency components separately. If a dependency cannot be configured or made ready automatically, give a concise actionable explanation and leave administration to `vramd toolbox`.
- Tool selection remains scoped to the current CLI invocation; do not mutate global Toolbox settings. The existing global-disabled gate and dependency activation behavior must be reconciled with this requirement without silently changing global settings.
- Replace the current low-level `/tools enable PLUGIN/COMPONENT` interface with Tool-name-based selection; keep list output as the concise numbered name/description format above.
- The API service adapter is lazy and is not started or stopped by the CLI. It reuses the application's existing availability contracts without starting an HTTP server or taking ownership of Plugin, Integration, or Service runtimes. Installed provider metadata is bootstrapped before dependency review.
- Added ToolAvailabilityStore.clear_chat_overrides() and call it in a finally block when the CLI chat exits, including EOF and Ctrl+C. A process crash can leave an orphaned UUID-scoped override, but a later CLI session receives a different UUID and cannot inherit it.
- Added focused tests for command parsing, inventory display, chat-only enable/disable/reset, session adapter scope isolation and cleanup, prompt-interrupt cleanup, and store cleanup isolation.
- Improved CLI inventory diagnostics to show the installed plugin name (so similarly named Tools are distinguishable), inherited versus explicit chat availability, whether a required Plugin runtime is running, and the nested Integration/dependency status and connection-selection error details. Added focused formatter coverage for runtime and Integration blockers.

**Validation · 2026-12-30**
- User-run focused CLI, Tool-availability and API tests: **336 passed in 297.07s**.
- After the malformed-command diagnostic fix, user reran `.venv/bin/python -m pytest tests/test_cli_inference.py`: **19 passed in 0.96s**.
- Interactive terminal validation confirmed that `/tools` and `/tools list` show the current session's inventory and detailed readiness; enabling the ready mock Integration Tool applies an explicit chat override; a fresh CLI chat inherits the global setting again, proving session cleanup; malformed `/tools enable` prints concise usage without a traceback.
- Global Toolbox settings are not modified by the chat-scoped commands. No ConversationDatabase row is created by C3.1, so this slice does not add a CLI chat to WebUI History.
- The complete Python and JavaScript regression suites remain a C3-level final checkpoint and will be run before closing the parent workstream.
- The previous interactive validation established session-scoped overrides and cleanup, but does not validate the revised concise listing or Tool-name/dependency activation behavior. C3.1 has therefore been reopened for this UX/activation revision.

**Acceptance:** user can see a concise numbered list of Tools as `n. <name> : <what it is>`, select a Tool by its user-facing name, and have Toolbox resolve its required dependency chain for this invocation without changing global settings. History remains WebUI-only.

#### C3.2: Live Tool activity and result presentation
<badge color="warning">PAUSED · AFTER P9</badge>

**Invocation and session contract**
- A CLI Tool session is ephemeral and scoped to one command invocation: one session for each `vramd chat` run and one session for each `vramd run` invocation. Do not create a WebUI History entry.
- Both inference commands expose the same selection option: `-t` and `--tools` are aliases. The option accepts one or more user-facing Tool names/selections and applies them to that invocation. If omitted, existing Toolbox default availability applies.
- Expected usage:
  - `vramd run -t web-search "Search for ..."`
  - `vramd chat -t web-search`
- Preserve `run`'s required positional prompt, option parsing, literal prompt handling, and multiline brace-block behavior. The option must work in both the interactive `vramd>` shell and standalone CLI invocation.
- Keep Tool discovery/selection presentation consistent between `run` and `chat`; the underlying Toolbox settings and dependency configuration remain authoritative.

**Initial architecture audit · 2026-12-30**
- The native Worker emits structured turn events through Manager's `on_turn_event` callback. The relevant event stream includes `tool_call`, `status`, `text_delta`, and `reasoning_delta`; progress events are handled separately by Manager.
- The API queue consumer is the current application-owned consumer of these events. It routes `tool_call` into `BetterVRAMdAPI._handle_native_worker_tool_call()`, which dispatches the Tool through the existing authorization, durable Tool-event and operation-lifecycle path, then submits the exact result to the same Worker turn. Other Worker events are relayed to the stream consumer.
- CLI `handle_chat()` calls synchronous `app.run()`. Although `Manager.run()` accepts `on_turn_event` and `on_turn_started`, it currently drops them before `_execute_inference()`; the synchronous execution path also calls `execute_next()` without either callback. Simply displaying a raw `tool_call` event would therefore not execute the Tool or resume the turn.
- The existing application Tool dispatcher requires a real ConversationDatabase conversation: `invoke_plugin_action()` validates the conversation and persists the durable Tool event there. Approval continuation also resolves against that same durable event. C3.1 deliberately uses a CLI-only availability scope ID and creates no conversation row.
- The user has confirmed the one-session-per-invocation model for both `chat` and `run`. The remaining implementation decision is how that ephemeral invocation scope is represented for the existing durable Tool dispatcher: use a temporary conversation record explicitly excluded from WebUI History and cleaned up on exit, or introduce a transient Tool-event/dispatch persistence abstraction. Preserve the existing authorization and operation lifecycle; do not create ordinary visible History entries or bypass durable Tool events.

- Extend the CLI chat event handling to recognize the existing request-scoped Tool lifecycle events, rather than treating Tool activity as ordinary assistant text.
- Present Tool identity, action, meaningful lifecycle state, and final result/error in the terminal while preserving interleaved assistant thinking/content output.
- Keep event identity and ordering correct across multiple Tool calls and multiple rounds in one model turn.
- Use the existing application-owned event payloads and persisted outcomes; do not invent a CLI-only Tool protocol.
- Test event ordering, repeated Tool calls, partial/failing outcomes, and non-interactive/quiet output behavior.

**Acceptance:** the user can follow what the model is doing with Tools and see each Tool's outcome in the correct turn.

#### C3.3: Approval and denial interaction
<badge>NOT STARTED</badge>

- Present approval-gated Tool requests in the terminal with enough action and argument context for an informed decision.
- Support explicit approve and deny decisions, then resume the same model turn with the exact terminal Tool outcome.
- Preserve existing authorization, approval scope, and remembered-approval rules. Do not bypass server-side authorization or create a separate CLI approval store.
- Define safe behavior for EOF, Ctrl+C, malformed input, and non-interactive execution; never silently approve.
- Test approve, deny, cancellation/EOF, invalid input, remembered approval interaction, and same-turn continuation.

**Acceptance:** approval-gated Tools can be safely approved or denied from an interactive CLI session, with the model turn continuing correctly.

#### C3.4: Active Tool operation controls
<badge>NOT STARTED</badge>

- Expose exact-operation cancellation and confirmed Force Quit for the currently active Tool operation.
- Reuse the application-owned operation IDs and existing cancel/Force Quit semantics. Do not kill a package or Integration process directly from CLI code.
- Keep request cancellation distinct from Tool-operation cancellation and Force Quit; Ctrl+C must retain its established request-level behavior.
- Provide a usable terminal interaction while a Tool is active, without corrupting or blocking the normal streamed transcript.
- Test exact-operation targeting, cancellation, confirmation/cancel of Force Quit, terminal outcomes, cleanup, and unrelated-operation isolation.

**Acceptance:** the user can cancel or force-quit the intended active Tool operation from the CLI without affecting unrelated work.

#### C3.5: End-to-end CLI Tool-turn acceptance
<badge>NOT STARTED</badge>

- Verify the complete path: Tool availability → model Tool call → approval/denial when required → live activity/result → same-turn continuation → terminal request outcome.
- Cover multiple Tool rounds, multiple Tools in one turn, Tool failure, user cancellation, Force Quit, and non-interactive invocation.
- Confirm that normal text-only chat and existing CLI commands remain unchanged.
- Add focused end-to-end tests and document interactive terminal acceptance steps.

**Acceptance:** the complete CLI Tool-use flow works through the existing Manager → Scheduler → Worker lifecycle, with no History feature and no unrelated WebUI parity expansion.

## Workstream D: Resource coordination

### Slice D1: VRAM-intensive Tool coordinator
<badge>NOT STARTED</badge>

- Implement application-owned Sleep → resource grant → Tool execution → resource release → Wake coordination.
- Cover normal completion, Tool failure, cancellation, release failure and same-turn continuation.
- Plugins must not control model residency directly.
- VRAM-intensive Tools remain unsupported until this coordinator is implemented and accepted.
- Add focused scheduler/worker/toolbox integration tests.

## Workstream E: Memory Tool

### Slice E1: Memory Tool contract and design
<badge>NOT STARTED</badge>

- Define actions for proposing, saving, reviewing, updating and forgetting durable memories.
- Every action must return an explicit result; the assistant must not claim a change succeeded unless confirmed.
- Define representation, persistence, relevance, staleness, correction and provenance.
- Define sensitive/consequential change authorization and privacy/retention semantics before implementation.

### Slice E2: Memory Tool implementation and controls
<badge>NOT STARTED</badge>

- Implement persistence and relevant-memory retrieval, separate from conversation history and ordinary plugin state.
- Add user controls to inspect, correct and remove stored memory.
- Explain source-material deletion implications accurately.
- Add contract, persistence, retrieval, edits, forget/delete, provenance, authorization and failure tests.

## Workstream F: Platform enforcement and acceptance

### Slice F1: Linux delegated cgroup v2 enforcement
<badge>NOT STARTED</badge>

- Demonstrate real memory and process-count enforcement through a writable delegated cgroup v2 subtree in the user's WSL environment.
- Fixture tests and controller discovery alone do not prove kernel enforcement.

### Slice F2: CPU quota decision and implementation
<badge>NOT STARTED</badge>

- Decide whether CPU percentage/quota enforcement is required.
- Do not describe `RLIMIT_CPU` as a scheduler quota; it limits cumulative CPU time.

### Slice F3: Windows sandbox and credential delivery
<badge>NOT STARTED</badge>

- Implement Windows plugin sandbox enforcement and protected process-bound credential delivery.
- AppContainer, ACL, Job Object and named-pipe concepts are design direction until implemented and tested.

### Slice F4: Cross-platform sandbox acceptance
<badge>NOT STARTED</badge>

- Complete broader cross-platform sandbox acceptance.
- Preserve fail-closed behavior on unsupported platforms or when required controls are unavailable.

## Deferred / explicitly out of current slices

- Online package catalogue/download distribution, publisher identity verification, package signing/provenance and update trust infrastructure.
- Agent-specific availability, permissions, settings and approval review. A chat-created agent remains bounded by its parent chat.
- Capability-based matching across different Integration components beyond exact manifest-v1 component references.
- General filesystem access beyond the initial workspace-restricted read-only Files capability.
- VRAM-intensive Tool execution before Slice D1 is implemented and accepted.

## Session log

- 2026-12-30: Closed P6 Slice C1 (operation cancellation and Force Quit) after user live-browser acceptance of operation Cancel/Force Quit, including escalation while component Stop waits. Final full regression validation: **3,003 Python tests passed in 1020.15s** and **187 JavaScript tests passed**. Permanent Toolbox architecture/implementation and development-status documentation reconciled. C2 component Force Shutdown and C3 interactive CLI Tool parity remain separate, not started.

- 2026-12-29: Added generic confirmed deletion to Toolbox → Integrations for configured Integration connections. The UI calls the existing DELETE instance API, warns that saved configuration, global defaults, chat selections and chat-specific configuration overlays are removed, and reports backend refusal if the instance is in use. User live-validated deletion; focused API/configuration/availability tests passed **345/345**, Toolbox navigation tests passed **26/26**, and JavaScript syntax check passed. Commits: `e5121ea3` (UI), `0b940e08` (style), `7ed7b619` and `c67ff701` (UI regression tests), `6d363438` (pytest collection fix).


- 2026-12-29: Follow-up to A5 browser validation: the selections API now returns successfully for blocked Integrations, but SearXNG remained blocked because Service readiness required a live endpoint while the Service was only started during Integration process startup. This formed a dependency cycle that prevented Tool dispatch from reaching startup. Added package-activation ownership of committed Integration Service dependencies while preserving lazy Integration process startup; package stop releases those references after Integration processes stop. Commits `0eca38f0` and `c78b7748`; focused API/runtime tests and live browser validation are pending.
- 2026-12-29: The first live check exposed a second lifecycle boundary error: package activation reached Service startup, but `ManagedServiceHost` called the Integration-only `.launch()` method, which correctly requires instance-bound Integration credentials. Added a distinct `.launch_service()` path using the same validated Bubblewrap command construction and sandbox policy but the credential-free `spawn_bubblewrap_integration()` process primitive. The Integration `.launch()` path still requires its resolved instance-bound credential bundle. Added focused Service-host and launcher regression tests. Commits `9c0a138b`, `17818490c`, `7f752f76`, and `b502f91b`; local tests and live browser validation are pending.
- 2026-12-29: Completed live validation of the SearXNG Service/Integration lifecycle after the dedicated Managed Service launcher correction. Toolbox reported both Integration components ready and all three configured connections; SearXNG's enabled `default` connection was ready and automatically selected for Web Search. A real chat turn dispatched Web Search, received SearXNG results, and included the returned content in the model's reply. The answer's factual imprecision was attributed to the small test model, not the Tool pipeline. This confirms package-owned Service startup plus lazy Integration startup on authorized dispatch. The lifecycle correction is validated; A5's separate configuration-overlay scope remains open.
- 2026-12-28: P6 resumed by user request. Slice A1 runtime and regression-test changes committed and validated by user: 3 focused API/cardinality tests passed (259 deselected), followed by 49 Integration configuration tests passed. Slice A2 Integration instance management API/store implementation is committed and validated by user: all 4 focused API/store tests passed in 8.25s. Slice A3 was subsequently implemented and user-validated: the Integrations subview supports schema-driven named connections, single/multiple cardinality, independent per-connection enablement, and the accepted responsive status/action layout. Focused WebUI checks passed (22/22), and live browser checks covered the existing single-cardinality SearXNG connection plus two independent connections on a test-only multiple-cardinality Integration. A3 is closed. A4 implementation and core flows are now live-validated: global defaults, eligible-instance filtering, chat override precedence, existing-chat persistence, and new-chat persistence on first send all worked in the user's browser. The focused API selection tests passed (2/265 deselected); the full JavaScript suite passed 183/183 and the full Python suite passed 2,917/2,917. The Configure **Use global default** reset has now been browser-validated, including persistence after reopening/refreshing the chat. A4 is closed. A5 field-level configuration-value overlays remain next.


- 2026-12-29: Follow-up to B1 live validation: selecting Web Search through the confirmation/start flow is intended to activate it for the current chat, not merely start the package. The start handler persists `active: true` for an existing conversation and a pending `true` override for New Chat; the regression test now checks that activation follows successful package startup and precedes selector refresh.
- 2026-12-29: A stopped Service also exposed an over-broad Integration management gate. Previously, the Integration instance API rejected all operations unless the entire dependency graph was ready, and the Configure selection API hid saved instances while blocked. Configuration management is now separated from execution readiness: enabled Integration components can have connections listed, created, updated, enabled/disabled, deleted, and selected while dependencies are blocked. The UI continues to show the Integration as Not ready and explicitly states that Tool execution remains blocked; saved selections and connection choices remain visible. Disabled Integration components remain unavailable, and Tool dispatch still requires the dependency graph to be ready. Added focused component/store/API/UI regression coverage. User-run validation is pending.
