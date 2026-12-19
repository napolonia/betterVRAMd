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

## 3. Repository implementation audit: existing Tool execution and sandbox

This audit was expanded after reviewing the actual mock Tool integration fixture and the concrete WSL/Linux launch path. The retired interactive Mock-test workspace is not the only evidence: the automated end-to-end fixture still builds and executes a real package through Bubblewrap.

### Existing mock Tool path (preserve as the reference)

- `tests/test_plugin_chat_tool_loop_integration.py` builds a `mock-test-tool` package dynamically in the test. Its manifest declares the `test_tool` component and `echo` / `controlled_failure` actions; the test does not depend on a permanently installed mock package or the retired Toolbox test workspace.
- The fixture installs that generated package through `install_package`, registers it with `PluginRegistry`, enables the Tool, and starts it using `PluginRuntimeService.from_application(...)`.
- `from_application` creates `LinuxPluginLaunchContextResolver` and `LinuxBubblewrapPluginLauncher`. The real sandbox integration test first probes the Linux sandbox and skips when WSL/Linux prerequisites are unavailable. It then asserts that the process remains alive after initialization and runs chat orchestration, action dispatch, approvals, event persistence, and continuation behavior.
- The fixture's plugin speaks the existing **betterVRAMd plugin JSON-RPC protocol**: `initialize` with `protocolVersion` and `pluginId`, `initialized` notification, `tools/call` with `componentId`, `actionId`, and `arguments`, then `shutdown`. This is not MCP.

### Reusable process and sandbox infrastructure

- `vramd/plugins/linux_sandbox.py`: probes the WSL/Linux Bubblewrap, namespace, Landlock, seccomp, and cgroup prerequisites.
- `vramd/plugins/linux_sandbox_launcher.py`: resolves trusted installed-plugin launch context and implements `LinuxBubblewrapPluginLauncher`.
- `vramd/plugins/bubblewrap.py`: builds the Bubblewrap argument vector, including namespace isolation, filesystem mounts, and optional network namespace isolation.
- `vramd/plugins/sandbox_bootstrap.py`, `landlock.py`, and `seccomp.py`: apply the existing in-process filesystem and syscall restrictions before importing plugin code.
- `vramd/plugins/linux_launcher.py`: creates and owns the Bubblewrap process, private credential socket, status pipe, diagnostics, optional cgroup placement, and parent-guard/reaping thread.
- `vramd/plugins/process_connection.py`: owns process stdin/stdout and a reader thread, with bounded message queues and process polling.
- `vramd/plugins/host.py` and `runtime_service.py`: supervise plugin-specific initialization, state, action dispatch, stop/kill escalation, and application shutdown.

These are real, tested facilities. The Integration implementation must inspect and reuse the lowest suitable layer rather than build a second Bubblewrap/process supervisor.

### Boundaries that must not be conflated

- `LinuxPluginLaunchContextResolver` only resolves registered plugin packages and their validated manifest-declared Python entrypoints. `PluginLaunchSpec` and the trusted bootstrap currently enforce a Python `-I -B` / `runpy.run_path` launch contract. The launcher is not yet a generic arbitrary-command or arbitrary-runtime launcher.
- The current plugin Bubblewrap launch path is coupled to plugin package/data/workspace mounts and the plugin credential/status-channel handshake. It is not automatically a ready-made Integration launcher.
- The default plugin sandbox policy denies network access and process execution. `build_bubblewrap_command` omits `--unshare-net` only when an application-resolved policy grants network access; `apply_seccomp_policy` also blocks socket/connect operations when network access is denied and blocks fork/vfork/execve/execveat when process execution is denied. Existing tests cover both policy branches. A local SearXNG MCP process needs a network grant to reach its endpoint, but the current policy is a boolean, not destination-specific: granting network access is broader than allowing only the SearXNG address. Record that limitation accurately; do not invent endpoint-level filtering or expand this task into a new network-policy subsystem. A wrapper launched directly as a Python process should not need child-process execution.
- `PluginProcessHost` owns the betterVRAMd plugin protocol and `LinuxPluginRPCConnection` rejects server-initiated JSON-RPC requests/notifications. MCP has its own initialization, capability negotiation, request/notification methods, and transport lifecycle. Do not route MCP through `tools/call` or pretend the existing plugin host is an MCP client.
- The existing process IO/framing and OS launch primitives may be reusable, but their interfaces must be checked against MCP's STDIO transport requirements before reuse. Keep MCP protocol state and message handling separate from the plugin Tool protocol.
- The plugin credential channel is process-authenticated and plugin-scoped. It is not automatically the credential-delivery mechanism for a native application-owned MCP Integration.

### Confirmed current gap

The application already has a working WSL/Linux Bubblewrap plugin execution path and end-to-end tests for it. The missing work is **not** to create sandboxing from scratch. The missing work is an application-owned Integration connection path that reuses the appropriate existing sandbox/process primitives while keeping MCP protocol handling distinct, then resolves the selected Integration for a dependent Tool invocation.

The audit is based on the named implementation and test paths above. Before changing launch abstractions, inspect their callers and tests and make the smallest compatible extension; do not duplicate or replace working plugin behavior.

## 4. Scope

### In scope for this first task

- Reuse the existing WSL/Linux Bubblewrap, Landlock, seccomp, process ownership, diagnostics, and reaping implementation where its contracts fit.
- Add only the narrow application-owned Integration subprocess/connection support required for one local MCP STDIO server.
- Keep MCP protocol handling separate from the existing plugin Tool JSON-RPC protocol.
- Connect one configured SearXNG Integration instance and invoke it through one Web Search Tool.
- Wire the existing Integration instance selection and active-use lease foundations into the real Tool invocation path.
- Add focused tests and update permanent Toolbox documentation with the actual delivered behavior.

### Out of scope for this first task

- A general-purpose Integration framework for every built-in, HTTP/API, and MCP provider strategy beyond the minimum abstraction needed for this slice.
- Bing RSS, DuckDuckGo, Firecrawl, other Web Search providers, and multi-provider aggregation.
- Streamable HTTP, remote MCP, or multiple MCP transports.
- A generic arbitrary-command or arbitrary-runtime plugin launcher, Node/npm support, or a broad rewrite of the plugin runtime.
- SearXNG installation, configuration, updates, or service supervision. Use an already-running local SearXNG endpoint.
- Toolbox UI for creating/editing Integration instances and credentials.
- Workspace-restricted Files Tool, CLI interactive Tool parity, online Integration discovery, and VRAM-intensive Tool resource coordination.
- New sandboxing or a second process supervisor.
- Paid services, account/API-key requirements, or silent paid fallbacks.
- Reopening the settled architectural decisions in §2.

## 5. First vertical slice: one SearXNG-backed Web Search path

The first real Tool remains **Web Search**, and the first provider remains **SearXNG through a local MCP server**. Keep this initial slice deliberately narrow: one Tool, one Integration implementation, one MCP transport, and the existing WSL/Linux sandbox substrate.

### First-slice behavior

- The model sees one betterVRAMd Web Search Tool with a stable input and normalized result contract.
- The Tool declares its dependency on the SearXNG Integration component.
- The application resolves the exact configured Integration instance using the existing selection rules.
- The application-owned MCP client connects to the selected local SearXNG-backed MCP server over **STDIO** for the first implementation.
- The MCP server is launched as a managed local subprocess through the existing Bubblewrap/process infrastructure, extended only where required for a non-plugin Integration process.
- The adapter performs MCP initialization/capability discovery and invokes the server's search capability. MCP messages and results are translated into the Integration contract; raw MCP tools are not exposed directly to the model.
- The Tool action receives only the normalized search result data through the trusted application invocation boundary.
- The Integration instance lease covers the complete operation, and connection/process cleanup follows the agreed lifecycle.

### Scope kept for later

- Do not install, configure, update, or supervise the SearXNG engine itself in this first slice. It may be an already-running local endpoint consumed by the MCP wrapper.
- Do not implement Bing RSS, DuckDuckGo, or Firecrawl in this slice.
- Do not implement Streamable HTTP, remote MCP, multiple MCP transports, generic arbitrary-command execution, or a broad runtime/plugin rewrite.
- Do not add a new sandbox implementation. Reuse the current WSL/Linux Bubblewrap, Landlock, seccomp, process ownership, and cleanup facilities wherever their contracts fit.
- Do not force the MCP server through the existing plugin JSON-RPC host or the plugin `tools/call` protocol.
- Do not add paid services, account requirements, API keys, or silent paid fallbacks.

SearXNG itself is an HTTP metasearch engine, not inherently an MCP server. The selected wrapper is a separate MCP server process that calls the SearXNG endpoint. Choose the simplest maintained, permissively licensed wrapper that can be launched under the existing WSL sandbox constraints without requiring a new service-management stack. Verify its actual runtime and launch requirements before selecting it; prefer a Python/STDIO path compatible with the current application runtime over introducing Node/npm solely for this first slice.

### Retained future provider family

Bing RSS, DuckDuckGo HTML, and Firecrawl keyless search remain possible later Integration implementations behind the same Web Search Tool contract. They are not acceptance requirements for this first slice.

## 6. Focused implementation questions

Resolve only what is needed for the first SearXNG/STDIO vertical slice. Preserve the settled architecture in §2.

1. **Reuse boundary:** Which existing Bubblewrap/process components can be reused directly, and what is the smallest abstraction needed to launch an application-owned Integration process without pretending it is an installed plugin?
2. **Launch contract:** Can the selected Python MCP wrapper run through the existing trusted Python bootstrap with a narrow application-owned launch context, or does one small generic launch-spec extension need to be made? Do not add Node or arbitrary executable support unless the selected wrapper makes it unavoidable and the user agrees.
3. **Sandbox policy:** Identify the exact network access required for the MCP server to reach the local SearXNG endpoint. Preserve filesystem restrictions and seccomp controls; grant no broader access than necessary. Verify WSL behavior in the real sandbox test.
4. **MCP protocol boundary:** Implement MCP initialization, capability discovery, `tools/list` as needed, `tools/call`, server notifications, protocol errors, and deterministic shutdown over STDIO. Keep this separate from the existing plugin JSON-RPC protocol.
5. **Connection ownership:** Add only the application-owned connection lifecycle needed for one configured Integration instance. Preserve shared-use leases and ensure concurrent Tool calls do not race connection shutdown.
6. **Tool dispatch point:** Wire Integration selection, lease acquisition, connection access, Tool invocation, and lease release into the existing authorized Tool execution path. Preserve approvals, event recording, and model-facing Tool catalogue behavior.
7. **Wrapper selection:** Confirm repository, license, maintenance, Python/runtime requirements, STDIO behavior, and whether it requires a separately running SearXNG endpoint. No deployment automation is part of this slice.

## 7. Implementation tasklist

### Stage 0 — Reuse audit (complete before coding)

- [x] Inspect the generated `mock-test-tool` package and its end-to-end test fixture.
- [x] Trace the fixture through `PluginRuntimeService.from_application`, the Linux Bubblewrap launcher, process connection, plugin host handshake, and chat Tool dispatch.
- [x] Identify the reusable Bubblewrap/process primitives and the plugin-specific boundaries.
- [x] Confirm that the old interactive Mock-test workspace was removed but the real sandboxed mock Tool fixture remains in automated tests.
- [ ] Inspect all direct callers and focused tests of any launch primitive proposed for reuse before changing its contract.
- [x] Inspect the effective seccomp/network policy path: Bubblewrap network namespace isolation and seccomp socket/connect denial both follow `SandboxPolicy.network_access`; process execution denial blocks fork/exec. A local MCP process needs an explicit network grant, but should not need permission to spawn children. The existing grant is coarse boolean network access, not endpoint-specific.

### Stage 1 — Select the smallest compatible MCP server

- [ ] Evaluate only Python-based SearXNG MCP wrappers that support STDIO.
- [ ] Confirm license, maintenance, package/runtime requirements, MCP protocol compatibility, and the expected SearXNG HTTP endpoint.
- [ ] Select one wrapper that can run with the existing application Python runtime and Bubblewrap model without adding a separate Node/npm runtime or service manager.
- [ ] Keep SearXNG engine installation/configuration outside this slice; document the expected already-running endpoint.

### Stage 2 — Add the MCP process and connection path

- [ ] Define a narrow application-owned launch context for an Integration subprocess, reusing existing trusted Bubblewrap/process primitives where compatible.
- [ ] Reuse the current WSL sandbox probe, Bubblewrap command construction, Landlock/seccomp enforcement, process ownership, diagnostics, and reaping behavior rather than duplicating them.
- [ ] Keep Integration launch identity/configuration separate from plugin package identity, plugin manifests, plugin data/workspace, and plugin credential-channel assumptions.
- [ ] Implement a separate MCP STDIO client/protocol layer; do not reuse the plugin host's custom initialize/tools-call protocol.
- [ ] Implement initialization, capability discovery, search invocation, notification handling, error propagation, and deterministic shutdown.
- [ ] Add focused unit tests for MCP framing/protocol and process/connection lifecycle, including startup failure and child exit.

### Stage 3 — Wire one Web Search Tool end to end

- [ ] Add the Web Search Tool declaration and its exact SearXNG Integration dependency.
- [ ] Add the SearXNG Integration component/adapter and resolve the selected instance through existing configuration/selection rules.
- [ ] Invoke the MCP search capability only through the Integration adapter and normalize results to the Web Search Tool contract.
- [ ] Acquire the selected Integration usage lease before use and release it on every success/error/cancellation path.
- [ ] Integrate with the existing Tool authorization, approval, event, and chat continuation flow without changing the model-facing Tool protocol.
- [ ] Add an end-to-end test using a deterministic local fake MCP server, then a real SearXNG wrapper smoke test when the local endpoint is available.

### Stage 4 — Lifecycle and documentation

- [ ] Verify concurrent calls share the configured connection safely and disconnect/removal is blocked while leases remain.
- [ ] Verify application shutdown closes MCP connections and reaps owned subprocesses; restart reconstructs from persisted config rather than stale session state.
- [ ] Verify sandbox policy grants only the network/filesystem access needed by the selected wrapper and SearXNG endpoint.
- [ ] Update permanent Toolbox Architecture/Design/Implementation docs with the delivered launch reuse boundary, MCP protocol boundary, and tested behavior.
- [ ] Retire this temporary task document after implementation and reconciliation.

## 8. First-slice acceptance criteria

- The existing mock Tool end-to-end sandbox test remains intact and passing; its behavior is not reimplemented or regressed.
- The first MCP server is launched and supervised through the existing WSL/Linux Bubblewrap substrate, with only the smallest necessary extension for an application-owned Integration process.
- No second sandbox implementation or duplicate generic process supervisor is introduced.
- MCP protocol handling is separate from the existing betterVRAMd plugin JSON-RPC protocol and host lifecycle.
- A configured SearXNG Integration instance connects over STDIO, initializes, discovers/invokes its search capability, reports failures truthfully, and shuts down cleanly.
- The Web Search Tool resolves and uses the exact selected Integration instance through the existing application authorization and invocation path.
- The Integration lease covers the operation and prevents normal disconnect/removal while in use.
- The local MCP subprocess receives only the minimum required sandbox capabilities; no silent broad network/filesystem/process permissions are added.
- No SearXNG installer/service manager, alternate provider, remote transport, paid service, account, or API key is required for this first slice.
- Focused tests cover protocol, process lifecycle, successful search, unavailable endpoint, failure, concurrency, cleanup, and application shutdown.

## 9. Progress

- [x] User agreed this is the next task.
- [x] Initial Integration domain, instance-selection, configuration, credential, and API-dispatch audit.
- [x] Reviewed permanent Toolbox Architecture, Design, and Implementation documents and preserved settled decisions in §2.
- [x] Inspected the actual mock Tool package fixture and verified it still exercises the real WSL/Linux Bubblewrap runtime end to end.
- [x] Traced the mock Tool path through `PluginRuntimeService`, `LinuxBubblewrapPluginLauncher`, `LinuxPluginRPCConnection`, `PluginProcessHost`, and chat Tool dispatch.
- [x] Recorded what can be reused and what is plugin-protocol-specific in §3.
- [x] Narrowed the first vertical slice to one SearXNG-backed Web Search Tool over MCP STDIO, using the existing sandbox/process substrate.
- [ ] Select and validate a Python SearXNG MCP wrapper compatible with the existing runtime.
- [ ] Agree the smallest Integration-process launch extension and MCP connection contract.
- [ ] Implement the SearXNG-backed Web Search vertical slice.
- [ ] Complete focused lifecycle tests and reconcile permanent documentation.
- [ ] Retire this temporary task document after reconciliation.

## 10. Related documents

- [Toolbox Next Tasks](TOOLBOX_NEXT_TASKS_TEMP.md)
- [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
- [Toolbox Design](TOOLBOX/TOOLBOX_DESIGN.md)
- [Toolbox Implementation](TOOLBOX/TOOLBOX_IMPLEMENTATION.md)
