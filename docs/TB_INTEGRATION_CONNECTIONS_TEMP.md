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
- The application owns Integration instance and shared-connection lifecycle. For the first Web Search package, the SearXNG engine is a separately declared, package-managed local service dependency; the MCP wrapper Integration connects to that managed engine endpoint. The engine service and MCP Integration process remain distinct components with distinct lifecycles.
- The existing plugin process runtime is not automatically the Integration runtime. Do not force all Integration strategies through it.
- The adapter is a connection/capability-translation boundary, not the Tool authorization service, plugin execution authority, or model-facing protocol.

**Authority:** `docs/TOOLBOX/TOOLBOX_ARCHITECTURE.md` §6, “Integration implementation strategies” and “Stable Tool interface and MCP adaptation”.

### Package delivery and runtime provisioning

- The Web Search Tool, its SearXNG MCP Integration, and its SearXNG engine dependency are declared together in one `.bvrplugin` package. The engine and MCP wrapper are distinct components: the wrapper connects to the engine, while the engine provides the local HTTP search service.
- The package contains authored component entrypoints, requirements inputs, generated provider lockfiles, and pinned Service source-archive metadata. It does not bundle third-party wheels or the SearXNG source tree. The user installs or updates one package; no pre-existing SearXNG endpoint or separate manual Python/service setup is required.
- The generic CLI package builder resolves declared requirements into hash-pinned provider lockfiles and calculates missing pinned Service archive digests. It validates the resulting archive through the same inspector used by installation and never executes package code or setup hooks.
- Toolbox owns application-controlled artifact acquisition, SHA-256 verification, provider-isolated Python environment creation, Service source publication, process startup/readiness, and cleanup. It downloads only the exact artifacts named by the lockfiles and pinned source declaration; no package resolver or package-authored install command runs during installation.
- Provider dependencies remain isolated from betterVRAMd's application site-packages, user site-packages, arbitrary `PYTHONPATH`, and other providers. The package-carried wheel materializer remains a compatibility path for older declarations.
- Package update and uninstall must account for managed provider/runtime resources as well as package payload, while preserving configuration, credentials, and explicitly persistent component data according to the existing package lifecycle contract. The broader shared-provider update/removal transaction remains tracked in Installation Manager Slice 07.
- The first WSL/Linux CPython 3.14 provider profile and the generic package-builder/Installation Manager contract are implemented in Slice 02 and the Installation Manager slices. This is a general Toolbox package capability, not a SearXNG-specific exception.

**Authority:** `docs/TOOLBOX_NEXT_TASKS_TEMP.md` §1.0; Slice 02 owns the first implementation proof.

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

### Accepted Python runtime strategy

Use the single Python interpreter already managed by betterVRAMd. Do not bundle a second interpreter. New Integration and Service components declare Python requirements and provider lockfiles. The Installation Manager downloads only those pinned wheel artifacts, verifies their hashes/metadata, and publishes provider-isolated environments. The Integration bootstrap uses the provider interpreter in isolated mode and exposes only that provider's validated library directories, never the application's site-packages, user site-packages, arbitrary `PYTHONPATH`, or another provider's dependencies.

Provisioning is application-owned and non-executing. It accepts only compatible wheels with validated identity and hashes, safely materializes allowed files under the provider environment, and rejects source distributions, setup/build hooks, path traversal, special files, and `.pth` startup customizations. No pip resolver, package hooks, or package code execution runs during installation, update, or startup. Exact wheel/source downloads are performed by Toolbox from the declared lockfile/archive URLs; this is artifact acquisition, not dependency resolution.

The first compatibility profile is the existing WSL/Linux x86_64 CPython 3.14 interpreter. Providers without a complete compatible wheel closure fail clearly rather than falling back to app dependencies. The Installation Manager owns provider staging/publication and rollback. The older package-local wheel materializer remains a compatibility path for existing declarations. Legacy Tool plugin runtime behavior remains unchanged.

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

The application has a working WSL/Linux Bubblewrap plugin execution path and end-to-end tests for it. The Integration subprocess, managed Service dependency, native MCP STDIO client, shared connection manager, MCP capability mapping, and declared Tool-to-Integration dispatch path are implemented. The installed real-model Web Search acceptance confirms that these pieces work together. The Integration selection and active-use lease foundations are now wired into the authorized Tool dispatch path for the current single-cardinality Web Search Integration. Focused dispatch, lease, and connection-stop concurrency tests passed (57 tests), the chat Tool regression passed (14 tests), and the user confirmed a fresh authenticated real-model Web Search request completed successfully after the dispatch changes. Slice 04 is accepted; Slice 05 owns regression coverage/reconciliation for the demonstrated real-model Web Search path and the Web Search Tool's configurable defaults through Toolbox Settings, and Slice 06 owns lifecycle/update/uninstall verification. The separate `/v1/plugins/tools/test` endpoint is implemented; its manual query-only exercise remains supplementary.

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
- Other Web Search providers and multi-provider aggregation beyond the first SearXNG-backed path.
- Streamable HTTP, remote MCP, or multiple MCP transports.
- A generic arbitrary-command or arbitrary-runtime plugin launcher, Node/npm support, or a broad rewrite of the plugin runtime.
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
- Toolbox provisions and manages the SearXNG engine component as a local HTTP service dependency of the SearXNG MCP Integration.
- The application-owned MCP client connects to the package-owned SearXNG MCP wrapper over **STDIO** for the first implementation.
- The MCP wrapper is launched as a managed local subprocess through the existing Bubblewrap/process infrastructure, extended only where required for a non-plugin Integration process.
- The adapter performs MCP initialization/capability discovery and invokes the server's search capability. MCP messages and results are translated into the Integration contract; raw MCP tools are not exposed directly to the model.
- The Tool action receives only the normalized search result data through the trusted application invocation boundary.
- The Integration instance lease covers the complete operation, and connection/process cleanup follows the agreed lifecycle.

### Scope kept for later

- Do not implement Streamable HTTP, remote MCP, multiple MCP transports, generic arbitrary-command execution, or a broad runtime/plugin rewrite.
- Do not add a new sandbox implementation. Reuse the current WSL/Linux Bubblewrap, Landlock, seccomp, process ownership, and cleanup facilities wherever their contracts fit.
- Do not force the MCP server through the existing plugin JSON-RPC host or the plugin `tools/call` protocol.
- Do not add paid services, account requirements, API keys, or silent paid fallbacks.

### Managed SearXNG engine packaging contract

The SearXNG engine is not a simple dependency that can be installed by adding a PyPI requirement. Its documented reference installation invokes a privileged setup script, installs distribution-level packages and a service account, clones the upstream source, creates a separate virtual environment, installs dependencies, and configures a service. That upstream deployment script is not an acceptable `.bvrplugin` installation hook.

For the local betterVRAMd use case, the package must instead declare a user-scoped, package-managed engine runtime with:
- a pinned SearXNG source/build artifact and a complete, compatible offline dependency wheel inventory;
- an application-owned runtime entrypoint and one application-managed Python interpreter, with no package setup/build hooks at installation or startup;
- package-owned generated settings and state, with a private loopback bind address and a dynamically selected local port;
- a readiness check against the local HTTP endpoint before starting the dependent MCP wrapper;
- application-owned process start, stop, exit observation, restart/update ordering, and cleanup;
- JSON search output enabled for the MCP wrapper;
- no privileged system package installation, system user creation, uWSGI/nginx/Apache setup, external Redis/Valkey requirement, or external endpoint prerequisite.

The official minimal settings permit Valkey to be disabled (`valkey.url: false`); the local package profile should keep optional Valkey-backed features disabled rather than introduce another service dependency. The engine's own source and Python dependencies still need a reproducible offline artifact set. The CLI packager must be able to assemble that declared payload without executing untrusted package code.

References:
- https://docs.searxng.org/admin/installation-searxng.html
- https://docs.searxng.org/admin/installation-scripts.html
- https://docs.searxng.org/admin/settings/settings_server.html
- https://docs.searxng.org/admin/settings/settings_valkey.html
SearXNG itself is an HTTP metasearch engine, not inherently an MCP server. The selected wrapper is a separate MCP server process that calls the package-managed local SearXNG engine. The engine's install/start/configuration contract and the wrapper's STDIO launch contract must both be declared in the same package and managed by Toolbox. Use the existing application-owned interpreter and validated runtime payloads; do not rely on dependencies installed in betterVRAMd's application `.venv`.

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
7. **Engine and wrapper lifecycle:** Implement a declarative package-managed service dependency for the SearXNG engine, including offline runtime payload, application-owned Python launch, generated local-only configuration, readiness, stop/reap, update, and removal. Confirm the wrapper's STDIO behavior and endpoint contract. Toolbox must provision and manage both components from the one package without privileged OS setup or arbitrary package scripts.

## 7. Slice index and sequence

Implementation work is split into small temporary slice documents. Only one slice should be active at a time. Each slice owns its concrete tasklist, tests, acceptance criteria, and progress; this parent document remains the shared architecture/audit record and overall scope.

| Slice | Focus | Status |
|---|---|---|
| [Slice 01 — SearXNG MCP server selection](TB_INTEGRATION_CONNECTIONS_SLICE_01_MCP_SERVER_SELECTION_TEMP.md) | Compare wrapper candidates, license, runtime, STDIO and launch requirements | Accepted: `danchev/searXNG` 0.1.2 (AGPL-3.0-or-later) |
| [Slice 02 — Integration subprocess launch](TB_INTEGRATION_CONNECTIONS_SLICE_02_INTEGRATION_SUBPROCESS_LAUNCH_TEMP.md) | CLI package authoring, package-owned runtimes, managed SearXNG engine service, and Integration subprocess launch | Implemented; installed start/stop verified. Package update/uninstall verification remains for Slice 06. |
| [Slice 03 — Direct MCP invocation and Web Search diagnostics](TB_INTEGRATION_CONNECTIONS_SLICE_03_DIRECT_MCP_INVOCATION_AND_WEB_SEARCH_DIAGNOSTICS_TEMP.md) | MCP error visibility, diagnostic invocation seam, and real Web Search verification | Complete: installed real-model chat Tool path verified end to end |
| [Slice 04 — Selection, leases, and adapter verification](TB_INTEGRATION_CONNECTIONS_SLICE_04_SELECTION_LEASES_AND_ADAPTER_VERIFICATION_TEMP.md) | Wire existing Integration selection/lease foundations into real Tool dispatch; verify selection and concurrency | Accepted: 57 focused Integration tests, 14 chat Tool regression tests, and authenticated real-model Web Search regression passed |
| [Slice 05 — Web Search chat-path regression](TB_INTEGRATION_CONNECTIONS_SLICE_05_REAL_MODEL_CHAT_PATH_REGRESSION_TEMP.md) | Deterministic trusted chat-dispatch regression and configurable Web Search defaults | Accepted: 143 focused tests passed; user changed max_results 10 → 5 and confirmed execution uses the saved setting; installed real-model Web Search acceptance retained as manual evidence |
| [Slice 06 — Package lifecycle and recovery verification](TB_INTEGRATION_CONNECTIONS_SLICE_06_PACKAGE_LIFECYCLE_AND_RECOVERY_VERIFICATION_TEMP.md) | Installed-package lifecycle, provider retention, update/uninstall, shutdown/restart, and permanent documentation reconciliation | Verification complete: 184-test focused baseline plus actual-manifest provider-graph and API launch regressions passed; permanent documentation reconciliation remains |

Create each later slice only when the previous slice is accepted. Do not copy the whole roadmap into each slice; each one should contain only the work needed for its own checkpoint.

### Global implementation guardrails

- Preserve the existing mock Tool end-to-end sandbox test and plugin execution behavior.
- Reuse the existing WSL/Linux sandbox and process infrastructure; do not create a second sandbox or process supervisor.
- Keep MCP protocol handling separate from the plugin JSON-RPC host and `tools/call` protocol.
- Include the package-managed SearXNG engine Service in the same `.bvrplugin` as the MCP Integration and Web Search Tool. Do not use the privileged upstream installer, arbitrary package scripts, external endpoint setup, or manual dependency installation.
- Preserve the settled Integration selection, configuration, credential, lease, and lifecycle decisions in §2.

## 8. First-slice acceptance criteria

- The existing mock Tool end-to-end sandbox test remains intact and passing; its behavior is not reimplemented or regressed.
- The first MCP server is launched and supervised through the existing WSL/Linux Bubblewrap substrate, with only the smallest necessary extension for an application-owned Integration process.
- No second sandbox implementation or duplicate generic process supervisor is introduced.
- MCP protocol handling is separate from the existing betterVRAMd plugin JSON-RPC protocol and host lifecycle.
- A configured SearXNG Integration instance connects over STDIO, initializes, discovers/invokes its search capability, reports failures truthfully, and shuts down cleanly.
- The Web Search Tool resolves and uses the exact selected Integration instance through the existing application authorization and invocation path.
- The Integration lease covers the operation and prevents normal disconnect/removal while in use.
- The local MCP subprocess receives only the minimum required sandbox capabilities; no silent broad network/filesystem/process permissions are added.
- No privileged SearXNG installer, arbitrary service commands, alternate provider, remote transport, paid service, account, or API key is required. The engine is provisioned and supervised as a declarative package-owned Service by Toolbox.
- Focused tests cover protocol, process lifecycle, successful search, unavailable endpoint, failure, concurrency, cleanup, and application shutdown.

## 9. Progress

- [x] Initial Integration domain, instance-selection, configuration, credential, and API-dispatch audit.
- [x] Reviewed permanent Toolbox Architecture, Design, and Implementation documents and preserved settled decisions in §2.
- [x] Inspected the actual mock Tool package fixture and verified it still exercises the real WSL/Linux Bubblewrap runtime end to end.
- [x] Traced the mock Tool path through `PluginRuntimeService`, `LinuxBubblewrapPluginLauncher`, `LinuxPluginRPCConnection`, `PluginProcessHost`, and chat Tool dispatch.
- [x] Recorded what can be reused and what is plugin-protocol-specific in §3.
- [x] Split the implementation into bounded temporary slices with one active slice at a time.
- [x] Created Slice 01 and completed the initial SearXNG MCP wrapper research.
- [x] User selected the simplest route: `danchev/searXNG` 0.1.2, with its AGPL-3.0-or-later license accepted for this separate local dependency.
- [x] Closed Slice 01 and created Slice 02 for the Integration subprocess and package-managed engine runtime contract.
- [x] Added the manifest-declared Service component foundation and runtime-gated dependency readiness in Slice 02.
- [x] Implemented the package-managed SearXNG Service and MCP Integration startup/stop path; user confirmed the installed Web Search Integration starts and stops without the previous MCP shutdown error. Package update/uninstall verification remains deferred to Slice 06.
- [x] Implemented the native MCP STDIO client, shared connection manager, and declared Tool-to-MCP dispatch wiring. Slice 03 added actionable MCP error propagation and the model-independent invocation endpoint. A later DNS failure was traced to missing resolver configuration inside network-enabled Bubblewrap sandboxes and corrected with narrow read-only resolver mounts and matching Landlock grants.
- [x] User-confirmed installed-package end-to-end acceptance: a real chat request invoked `web-search.search` with `query="Web"`, `engines=["google"]`, and `language="en"`; MCP returned 10 search results with `isError: false`, and the model produced a response. This confirms the installed wrapper, MCP STDIO exchange, SearXNG engine, sandbox networking/DNS, result return path, and model-facing Tool dispatch work together. The model's broad synthesis quality is not an Integration acceptance criterion.
- [x] Closed Slice 03 after the user-confirmed real-model Web Search request successfully traversed the installed Tool, MCP STDIO wrapper, managed SearXNG Service, sandbox DNS/network, and result-return path.
- [x] The model-independent `/v1/plugins/tools/test` endpoint is implemented and uses the normal trusted action path. Its manual query-only exercise and optional-argument isolation are supplementary checks, not Slice 03 acceptance blockers.
- [x] Created Slice 04 and audited the current dispatch path. The standalone selection/configuration/usage-tracker foundations exist, but `_invoke_declared_tool_action` currently bypasses them and calls the component-keyed connection manager directly.
- [x] Wire deterministic instance selection, active-use leases, instance-aware connection ownership, and concurrency verification into the authorized dispatch path; focused acceptance passed (57 tests), chat Tool regression passed (14 tests), and the user-confirmed authenticated real-model Web Search regression passed after the dispatch changes. Slice 04 is accepted; Slice 05 retains regression coverage/reconciliation for the real-model path.
- [x] Complete Slice 05: deterministic trusted Web Search chat-dispatch regression, configurable defaults, 143 focused tests passed, and user-confirmed max_results 10 → 5 execution check. The installed real-model Web Search acceptance remains recorded as manual evidence.
- [x] Complete the Slice 06 repository lifecycle/code/test-inventory audit and record the observed ownership and activation boundaries.
- [x] Complete Slice 06 lifecycle verification: focused 184-test baseline passed; actual Web Search manifest provider-graph planning and API Service → Integration launch/endpoint injection regressions passed; update/recovery, shared-provider retention/leases, uninstall retention, and API startup/shutdown behavior are covered by the focused lifecycle suites.
- [ ] Reconcile the verified lifecycle behavior into permanent Toolbox Architecture/Design/Implementation documentation and close Slice 06.
- [ ] Retire the parent and slice temporary documents after all decisions and implementation evidence have been reconciled.

## 10. Related documents

- [Slice 01 — SearXNG MCP server selection](TB_INTEGRATION_CONNECTIONS_SLICE_01_MCP_SERVER_SELECTION_TEMP.md)
- [Slice 02 — Integration subprocess launch](TB_INTEGRATION_CONNECTIONS_SLICE_02_INTEGRATION_SUBPROCESS_LAUNCH_TEMP.md)
- [Slice 03 — Direct MCP invocation and Web Search diagnostics](TB_INTEGRATION_CONNECTIONS_SLICE_03_DIRECT_MCP_INVOCATION_AND_WEB_SEARCH_DIAGNOSTICS_TEMP.md)
- [Slice 04 — Selection, leases, and adapter verification](TB_INTEGRATION_CONNECTIONS_SLICE_04_SELECTION_LEASES_AND_ADAPTER_VERIFICATION_TEMP.md)
- [Slice 05 — Web Search chat-path regression](TB_INTEGRATION_CONNECTIONS_SLICE_05_REAL_MODEL_CHAT_PATH_REGRESSION_TEMP.md)
- [Toolbox Next Tasks](TOOLBOX_NEXT_TASKS_TEMP.md)
- [Toolbox Architecture](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
- [Toolbox Design](TOOLBOX/TOOLBOX_DESIGN.md)
- [Toolbox Implementation](TOOLBOX/TOOLBOX_IMPLEMENTATION.md)
