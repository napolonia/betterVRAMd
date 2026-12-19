# Integration Connections and Lifecycle (Temporary Task)

**Status:** Active task definition. The permanent Toolbox documents are authoritative for architecture. This file records the implementation work, audit evidence, genuinely unresolved implementation details, and progress. It must not create a competing Integration architecture.

**Branch:** `vmm-sleep-wake`

## 1. Objective

Turn the existing Integration instance/configuration foundations into usable, application-managed connections. Integrations must establish connections, report truthful lifecycle/readiness state, provide their declared capabilities to dependent Tools, and release resources predictably.

The first real consumer will be the **Web Search Tool**, implemented through both the plugin/Tool side and the Integration side. This vertical slice will validate the planned end-to-end architecture rather than merely demonstrate an isolated adapter.

This task is the connection/runtime foundation and first Web Search vertical slice, not the Integration configuration UI. The UI work remains a separate follow-up tracked in `docs/TOOLBOX_NEXT_TASKS_TEMP.md` §1.2.

## 2. Architectural decisions already settled

The following decisions are established in the permanent Toolbox documents. They are **not open design questions** and must be preserved during implementation.

### Integration strategies and ownership

- The application supports **built-in**, **direct HTTP/API**, and **MCP-backed** Integration implementations.
- MCP is a native betterVRAMd application capability. Plugins are not required to expose or host MCP servers.
- The application owns Integration instance and shared-connection lifecycle. The remote service is the external endpoint, not a separately hosted betterVRAMd Integration runtime.
- The existing plugin process runtime is not automatically the Integration runtime. Do not force all Integration strategies through it.
- The adapter is a connection/capability-translation boundary, not the Tool authorization service, plugin execution authority, or model-facing protocol.

**Authority:** `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md` §6, “Integration implementation strategies” and “Stable Tool interface and MCP adaptation”.

### Tool and capability boundary

- A Tool depends on an exact Integration component reference under manifest v1.
- The application resolves the configured instance using chat-specific selection, then global default, then automatic selection only when exactly one eligible instance exists.
- Multiple eligible instances without an explicit selection remain unresolved. Invalid explicit selections fail closed; there is no silent fallback.
- MCP capabilities are mapped into the betterVRAMd Integration/Tool model. Raw MCP server operations are not exposed directly to the model.
- The model sees only the eligible betterVRAMd Tool/action definitions. The same application-owned catalogue, authorization, approval, event, and invocation path applies regardless of Integration implementation.
- Component dependencies may point in either direction and are resolved per component, not per package.

**Authority:** Architecture §§5–7, especially §6 “Integration components and instances” and “Stable Tool interface and MCP adaptation”.

### Sharing, leases, and credentials

- A configured Integration instance may be shared by dependent Tools. The application owns the shared lifecycle.
- Active operations hold usage leases. Normal disconnect/removal is blocked while leases remain. Forced interruption is a separate explicit lifecycle path.
- Credentials remain in the application-owned credential store. Integration configuration stores opaque references, not secret values.
- Credential resolution is short-lived and scoped to Integration use. Secret delivery must use the appropriate protected boundary, never ordinary configuration, logs, model context, environment variables, command-line arguments, or JSON-RPC.
- Removing an instance and deleting the underlying credential are distinct lifecycle decisions.

**Authority:** Architecture §6, “Integration components and instances” and “Credentials and private delivery”; existing Integration and credential contracts.

### Configuration and restart

- Integration instance configuration is application-owned, JSON-compatible, schema-validated, and separate from Tool configuration.
- Global configuration values and chat-specific configuration-value overlays are separate scopes. The latter must not mutate global values or other chats.
- Persist configuration and credential references, not live transport objects or transient connection/session state.
- Startup/restart must reconstruct connection state from authoritative configuration; it must not replay pending work or trust stale live-session state.

**Authority:** Architecture §6, “Configuration, defaults, and schema evolution”, “Current implementation boundary”, and §6 acceptance requirements.

### Lifecycle and failure principles

- Installed, globally enabled, initialized, package runtime state, dependency-ready, effectively available, and per-chat activated are distinct concepts. Do not collapse them into one running/enabled flag.
- Readiness and runtime failures are isolated at the narrowest affected component/instance boundary. A failed Integration must not make unrelated components unavailable.
- The application owns initialization, dependency resolution, connection orchestration, and shutdown. Integrations and plugins cannot control model Sleep/Wake, Scheduler decisions, or the one-model-awake constraint.
- Normal shutdown/removal remains blocked while active-use leases exist; any force/interruption path must be explicit and report accurate outcomes.

**Authority:** Architecture §§5–6 and §10 failure/lifecycle requirements.

## 3. Initial repository audit

### Existing foundations

- `vramd/plugins/components.py` builds an immutable component catalogue and resolves enabled/dependency-ready Tool and Integration components. It is metadata-only.
- `vramd/plugins/integrations.py` defines Integration instance identity, deterministic selection, dependency checks, and reference-counted active-use leases. It does not connect to services.
- `vramd/plugins/integration_config.py` persists Integration instances, non-secret configuration, global selections, and chat overrides; validates configuration; supports credential bindings/resolution; and coordinates removal with active-use leases. It does not start connections.
- `vramd/plugins/credentials.py` and credential-channel modules provide application-owned native credential storage and protected delivery to a running plugin process.
- `vramd/plugins/runtime_service.py`, `host.py`, and `rpc.py` provide supervised plugin-process lifecycle and JSON-RPC Tool-action transport. This is not an Integration connection contract.
- `vramd/plugins/validation.py` validates Integration metadata such as `integration_type`, optional config schema, and dependencies. It has no adapter/driver declaration or live connection lifecycle contract.
- `vramd/plugins/model_tool_catalog.py` builds the model-facing catalogue from Tool actions. Integrations are not independently published as model actions.
- The inspected API dispatch path is `build_model_tool_catalog` → request-scoped binding → `invoke_plugin_action` → authorization/event recording → `PluginRuntimeService.invoke_action`. It does not yet resolve an Integration instance or acquire/release its lease around Tool execution.
- `IntegrationConfigStore` is exported by `vramd.plugins`, but the inspected API dispatch path does not construct/use it. Its credential-resolution method acquires an Integration active-use lease and returns a closeable secret bundle; the inspected dispatch path does not consume that bundle.
- The existing plugin credential channel is associated with a running plugin host. It is not yet a general credential-delivery contract for built-in, direct HTTP/API, and native MCP adapters.
- Focused tests already cover Integration selection, multiple instances, config persistence/validation, credential bindings, and active-use lease/removal behavior.
- The inspected plugin optional-dependency file contains Secret Service and JSON Schema dependencies only. No MCP client dependency or MCP transport module was found in the inspected plugin paths.

### Confirmed implementation gap

There is no complete connection layer between a configured Integration instance and a live service. There is no implemented common connection manager/lifecycle, native MCP client/server-connection subsystem, or end-to-end Integration resolution and lease wiring in the inspected Tool dispatch path.

The audit above is bounded to the inspected modules and call sites. Before implementation, verify any newly discovered call sites rather than assuming this list is exhaustive.

## 4. Scope

### In scope

- Implement an application-owned Integration connection manager consistent with the settled architecture.
- Define the concrete adapter interface and runtime contracts needed to implement the already-agreed built-in, direct HTTP/API, and MCP-backed strategies.
- Implement native MCP client/server-connection infrastructure as an application capability.
- Resolve a Tool's declared Integration dependency to its selected instance and provide the required Integration capability to that Tool through the existing trusted application invocation boundary.
- Wire active-use leases and short-lived credential resolution/delivery to the complete operation lifetime.
- Implement truthful connection state, readiness, error reporting, cleanup, and application shutdown behavior.
- Implement the Web Search Tool as the first real plugin/Tool consumer, with its provider integrations declared and resolved through the normal Integration mechanism.
- Add focused automated tests for connection lifecycle, selection, successful use, failure, cleanup, and concurrency.
- Update permanent Architecture, Design, and Implementation documentation with delivered behavior and evidence.

### Out of scope

- Toolbox UI for creating/editing Integration instances and credentials.
- Multiple-instance selection UI and chat-specific configuration-value overlays. Existing global/chat instance-selection foundations must be preserved.
- Workspace-restricted Files Tool implementation.
- CLI interactive Tool parity.
- VRAM-intensive Tool resource coordination. Integrations and plugins must not control model residency or Scheduler decisions.
- Online Integration catalogue/discovery, package distribution, and broad new trust infrastructure.
- Reopening settled architectural decisions listed in §2.

## 5. Agreed first vertical slice: Web Search

The first real Tool will be **Web Search**, implemented across both the plugin/Tool and Integration layers. Its purpose is to exercise the architecture end to end: Tool declaration and Integration dependency → selected instance → provider connection/request → structured results → lease and resource cleanup.

### Provider set

The initial provider family will contain four distinct Integration implementations behind the same Web Search Tool contract:

1. **Bing RSS** — query Bing's RSS-formatted search results.
2. **DuckDuckGo** — use its available HTML search interface and parse result entries.
3. **Firecrawl Search** — use its keyless search access and documented free allowance.
4. **SearXNG** — connect to a locally hosted SearXNG instance, which aggregates results from configured upstream search engines. SearXNG does not create or maintain its own web-wide index; the upstream engines provide the indexes.

These are separate Integration components, not four separate model-facing Tools. The model invokes Web Search; betterVRAMd resolves the configured provider Integration behind it. The provider-specific request and response parsing remains inside each Integration adapter, and results are normalized to a common Web Search result structure.

### Cost and operational constraints

- The user's requirement is **no paid service and no account/API key requirement for the initial providers**.
- Bing RSS and DuckDuckGo HTML are unofficial access methods, not guaranteed public API contracts. They may change, rate-limit, or block automated requests.
- Firecrawl keyless access is limited by its free allowance and service policies; it is not an unlimited guarantee.
- SearXNG software is free/open source, but a local instance requires installation, configuration, and maintenance. Its upstream engines still impose their own availability and access restrictions.
- Do not silently introduce paid credentials, subscriptions, or a paid fallback. Report provider limitations/failures truthfully.
- Keep provider-specific behavior replaceable. Do not make the Web Search Tool depend on a particular provider's response format.

The first end-to-end implementation will be the **SearXNG-backed Web Search Integration using a locally run MCP server**. This deliberately exercises the native MCP client/connection path first. SearXNG itself is a metasearch engine with an HTTP search interface; an MCP server/wrapper is a separate process or service that translates MCP requests into SearXNG API requests. Do not describe the SearXNG engine itself as an MCP server. Before implementation, select and validate a suitable wrapper, its transport (local stdio or Streamable HTTP), its license, maintenance status, and whether it expects an independently running SearXNG instance or bundles/provisions one. The local SearXNG instance queries configured upstream search engines; it does not build its own web-wide index. Bing RSS, DuckDuckGo, and Firecrawl remain subsequent provider Integrations.

## 6. Remaining implementation decisions

These are narrower implementation questions. Resolve them against §2 and the permanent architecture; do not reopen the settled ownership or capability model.

1. **Concrete adapter API:** What methods and typed inputs/results are common to all adapters? Which transport-specific operations remain behind adapter-specific interfaces rather than being forced into a lowest-common-denominator abstraction?
2. **Connection state machine:** Define exact states, transition ownership, concurrency behavior, and observable readiness/error fields. Preserve the architecture's distinction between component enablement, initialization, package runtime, dependency readiness, and effective availability.
3. **MCP first transport and protocol scope:** Choose the first supported transport based on the intended local/remote server scenarios. Specify initialization, capability discovery, invocation, notifications/reconnection as applicable, and deterministic shutdown.
4. **Credential delivery per adapter:** Reuse the existing protected channel where its owning-process contract applies; define the protected application-owned path for built-in, direct HTTP/API, and native MCP adapters without leaking secrets into ordinary IPC or logs.
5. **Tool dispatch integration:** Identify the exact point to resolve the selected Integration instance, acquire its lease, prepare the adapter capability, invoke the dependent Tool, and release resources on every success/failure/cancellation path. Preserve the existing authorization and approval boundary.
6. **Cancellation and failure contract:** Define how cancellation reaches in-flight adapter operations, how remote disconnect/protocol errors are represented to the Tool, and how partial startup/shutdown is cleaned up.
7. **Connection startup policy:** Determine whether configured connections are lazy-on-first-use, explicitly connected, or selectively preflighted. Do not infer this from Tool Auto-start or package runtime state; keep Integration readiness distinct.

Persistence principles and the rule against persisting live connection/session objects are already settled in §2; only the concrete reconstruction behavior needs implementation.

## 7. Implementation sequence

### Stage 0 — Reconcile architecture and audit (this stage)

- [x] Review permanent Toolbox Architecture, Design, and Implementation documents.
- [x] Identify and record settled Integration decisions in §2.
- [x] Separate genuinely unresolved implementation details from settled architecture.
- [x] Record the existing domain/configuration/credential/runtime foundations and the inspected API wiring gap.
- [ ] Check whether any further permanent-document sections or current code call sites materially change the implementation details before coding.

### Stage 1 — Agree the remaining implementation contract

- Agree the concrete adapter API and connection state machine.
- Choose and validate the SearXNG MCP server implementation and its first transport (local stdio or Streamable HTTP); define the required protocol lifecycle.
- Confirm how the SearXNG engine itself is installed, configured, and started for the local setup.
- Agree credential delivery for each adapter strategy.
- Specify Tool dispatch integration, lease/credential lifetime, cancellation, and shutdown.
- Record these decisions here before implementation.

### Stage 2 — Implement manager and first vertical slice

- Add application-owned connection management around the agreed adapter contract.
- Implement the Web Search Tool plugin declaration and its Integration dependency.
- Connect the local SearXNG-backed MCP server end to end using existing instance/configuration foundations.
- Wire the dependent Tool invocation through the exact selected Integration instance.
- Verify active-use lease acquisition/release, protected credential handling where applicable, and safe disconnect/removal.

### Stage 3 — Add remaining provider and adapter strategies

- Add the other three Web Search provider Integrations using the same stable Tool result contract.
- Implement the agreed built-in Integration adapter(s).
- Implement remaining direct HTTP/API adapters.
- Implement MCP-backed adapters and native MCP client/server-connection lifecycle.
- Reuse the common contract where appropriate without hiding materially different transport behavior.

### Stage 4 — Complete lifecycle and failure handling

- Integrate connection readiness and cleanup into application startup/shutdown according to the agreed startup policy.
- Handle connection loss, failed initialization, remote errors, cancellation, and partial startup without breaking unrelated Integrations or plugin packages.
- Ensure no stale connection is reported ready and no connection is removed while active-use leases remain.
- Preserve the application/Toolbox boundary from model Sleep/Wake and Scheduler policy.

### Stage 5 — Validate and reconcile permanent documentation

- Add focused tests at adapter, connection-manager, API/runtime, and Tool-dispatch boundaries.
- Test success, invalid configuration, missing credentials where applicable, unavailable endpoint, protocol failure, concurrent use, disconnect during use, cancellation, and shutdown.
- Update permanent Toolbox Architecture/Design/Implementation docs with delivered contracts and acceptance evidence.
- Remove this temporary task document once its decisions and results have been reconciled.

## 8. Acceptance criteria

- Existing Integration instance selection, configuration persistence, chat overrides, and active-use lease behavior continue to pass.
- A configured Integration instance establishes a real connection through an agreed adapter and exposes explicit, truthful lifecycle/readiness state.
- A dependent Tool invocation uses the exact selected Integration instance and cannot silently fall back to another instance.
- Integration capabilities remain behind the dependent Tool and application authorization boundary.
- Credentials are resolved only when needed, are not persisted in plaintext or exposed to model context/logs, and are delivered only through the agreed protected boundary.
- Shared use is safe: active operations hold leases, and normal disconnect/removal is blocked until leases are released.
- Initialization, invocation, transport, cancellation, and shutdown failures are isolated and produce bounded, actionable outcomes.
- Application shutdown releases owned connection resources; restart does not replay pending work or trust stale live-session state.
- MCP server connections are application-managed and do not require plugins to implement or host MCP servers.
- No Integration or plugin receives authority over model residency, Scheduler decisions, or the one-model-awake constraint.
- The Web Search Tool can use each of the four provider Integrations through the same model-facing Tool contract.
- The initial provider path requires no paid service, account, or API key; provider limitations are reported honestly.
- Focused tests pass and permanent documentation accurately distinguishes implemented behavior from deferred work.

## 9. Progress

- [x] User agreed this is the next task.
- [x] Initial audit: Integration domain, instance selection, and configuration persistence.
- [x] Initial audit: component catalogue and manifest Integration declaration.
- [x] Initial audit: plugin process runtime and Tool-action invocation boundary.
- [x] API wiring, credential call-site, and Tool-dispatch audit for the inspected paths. Confirmed IntegrationConfigStore and its credential-resolution bundle are not wired into the inspected API dispatch path.
- [x] Reviewed permanent Toolbox Architecture, Design, and Implementation documents and reconciled already-settled decisions into §2.
- [x] Replaced broad/duplicated design questions with the narrower implementation decisions in §6.
- [x] Agreed Web Search as the first real Tool vertical slice, with four provider Integrations: Bing RSS, DuckDuckGo HTML, Firecrawl keyless search, and locally hosted SearXNG.
- [x] Chose the SearXNG-backed local MCP server as the first end-to-end implementation so the native MCP connection path is exercised first; the MCP wrapper is distinct from the SearXNG engine.
- [ ] Agree the remaining adapter/lifecycle implementation contract.
- [ ] Validate the SearXNG MCP wrapper, transport, license, and local deployment model.
- [ ] Implement first end-to-end SearXNG-backed Web Search vertical slice.
- [ ] Implement remaining provider Integrations, adapter types, and MCP connection infrastructure.
- [ ] Complete lifecycle/failure/shutdown integration and focused acceptance tests.
- [ ] Reconcile permanent documentation and retire this temporary file.

## 10. Related documents

- [Toolbox Next Tasks](TOOLBOX_NEXT_TASKS_TEMP.md)
- [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
- [Toolbox Design](TOOLBOX/TOOLBOX_DESIGN.md)
- [Toolbox Implementation](TOOLBOX/TOOLBOX_IMPLEMENTATION.md)
