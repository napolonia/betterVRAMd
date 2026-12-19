# Integration Connections and Lifecycle (Temporary Task)

**Status:** Draft task definition. The user agreed to tackle Integration connections and lifecycle next. This document records the initial repository audit and the proposed work sequence; adapter contracts and implementation scope remain subject to the design discussion before implementation.

**Branch:** `vmm-sleep-wake`

## 1. Objective

Turn the existing Integration instance/configuration foundations into usable, application-managed connections. Integrations must be connectable, report meaningful lifecycle/health state, provide their declared capabilities to dependent Tools, and release resources predictably.

The first task is the connection/runtime foundation, not the Integration configuration UI. The UI work remains a separate follow-up tracked in `docs/TOOLBOX_NEXT_TASKS_TEMP.md` §1.2.

## 2. Initial repository audit

### Existing foundations

- `vramd/plugins/components.py` builds an immutable component catalogue and resolves enabled/dependency-ready Tool and Integration components. It is intentionally metadata-only.
- `vramd/plugins/integrations.py` defines Integration instance identity, deterministic selection, dependency checks, and reference-counted active-use leases. Its module docstring explicitly states that it does not connect to services, start plugin processes, persist configuration, or expose credentials.
- `vramd/plugins/integration_config.py` persists Integration instances, non-secret configuration, global selections, and chat overrides. It validates configuration against the component schema, supports credential bindings/resolution, and coordinates instance removal with active-use leases. It explicitly does not start service connections or plugin code.
- `vramd/plugins/credentials.py` and the credential-channel modules provide application-owned native credential storage and protected delivery to a running plugin process.
- `vramd/plugins/runtime_service.py`, `host.py`, and `rpc.py` provide a supervised plugin-process lifecycle and JSON-RPC action transport. The current `invoke_action` path resolves and invokes manifest-declared **Tool** actions on an already-running plugin. It does not expose an Integration connection contract.
- `vramd/plugins/validation.py` currently treats an Integration declaration as metadata: stable `integration_type`, optional config schema, and component dependencies. It has no adapter/driver declaration or connection lifecycle contract.
- `vramd/plugins/model_tool_catalog.py` builds the model-facing catalogue from Tool actions. Integration capabilities are not independently published as model actions; the intended relationship is that a Tool consumes its declared Integration dependency.
- The API's current trusted dispatch path is `build_model_tool_catalog` → request-scoped binding → `invoke_plugin_action` → authorization/event recording → `PluginRuntimeService.invoke_action`. It validates and invokes the Tool action on the owning plugin process. The inspected dispatch path does not resolve an Integration instance or acquire/release an Integration lease.
- `IntegrationConfigStore` is exported by `vramd.plugins`, but the inspected API module imports and dispatch path do not currently construct/use it. Its `resolve_credentials` method acquires an Integration active-use lease and returns a closeable secret bundle, but the inspected call sites do not consume that bundle. This is a key application-wiring gap, not just a missing transport adapter.
- The existing plugin credential channel is associated with a running plugin host. It is not yet a general credential-delivery contract for built-in, direct HTTP/API, and native MCP adapters.
- Focused tests already cover Integration selection, multiple instances, config persistence/validation, credential bindings, and active-use lease/removal behavior.

### Current gap

The repository has a useful domain and persistence layer, but no complete connection layer between a configured Integration instance and a live service. There is no agreed adapter protocol for built-in, direct HTTP/API, or MCP-backed connections; no common connect/disconnect/health lifecycle; and no application-owned MCP client/server-connection infrastructure.

The existing plugin runtime is not automatically the Integration runtime. Its current process/action contract is plugin-scoped and Tool-action-oriented. We must decide deliberately whether an Integration adapter runs in-process, through an application-managed plugin process, through a dedicated protocol client, or through a combination. Do not force all adapter types through the existing plugin process merely because that runtime exists.

The API/dispatch and credential call-site check is complete. The repository's plugin optional-dependency file currently contains Secret Service and JSON Schema dependencies only; no MCP client dependency is declared there. The inspected plugin package contains no MCP-specific module or transport implementation. This confirms native MCP connectivity is new infrastructure rather than an extension of an existing MCP client.

## 3. Scope

### In scope

- Inspect and document the current Integration-to-Tool execution path and all existing Integration persistence/credential/runtime call sites.
- Define one application-owned Integration connection contract and lifecycle state model.
- Define ownership and lifecycle for configured instances, including startup/connect, readiness, use, disconnect, failure, shutdown, and recovery.
- Implement the agreed adapter types:
  - Built-in application-provided Integrations.
  - Direct HTTP/API Integrations.
  - MCP-backed Integrations.
- Implement native MCP connection infrastructure and connection management as an application capability. Plugins are not required to expose MCP servers.
- Resolve a Tool's declared Integration dependency to its selected instance and make the required capability available to that Tool invocation through a common application-owned action/execution contract.
- Integrate active-use leases so a connection cannot be removed or disconnected while an operation is using it, except through an explicitly designed force/interruption path.
- Keep secrets in the existing credential store and deliver them only through the appropriate protected runtime boundary.
- Add focused automated tests for lifecycle, selection, successful use, failure, cleanup, and concurrency.

### Out of scope for this task

- Toolbox UI for creating/editing Integration instances and credentials.
- Multiple-instance selection UI and chat-specific configuration-value overlays. Existing global/chat instance selection foundations must be preserved.
- Web Search Tool implementation itself. It should be a later consumer of the agreed Integration contract.
- Workspace-restricted Files Tool implementation.
- CLI interactive Tool parity.
- VRAM-intensive Tool resource coordination. Integrations and plugins must not control model residency or Scheduler decisions.
- Online Integration catalogue/discovery, package distribution, and broad new trust infrastructure.

## 4. Design questions to settle before implementation

These are deliberate open decisions, not assumptions:

1. **Adapter boundary:** What is the smallest common adapter interface shared by built-in, HTTP/API, and MCP-backed Integrations? Which lifecycle and invocation methods are genuinely common?
2. **Execution ownership:** Which adapters run in the application process, which require a supervised plugin process, and which use a dedicated MCP client? What is the isolation boundary for third-party code?
3. **Capability model:** How does an Integration expose capabilities to its dependent Tool without turning the Integration itself into an independently selectable model Tool? How are inputs/results validated and bounded?
4. **Connection lifecycle:** Which states are needed (for example configured, connecting, connected/ready, degraded, failed, disconnecting, disconnected)? Which transitions are synchronous, asynchronous, or user-triggered?
5. **Connection sharing:** Is a live connection owned by one Integration instance and shared by dependent Tools through leases? What happens when several Tools use the same instance?
6. **Credentials:** At what point are credential references resolved, how are secrets passed to each adapter type, and how are they cleared after use/disconnect?
7. **MCP shape:** Which MCP transport(s) are required for the first implementation? How are server configuration, initialization, capability discovery, tool invocation, notifications, and disconnection represented? Do not assume plugin-hosted MCP servers.
8. **Failure behavior:** How are connection loss, remote errors, malformed protocol messages, cancellation, and shutdown surfaced to the calling Tool and user?
9. **Persistence/restart:** Which connection state is reconstructed from configuration at startup, and which state must never be persisted (for example transient session IDs or live transport objects)?
10. **First vertical slice:** Which minimal real Integration should prove the contract end to end before implementing every adapter type?

## 5. Proposed implementation sequence

### Stage 0 — Complete the audit

- Trace IntegrationConfigStore creation and API wiring.
- Trace credential resolution and protected delivery call sites.
- Trace Tool invocation from model catalogue through authorization, dependency selection, execution, result handoff, and lease release.
- Inspect existing MCP-related dependencies or code, if any.
- Record exact reuse points and missing boundaries.
- Output: concise audit findings and a proposed adapter/lifecycle contract for review.

### Stage 1 — Agree the contract

- Define adapter protocol, connection states, instance ownership, and capability invocation shape.
- Define error, cancellation, cleanup, and application-shutdown semantics.
- Define the first supported MCP transport and the first end-to-end adapter slice.
- Update this task document with the agreed decisions before coding.

### Stage 2 — Implement the connection manager and one vertical slice

- Add application-owned connection management around the agreed adapter contract.
- Connect one minimal Integration end to end using existing instance/configuration/credential foundations.
- Wire a dependent Tool invocation through the selected Integration instance.
- Verify active-use lease acquisition/release and safe disconnect/removal.

### Stage 3 — Add remaining adapter types

- Implement built-in adapters.
- Implement direct HTTP/API adapters.
- Implement MCP-backed adapters and native MCP client connection lifecycle.
- Reuse the common contract where appropriate; do not hide materially different transport behavior behind misleading abstractions.

The order of these adapter additions may change after Stage 0/1 findings.

### Stage 4 — Integrate lifecycle and failure handling

- Wire connect/readiness/disconnect into application startup and shutdown as agreed.
- Handle connection loss, failed initialization, remote errors, and partial startup without breaking unrelated Integrations or plugin packages.
- Ensure no stale connection is reported ready and no connection is removed while active-use leases remain.
- Ensure plugins and Integrations cannot control model Sleep/Wake or Scheduler policy.

### Stage 5 — Validate and document

- Add focused tests at adapter, connection-manager, API/runtime, and Tool-dispatch boundaries.
- Test success, invalid configuration, missing credentials, unavailable endpoint, protocol failure, concurrent use, disconnect during use, cancellation, and shutdown.
- Update permanent Toolbox Architecture/Design/Implementation docs with delivered contracts and acceptance evidence.
- Remove this temporary task document when its decisions and results have been reconciled.

## 6. Acceptance criteria

- Existing Integration instance selection, configuration persistence, chat overrides, and active-use lease behavior continue to pass.
- A configured Integration instance can establish a real connection through an agreed adapter and expose an explicit, truthful lifecycle/readiness state.
- A dependent Tool invocation uses the exact selected Integration instance and cannot silently fall back to another instance.
- Integration capabilities remain behind the dependent Tool and application authorization boundary.
- Credentials are resolved only when needed, are not persisted in plaintext or exposed to model context/logs, and are passed only through the agreed protected boundary.
- Shared use is safe: active operations hold leases, and normal disconnect/removal is blocked until leases are released.
- Initialization, invocation, transport, and shutdown failures are isolated and produce bounded, actionable outcomes.
- Application shutdown releases owned connection resources; restart does not replay pending work or trust stale live-session state.
- MCP server connections are application-managed and do not require plugins to implement or host MCP servers.
- No Integration or plugin receives authority over model residency, Scheduler decisions, or the one-model-awake constraint.
- Focused tests pass and permanent documentation accurately describes what is implemented versus still deferred.

## 7. Progress

- [x] User agreed this is the next task.
- [x] Initial audit: Integration domain, instance selection, and configuration persistence.
- [x] Initial audit: component catalogue and manifest Integration declaration.
- [x] Initial audit: plugin process runtime and Tool-action invocation boundary.
- [x] Complete API wiring, credential call-site, and Tool-dispatch audit. Confirmed IntegrationConfigStore and its credential-resolution bundle are not wired into the inspected API dispatch path.
- [ ] Review and agree adapter/lifecycle contract with the user.
- [ ] Implement first end-to-end Integration vertical slice.
- [ ] Implement remaining agreed adapter types and MCP connection infrastructure.
- [ ] Complete lifecycle/failure/shutdown integration and focused acceptance tests.
- [ ] Reconcile permanent documentation and retire this temporary file.

## 8. Related documents

- [Toolbox Next Tasks](TOOLBOX_NEXT_TASKS_TEMP.md)
- [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
- [Toolbox Design](TOOLBOX/TOOLBOX_DESIGN.md)
- [Toolbox Implementation](TOOLBOX/TOOLBOX_IMPLEMENTATION.md)
