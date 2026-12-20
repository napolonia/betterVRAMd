# Integration Connections — Slice 02: Integration Subprocess Launch (Temporary)

**Status:** Active. This slice owns the application-managed runtime foundation for the local SearXNG engine Service and MCP STDIO Integration process, including the native MCP STDIO client foundation.
**Parent:** [Integration Connections and Lifecycle](TB_INTEGRATION_CONNECTIONS_TEMP.md)
**Previous slice:** [Slice 01 — SearXNG MCP server selection](TB_INTEGRATION_CONNECTIONS_SLICE_01_MCP_SERVER_SELECTION_TEMP.md) (accepted)
**Branch:** `vmm-sleep-wake`

## 1. Objective

Provide the smallest reusable application-owned process-launch and lifetime boundary needed to run the selected Python MCP server as a local STDIO child under the existing WSL/Linux Bubblewrap sandbox.

The Web Search Tool, SearXNG MCP Integration, and managed SearXNG engine dependency are delivered together in one self-contained `.bvrplugin`. The package carries all component payloads and pinned runtime dependencies; Toolbox provisions and manages the local engine service as part of package/component lifecycle. The user must not install a separate endpoint, prepare Python environments, or add dependencies to the application's `.venv`. Toolbox must provision any package-local runtime/dependency layout through an application-owned declarative process over validated package contents. It must not execute package setup scripts, arbitrary install-time commands, or package code. This is a general `.bvrplugin` capability tracked in `TOOLBOX_NEXT_TASKS_TEMP.md`, not a SearXNG-specific installer. The package format, shared interpreter strategy, offline wheel materialization, and Integration launch contract are implemented. The remaining work is the constrained managed-Service runtime and its lifecycle/readiness integration.

The Integration process is application-managed, but its implementation belongs to the installed package. It must remain independent of the plugin Tool process protocol, plugin credentials/status handshake, and betterVRAMd plugin JSON-RPC protocol. Reuse the existing OS sandbox and process supervision primitives wherever their contracts fit.

This slice establishes process creation, stdin/stdout/stderr ownership, exit observation, and deterministic termination. MCP framing, initialization, capabilities, requests, notifications, and protocol errors belong to Slice 03.

## 2. Fixed decisions and constraints

- Selected MCP server: `danchev/searXNG`, PyPI package `searXNG==0.1.2`, AGPL-3.0-or-later accepted by the user for this separate local dependency.
- First transport: local STDIO.
- SearXNG engine is a package-managed local HTTP service dependency. Toolbox must install/provision and manage its lifecycle; the MCP wrapper is a separate Integration process that connects to it.
- The selected `searXNG==0.1.2` wrapper and all required dependencies, plus the SearXNG engine payload and its required runtime dependencies, must be included in the Web Search `.bvrplugin`. Toolbox prepares package-owned runtimes from declared payload artifacts without running package code or invoking a network package resolver.
- Launch the wrapper using an explicit executable and argument vector, including the configured `--instance-url` and explicit STDIO transport. Do not rely on the wrapper's public default endpoint.
- Child stdin/stdout are reserved for the future MCP protocol stream. Child stderr is diagnostic output and must remain separate.
- Reuse the current WSL/Linux Bubblewrap, Landlock, seccomp, process ownership, status/diagnostic, and reaping implementation where compatible.
- Do not change the existing plugin launch contract or regress the mock Tool end-to-end sandbox fixture.
- Do not add a second sandbox implementation, second process supervisor, arbitrary runtime framework, Node/npm support, or new network-policy subsystem.
- The current sandbox's network grant is coarse-grained. Record and use the existing policy mechanism; do not claim it restricts access to only the configured SearXNG endpoint.
- A directly launched Python wrapper should not require permission to spawn child processes.

## 3. CLI package authoring

A package builder is now available through `vramd toolbox package SOURCE_DIR --output FILE`. It gathers the declarative source tree, computes omitted component-runtime wheel SHA-256 digests, builds a deterministic ZIP-based `.bvrplugin`, and runs the completed archive through `inspect_package` before publishing it. It excludes repository/virtual-environment/cache directories and the generated `.bvrplugin-runtime` tree, rejects symlinks and special files, and never executes package code or setup hooks. Existing output requires `--force`.

The builder creates the archive only; it does not install it or execute any component. The package workspace now includes `prepare.py`, which fetches pinned upstream source revisions, resolves a complete binary-wheel closure for the selected interpreter/platform, records exact versions and SHA-256 values, and generates the three-component manifest. Run preparation before the CLI package builder. Neither operation installs dependencies into betterVRAMd or executes package code.

## 4. Repository inspection required before implementation

Before changing code, inspect current callers and tests for the exact abstractions below. The previous audit identified these likely reuse points, but this slice must verify their current signatures and invariants on the active branch:

- `vramd/plugins/linux_sandbox_launcher.py`: `LinuxPluginLaunchContextResolver`, `LinuxBubblewrapPluginLauncher`, launch context/spec construction.
- `vramd/plugins/bubblewrap.py`: Bubblewrap command construction, mounts, namespace settings, network policy.
- `vramd/plugins/linux_launcher.py`: subprocess creation, stdio pipes, credential/status channels, diagnostics, cgroup placement, parent guard and reaping.
- `vramd/plugins/process_connection.py`: process IO ownership, reader thread, message queue/framing assumptions, polling and closure.
- `vramd/plugins/sandbox_policy.py`, `seccomp.py`, `landlock.py`: network/process permissions and filesystem policy.
- `vramd/plugins/runtime_service.py`, `host.py`: plugin lifecycle coupling that must remain outside the Integration path.
- Existing unit and real-sandbox tests for launch context, Bubblewrap argv, process ownership, shutdown escalation, stderr handling, and mock Tool end-to-end behavior.

The implementation must identify the lowest compatible reusable layer. If an existing helper is coupled to plugin identity or protocol framing, extract or add only the narrow lower-level seam needed; do not generalize the entire plugin subsystem pre-emptively.



### Audit result: confirmed reuse boundary

The current branch was inspected directly, including the implementation and focused tests:

- `tests/test_plugin_linux_launcher.py`
- `tests/test_plugin_linux_sandbox_launcher.py`
- `tests/test_plugin_bubblewrap.py`
- `tests/test_plugin_process_connection.py`
- `tests/test_plugin_chat_tool_loop_integration.py`

Confirmed findings:

1. **Reusable unchanged:** `_spawn_with_parent_guard` in `linux_launcher.py` is generic. Its dedicated creator thread is required because Bubblewrap's `--die-with-parent` signal is tied to the thread that created the child. Keep this behavior.
2. **Reusable lower-level pieces:** `CgroupV2ResourceScope`, the existing sandbox capability probe, the common `SandboxPolicy` data model, and the process/diagnostic cleanup concepts can be reused where the Integration launch contract needs them.
3. **Not reusable as-is:** `spawn_bubblewrap_plugin` always creates and authenticates a plugin credential channel, expects the plugin-specific status handshake, and returns `LinuxPluginProcess` with a mandatory plugin credential channel. An Integration MCP server must not pretend to be a plugin or perform that handshake.
4. **Not reusable as-is:** `LinuxPluginRPCConnection` implements the betterVRAMd plugin JSON-RPC contract, including rejecting server-initiated methods. MCP STDIO requires a separate protocol client in Slice 03.
5. **Bubblewrap builder is plugin-specific:** `build_bubblewrap_command` requires `PluginLaunchSpec`, plugin package/data/workspace mounts, and plugin-specific Python bootstrap arguments. It enforces exact plugin mount grants and validates the plugin entrypoint. A generic Integration launch must not fabricate these values.
6. **Bootstrap is plugin-specific:** `build_sandbox_bootstrap_argv` imports the plugin sandbox modules, performs the private plugin credential announcement, and then applies seccomp before running a package-relative Python file. The Integration process needs the same Landlock/seccomp enforcement without the plugin identity or credential announcement.
7. **Tests are well-scoped:** the existing tests separately cover parent-guard behavior, credential/status authentication, Bubblewrap argv/policy, real sandbox filesystem/network/process denials, virtualenv interpreter use, process-tree cleanup, and the mock Tool end-to-end chat path. Preserve these tests; add Integration-specific coverage alongside them.

**Implementation direction:** retain the current plugin path unchanged. Extract only the genuinely shared Bubblewrap command construction and process ownership pieces behind a plugin-independent lower-level seam. Add an Integration-specific trusted bootstrap/process handle without a plugin credential channel. Do not copy the full plugin launcher or adapt the plugin JSON-RPC connection.

## 5. Target boundary

The resulting boundary should let an application-owned Integration connection request a child process using trusted, validated launch inputs and receive an owned process handle with:

- process identity and current/exit state;
- writable child stdin;
- readable child stdout;
- separately readable child stderr/diagnostics;
- a way to observe unexpected exit without waiting indefinitely;
- graceful termination followed by the existing bounded kill/reap escalation;
- deterministic closure of all pipes, threads, and OS resources.

The launch layer must not know MCP methods, JSON-RPC message types, Integration selection, Tool actions, approval state, or model-facing schemas. Those belong to higher layers.

The launch input identifies the installed Integration package and its manifest-declared entrypoint. The application supplies its one managed Python interpreter and constructs the explicit argument vector, working directory, and sandbox policy/context. Avoid shell command strings, implicit PATH resolution, and manifest-provided arbitrary commands. The manifest's Integration component identity selects the payload; it must not grant arbitrary command execution.

Do not force the new process through `PluginProcessHost`, `PluginRuntimeService`, plugin `initialize`, or plugin `tools/call`.

## 6. Selected wrapper launch facts

Package and launch details to validate against the pinned 0.1.2 wrapper source and bundled engine source:

- Distribution: `searXNG==0.1.2`.
- Console command: `searxng`.
- Required arguments: explicit `--instance-url=<configured-base-url>`; explicit `--transport=stdio`.
- Optional timeout/log level may be configured only if needed; default logging is WARNING and diagnostics are written to stderr.
- STDIO protocol traffic must remain the only content on stdout.
- The wrapper calls the SearXNG `/search` endpoint and requires JSON output enabled on that instance.
- Wrapper source pin: `danchev/searXNG@7d22476b84374896ac1e0ec4745dae9a25ec512f`.
- Engine source pin: `searxng/searxng@d370bd309721f54f4548c93c13fc2161153c4634`.

The Integration launch path now uses the manifest-declared package-relative Python entrypoint directly with the application-managed interpreter. The package-owned dependency directory is added only after the trusted bootstrap has loaded its sandbox modules and applied the existing controls. The real packaged SearXNG entrypoint/arguments still require environment verification.

### Runtime strategy decision (2026-12-19)

**Accepted:** use the one Python interpreter managed by betterVRAMd. Do not bundle another interpreter with each `.bvrplugin`. A package carries its own pinned dependency artifacts and receives a private prepared dependency directory. The package runtime must not import dependencies from the betterVRAMd application virtualenv or another package.

The intended runtime boundary is:

1. The application selects its existing Python interpreter and launches the trusted Integration bootstrap under isolated interpreter flags.
2. The trusted bootstrap starts with the standard library and application-owned bootstrap code only. It then adds the selected package's entrypoint directory, package root, and prepared dependency directory, and runs that Integration component's declared entrypoint.
3. The Integration process receives only the package-local dependency path for third-party imports. It does not inherit application site-packages, user site-packages, or arbitrary `PYTHONPATH` entries.
4. The Integration's working directory, entrypoint, and dependency directory are resolved from the installed package and validated manifest, not from package-supplied shell commands.
5. The existing Tool plugin runtime remains unchanged. This is a new, explicit package-owned Integration runtime path, not a silent change to legacy plugin execution.

A package-owned wheel materializer remains an application-owned implementation detail. It must be offline and non-executing: accept only validated wheel artifacts for the selected interpreter/platform profile; verify their declared identity and SHA-256; safely inspect and extract allowed wheel payload files; reject source distributions, setup/build hooks, path traversal, symlinks/special files, and executable `.pth` startup customizations. It must enforce independent limits on wheel count, archive member count, individual expanded member size, and total expanded runtime size. No pip invocation, package setup hook, build backend, resolver, download, or package code execution is permitted during provisioning.

The runtime preparation step belongs inside the existing package staging transaction. Initial installation publishes the package only after payload validation and runtime materialization succeed. Update prepares the replacement completely before quarantine/swap; any preparation failure leaves the installed version untouched. The package-local runtime is removed with the package on uninstall. Configuration, credentials, and explicitly persistent component data remain governed by their existing external stores and retention rules.

The interpreter version and platform/ABI are part of the package compatibility contract. The first supported target is the existing WSL/Linux x86_64 CPython 3.14 runtime. A package that does not contain a compatible complete wheel set must fail validation/provisioning clearly rather than attempt online resolution or silently fall back to application dependencies.

### Package lifecycle and runtime audit (2026-12-19)

The package lifecycle provides the transaction boundary used by package-owned runtime preparation:

- `install_package` validates the archive, materializes its regular files into a private staging directory, and atomically renames that directory into place. It does not register the package or execute payload code.
- `update_plugin_package` materializes the replacement into staging before moving the old installation into quarantine. It then swaps the staged directory into place and commits the registry version; failures restore the prior directory. Configuration and credentials are stored outside this package directory and are not rewritten by the update.
- `uninstall_plugin` quarantines and unregisters the package before deleting the quarantined directory. Configuration and credentials follow the existing explicit retain/delete choice. A runtime prepared inside the package directory would therefore be removed with the package without a separate runtime-store lifecycle.
- These low-level package operations do not themselves stop or verify live plugin/Integration processes. The application lifecycle must continue to prevent package mutation while a managed process may still be using the installation.

The manifest and launch contracts have been partially extended:

- Manifest v1 retains its optional package-level `runtime` declaration unchanged for legacy Tool plugins.
- An Integration component may now declare its own optional Python `runtime` object with a package-relative `entrypoint` and a bounded `wheels` inventory. Each wheel record contains exactly a package-relative `.whl` path and a lowercase SHA-256 digest. The declaration is normalized by side-effect-free manifest validation.
- Package inspection verifies each declared Integration entrypoint and wheel is a non-empty regular package member, checks each wheel's declared SHA-256, and performs offline wheel filename/metadata/tag/RECORD/content validation for the supported CPython 3.14 Linux x86_64 profile.
- `resolve_plugin_launch_spec` continues to use the application-selected Python interpreter with `-I -B`; its documented venv behavior intentionally discovers the application's site-packages. This legacy Tool behavior is unchanged.
- The Integration bootstrap now executes a manifest-declared script from the installed package and adds that package's entrypoint directory, package root, and prepared dependency directory. It uses `-I -S -B`, excluding site initialization and user/environment path injection.
- A package may now declare distinct Tool and Integration runtime entrypoints without changing the legacy package-level runtime contract.

**Remaining provisioning direction:** the pinned wheel inventory, offline structural validation, package-local materializer, install/update staging integration, and isolated package-owned import path are implemented. Remaining runtime work is to verify the accepted SearXNG wheel set and entrypoint against the actual WSL interpreter, then verify the configured endpoint and process IO. No source distributions, package setup hooks, build backends, package code, network resolver, or dependency download may run during install/update/startup. Existing legacy plugin launch behavior remains unchanged.

The selected SearXNG release provides concrete sizing evidence. Its `0.1.2` lockfile resolves the runtime closure, including `mcp[cli]` and `pyjwt[crypto]`, to 36 dependency wheels for Linux CPython 3.14 x86_64. Those wheels total approximately 11.24 MB; the separate `searxng-0.1.2-py3-none-any.whl` is approximately 26.4 KB. The largest selected dependency wheel is the `cryptography` wheel at approximately 4.7 MB. Thus the current outer-package limits (256 entries, 16 MiB per file, 64 MiB total uncompressed payload, and 64 MiB compressed archive) are sufficient for this specific WSL CPython 3.14 x86_64 payload profile. **No global archive-limit increase is justified by this package.** Cross-platform wheel coverage and the actual host's manylinux/glibc compatibility still require environment verification; nested wheel extraction has independent member and expanded-byte limits.

Evidence:
- [SearXNG 0.1.2 pyproject.toml](https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/pyproject.toml)
- [SearXNG 0.1.2 PyPI release files](https://pypi.org/project/searXNG/0.1.2/)

## 7. Implementation tasks

### Inspect and specify

- [x] Fetch and inspect the current implementations and focused tests for launcher, Bubblewrap, process connection, and mock Tool integration.
- [x] Document which low-level Bubblewrap/process primitives can be reused unchanged and which are plugin-protocol-specific.
- [x] Identify the smallest plugin-independent process-handle seam and implement the Integration-specific launch spec and sandbox command builder.
- [x] Define the general `.bvrplugin` runtime/dependency provisioning contract: declarative package metadata, pinned dependency artifacts, package-local isolation, no package install hooks/code, no network resolution, and transactional install/update behavior. Uninstall removes the package-local runtime with the package.
- [x] Evaluate the current archive limits against the SearXNG 0.1.2 Linux CPython 3.14 x86_64 runtime wheel set: 36 dependency wheels total approximately 11.24 MB, plus the 26.4 KB wrapper wheel; largest dependency wheel approximately 4.7 MB. Current outer-package limits are sufficient for this target profile; no global limit increase is justified. The nested wheel materializer still needs separate expanded-entry/byte bounds.
- [x] Add an optional Integration-component Python runtime declaration with a package-relative entrypoint and bounded wheel inventory, preserving the legacy package-level Tool runtime contract.
- [x] Verify declared Integration entrypoint/wheel files exist in the package and verify each wheel's SHA-256 during package inspection.
- [x] Define the Integration wheel archive contract and validate declared wheel filename/identity, CPython 3.14/Linux x86_64 compatibility tags, WHEEL/METADATA identity, RECORD SHA-256/size integrity, safe member paths/types, startup customization rejection, supported data schemes, and independent per-wheel plus aggregate expanded-size/member-count limits. This is inspection only: no extraction or package code execution occurs.
- [x] Implement bounded offline wheel materialization into the package-local dependency directory and connect it to install/update staging. The installed package uses the single application-managed interpreter and does not import betterVRAMd `.venv` packages or dependencies from other packages.
- [x] Update the trusted Integration bootstrap to execute the package-owned component entrypoint with the application-managed interpreter and only the selected package's prepared dependencies. Verify isolated interpreter flags and import paths. The existing plugin bootstrap intentionally retains its application-venv behavior.
- [x] Audit the pinned SearXNG 0.1.2 source contract: `searxng/__main__.py` imports and invokes `searxng.main()`; `--instance-url`, `--transport=stdio`, `--timeout=30`, and `--log-level=WARNING` are accepted; logging is explicitly directed to stderr and the MCP STDIO transport owns stdin/stdout.
- [x] Add the CLI package builder and focused package/CLI tests; user confirmed 49 tests passed across the builder, CLI application, and package-inspection suites.
### Managed SearXNG engine service work

The upstream reference installer is not suitable for Toolbox package installation: it expects privileged OS package installation, a dedicated system user, a source checkout, a separate virtual environment, pip installation, and service configuration. The package must use a user-scoped runtime instead. The official minimal settings allow Valkey to remain disabled, so it is not an additional dependency for this local profile.

Required implementation tasks:
- [ ] Extend the manifest/component contract with a declarative managed-service component (or an equivalent generic component runtime contract) that can be a dependency of an Integration. Do not model the HTTP engine as an MCP server.
- [ ] Reuse the application-managed Python interpreter and offline package-local wheel materializer for the service runtime. Generalize runtime validation/materialization only where the service contract requires it.
- [ ] Define a bounded, application-owned service launch contract: package-relative Python entrypoint, generated package-owned settings, loopback-only bind, dynamically allocated port, and no package-provided shell commands or install/start hooks.
- [ ] Add application-owned readiness probing, process exit observation, stop/reap, and dependency ordering so the engine is ready before the MCP wrapper starts and is stopped only after its dependants release it.
- [ ] Keep generated settings/state outside replaceable package payload where persistence is required; package updates must stage the new runtime and preserve configuration/state.
- [ ] Make the CLI builder include declared engine source/build artifacts and all pinned wheel payloads, and validate the final package through the existing installer inspector without executing package code.
- [ ] Build and install the single Web Search `.bvrplugin` through Toolbox, then verify engine startup/readiness, MCP startup/handshake, a real search call, and clean stop/uninstall.

Upstream references:
- https://docs.searxng.org/admin/installation-searxng.html
- https://docs.searxng.org/admin/installation-scripts.html
- https://docs.searxng.org/admin/settings/settings_server.html
- https://docs.searxng.org/admin/settings/settings_valkey.html

- [ ] Build the actual Web Search `.bvrplugin` from its source directory, then install it through the normal Toolbox UI and verify that Toolbox provisions the SearXNG engine and wrapper runtimes together.
- [ ] Execute the installed engine and wrapper under their managed runtime/sandbox boundaries and verify engine readiness, MCP STDIO handshake, stderr separation, tool discovery/call, and clean shutdown. Source inspection and launch-spec fixture coverage do not substitute for this runtime verification.
- [ ] Confirm the exact mount and network policy needed for the wrapper to reach the package-managed local SearXNG engine. Preserve the existing coarse-network-policy limitation in documentation.

### Implement

- [x] Define the package-owned `IntegrationLaunchSpec` and trusted launcher: the application selects the shared interpreter, while the entrypoint, working directory, and prepared dependency directory are resolved from the installed package.
- [x] Extract the shared Bubblewrap namespace/mount/environment command assembly used by both plugin and Integration builders. Reuse the existing parent-guard thread for process ownership/reaping.
- [x] Provide separate stdin/stdout/stderr ownership suitable for a future MCP STDIO client.
- [x] Ensure stderr cannot block the child when diagnostics are not actively consumed; retain the existing tail-diagnostics behavior.
- [x] Ensure unexpected process exit is observable by the owning connection.
- [x] Provide graceful stop and kill/reap escalation, with deterministic pipe cleanup.
- [x] Keep launch policy application-owned and reject Integration policies that grant child-process execution.
- [x] Keep plugin launch and runtime paths behaviorally unchanged. The focused plugin sandbox/process/chat regression set passed (68 tests).

### Test

- [x] Unit-test generic process launch input validation and Integration-specific executable/instance URL/STDIO argv construction. This validates generated argv, not the installed wrapper artifact.
- [x] Add manifest-runtime-to-launch-spec resolution for package-owned entrypoints, including safe relative path, symlink, and package-local dependency checks. The SearXNG `searxng/__main__.py` path and explicit STDIO arguments are covered by a focused fixture test.
- [x] Unit-test that stdout and stderr remain separate and stdin is writable.
- [x] Unit-test early child exit, stderr output, pipe closure, graceful termination, forced SIGTERM-to-SIGKILL escalation, and reaping (8 process tests passed).
- [x] Unit-test denied and granted network namespace behavior using the existing coarse network policy, without claiming endpoint-specific isolation.
- [x] Add a real WSL/Bubblewrap smoke test that imports a fixture dependency from the package-local dependency directory. The user ran the focused regression set including this test: 116 passed.
- [x] Keep and run existing plugin sandbox tests, including the generated mock Tool end-to-end fixture (68 passed).
- [ ] Do not add timeouts to Tool tests as a side effect of this slice.

### Implementation checkpoint: managed Service component foundation

Manifest version 1 now recognizes a third component type, `service`, alongside `tool` and `integration`. A Service is a package-owned runtime dependency, not a model-facing Tool and not an Integration instance. It requires the same constrained Python runtime declaration used by Integrations: a package-relative `.py` entrypoint and a bounded inventory of pinned wheel artifacts with SHA-256 digests. It cannot declare shell commands or install hooks.

The component catalog includes Service records in the same dependency graph. A Service remains blocked until the application supplies its reference in the runtime-ready snapshot; an Integration depending on it remains blocked until that runtime state is healthy. This avoids treating a merely enabled but stopped engine as available. Integration instance validation and selection remain Integration-only. Existing install and update staging already collect runtime wheel declarations across all components, and the CLI package builder already computes omitted wheel hashes for every component runtime; the new tests lock those shared paths to Service payloads.

This checkpoint establishes the declarative component and offline payload contract only. It does **not** yet launch the Service, generate SearXNG settings, allocate its loopback endpoint, perform readiness checks, or own its runtime lifecycle. Those are the next implementation steps in this slice.

### Implementation checkpoint: SearXNG package entrypoint contract

The selected wrapper was audited at the accepted upstream source commit `7d22476b84374896ac1e0ec4745dae9a25ec512f`:

- Its declared console script is `searxng = searxng.__init__:main`, but the wheel materializer intentionally rejects wheel `scripts/` payloads. The package-owned `integration.py` imports `main` from the bundled `searxng` source package and invokes it.
- `main()` accepts `--instance-url`, `--timeout`, `--log-level`, and `--transport`. The STDIO launch contract is the package entrypoint followed by `--instance-url=<configured endpoint>`, `--transport=stdio`, `--timeout=30`, and `--log-level=WARNING`.
- The wrapper explicitly configures application logging to `sys.stderr`; its STDIO transport uses the MCP SDK's `stdio_server()` streams for protocol input/output. This is the required separation for an MCP client.
- The package's default transport is already STDIO, but the launch arguments make the intended transport explicit. The endpoint remains Integration instance configuration, not a package hard-code or a secret.
- `resolve_integration_launch_spec` now converts the validated component runtime declaration into the package-owned launch spec. It checks the package-relative Python entrypoint and prepared dependency directory, rejects symlinked path components, and accepts only application-supplied argument vectors.

Upstream evidence at the pinned commit:
- `pyproject.toml`: https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/pyproject.toml
- `searxng/__main__.py`: https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/searxng/__main__.py
- `searxng/__init__.py`: https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/searxng/__init__.py
- `searxng/server.py`: https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/searxng/server.py

This is source-level launch-contract verification plus fixture coverage. It is not yet a run of the actual installed `.bvrplugin` payload. That runtime check remains open until the package artifact and a configured SearXNG endpoint are exercised through the application.
### Implementation checkpoint: package-owned Integration launch and import isolation

The launch contract now targets the installed Integration component rather than an application-runtime console script:

- `IntegrationLaunchSpec` carries the application-selected interpreter, the installed package root, package-owned entrypoint/argv, package-local dependency directory, and package working directory.
- Bubblewrap mounts the trusted application bootstrap package, the shared interpreter runtime, and the selected Integration package read-only. The package-owned entrypoint and working directory must resolve inside that installed package; the dependency directory must resolve inside the package as well.
- The Integration bootstrap starts with `-I -S -B`. It loads trusted application sandbox modules before applying Landlock/seccomp, then restores only the interpreter's non-site standard-library paths and adds the selected package's entrypoint directory, package root, and prepared dependency directory.
- It does not add the application's `.venv/site-packages`, user site-packages, `PYTHONPATH`, an arbitrary current working directory, or another package's dependency directory to the Integration import path. Package source directories are available so the entrypoint can import its own sibling modules. The legacy Tool plugin bootstrap is unchanged.
- The Integration entrypoint is run in-process with `runpy` after the existing Landlock/seccomp controls are installed. No plugin identity or credential/status handshake is introduced.
- The real Bubblewrap smoke fixture imports a private dependency from the package-local dependency directory, exercising the new path under the actual sandbox when host prerequisites are available.

The user ran the focused regression set including `tests/test_plugin_integration_launch.py`: 116 passed. The installed SearXNG package/endpoint invocation remains an environment-verification task.

### Implementation checkpoint: Integration sandbox launch

This increment added `IntegrationLaunchSpec`, `build_integration_sandbox_bootstrap_argv`, `build_integration_bubblewrap_command`, and `LinuxBubblewrapIntegrationLauncher`. The launch spec now represents the installed package rather than an application-runtime console script.

- `IntegrationLaunchSpec` now carries the application-selected absolute Python interpreter plus the installed package root, package-owned entrypoint/argv, package-local dependency root, and working directory. The package root is mounted read-only alongside the interpreter runtime and trusted application bootstrap package.
- The Integration bootstrap runs with `-I -S -B`, imports trusted application sandbox modules before applying Landlock/seccomp, then restores the interpreter-only standard-library search path and adds only the selected package's entrypoint directory, package root, and prepared dependency directory. It executes the package-owned entrypoint in-process with `runpy`, so the Integration does not need child-process execution after seccomp is applied.
- The Integration path has no plugin ID, credential socket, status handshake, or plugin JSON-RPC behavior. The legacy plugin bootstrap remains unchanged and continues to use its existing application-venv runtime behavior.
- The real Bubblewrap smoke test now imports a fixture module exclusively from the package-local dependency directory. It verifies the new import path in the actual sandbox when the host prerequisites are available; the packaged SearXNG artifact and configured endpoint still require environment verification.
- Bubblewrap namespace, mount, environment, resource-limit, and process-exec argument assembly is now shared by the existing plugin builder and the Integration builder. Plugin-specific mount grants, bootstrap validation, and credential/status descriptor handling remain in the plugin path.
- The Integration launcher uses the existing sandbox prerequisite probe and the same Bubblewrap parent-guard process ownership primitive. Network access remains the existing coarse policy switch.
- Focused tests cover trusted argv, mount construction, network policy, and process-execution denial. The real WSL/Bubblewrap smoke test has been upgraded to import a package-local dependency; local execution of that updated test is pending. The installed SearXNG 0.1.2 artifact and configured endpoint still require environment verification.

### Implementation checkpoint: process ownership seam

The first implementation increment adds `vramd/plugins/integration_process.py` and exposes the generic `spawn_with_parent_guard` primitive from `linux_launcher.py`.

- Integration subprocesses receive independent stdin/stdout pipes and a temporary-file-backed stderr stream, so unread diagnostics cannot block the child.
- The process handle exposes PID, poll/wait, diagnostic-tail retrieval, graceful terminate with kill/reap escalation, and explicit stream closure.
- Launch inputs require an absolute executable and working directory, an argv sequence, and NUL-free environment/arguments. No shell or PATH lookup is used.
- The existing plugin launcher continues to use its original private helper and credential/status handshake. The public helper is a thin shared entry point over the same parent-guard implementation.
- This increment is a process-handle foundation only. It does **not** yet build Bubblewrap argv, apply Landlock/seccomp, mount the trusted runtime, or verify the SearXNG executable. Direct-child tests exercise the handle contract, not sandbox activation.

#### Install/update staging integration

- [x] Prepare Integration dependencies inside fresh-install staging before the final directory rename.
- [x] Prepare Integration dependencies inside update staging before quarantining/replacing the old package.
- [x] Translate runtime preparation errors into the existing install/update error types so the existing cleanup and rollback paths remain in control.
- [x] Deduplicate wheel artifacts shared by multiple Integration components within one package.
- [x] Add failure-injection coverage proving an Integration runtime preparation failure leaves the existing install and registry untouched, and leaves no fresh-install staging directory behind. Focused local test execution remains pending.

### Implementation checkpoint: package-local wheel materializer

Added `vramd/plugins/runtime_materialization.py` with a filesystem-only materializer for a fresh package staging directory. It revalidates each staged wheel and its manifest SHA-256, then writes wheel files into the reserved package-local path `.bvrplugin-runtime/dependencies`. Only the supported `purelib`/`platlib` wheel data schemes are remapped into that dependency root.

The materializer:
- Uses the application's existing Python interpreter model; it does not bundle or create an interpreter.
- Does not invoke pip, setup hooks, package code, network resolution, or downloads.
- Rechecks staged wheel content before writing, rejects symlinked runtime destinations and unsafe source files, creates private directories/files, and refuses path collisions across wheels.
- Enforces the same per-wheel and aggregate inspection limits during preparation.
- Returns the prepared dependency directory used by the package-owned Integration launch spec. Install and update prepare it before publication; the trusted Integration bootstrap adds it to the process import path only for that package.

The materializer is now called by both `install_package` and `update_plugin_package` after the ordinary package members have been copied into the existing private staging directory and before the staged package is published. Runtime preparation failures abort the operation and clean the staging tree; update failures occur before the old package is moved to quarantine, so the existing installation and registry remain untouched. Wheel artifacts shared by multiple Integration components are deduplicated by package-relative path before preparation. The prepared dependency tree is therefore part of the same atomic package directory that is committed or rolled back.

### Implementation checkpoint: offline wheel inspection

The Integration component's declared wheel inventory is now inspected as part of package inspection, after the outer package member SHA-256 check. The new `vramd/plugins/wheel_validation.py` validator:

- Parses the wheel filename and requires a compatible CPython 3.14/Linux x86_64 tag. It accepts pure-Python `py3-none-any`, CPython 3.14 ABI wheels, compatible older CPython `abi3` wheels, and Linux x86_64/manylinux platform tags within the declared profile.
- Cross-checks the filename against the single `.dist-info` directory and the `Name`/`Version` values in `METADATA`.
- Checks `WHEEL` format/tag metadata and verifies every `RECORD` path, SHA-256 digest, and file size.
- Rejects unsafe paths, duplicate paths, links/special files, unsupported compression, `.pth` startup customizations, unsupported `.data` schemes, and script/bin/header payloads.
- Enforces independent per-wheel member, per-member expanded-size, total per-wheel expanded-size, and aggregate runtime-wheel member/expanded-size limits. Current aggregate limits are 16,384 members and 256 MiB expanded; per-wheel limits are 4,096 members and 128 MiB expanded, with a 32 MiB per-member limit.
- Does not extract files, import or execute package code, invoke pip, run setup hooks, resolve dependencies, or access the network.

This checkpoint does not yet materialize wheel files or prove that a platform-specific manylinux wheel's glibc floor is met by the actual WSL runtime. That host compatibility check belongs in the runtime-preparation/install staging step. Existing legacy Tool package runtime behavior is unchanged.

### Implementation checkpoint: Service source handoff

The package-owned SearXNG Service entrypoint no longer assumes an `engine/` directory is bundled inside the `.bvrplugin`. It requires an explicit `--engine-dir` supplied by the application from the published archive-backed Service provider. The API host factory resolves that committed provider, passes the source directory to the entrypoint, and grants the Service read-only access to the engine source while retaining its existing managed data/config directories. The Service source handoff tests and archive provisioning tests passed together (18 passed, 2026-12-20); `py_compile` passed for the API and Service entrypoint. The user still needs to rebuild the existing package output with `--force`, install it through Toolbox, and verify the actual installed Service runtime and endpoint.

## 8. Explicit non-goals

- MCP JSON-RPC framing, initialization, capability negotiation, request/notification handling, cancellation, or protocol shutdown. Slice 03.
- Integration instance selection, shared connection manager, leases, credential resolution, or Tool dispatch wiring. Slice 04.
- Web Search Tool schema, result normalization, model-facing Tool catalogue, or chat orchestration. Slices 04–05.
- Arbitrary package-defined shell commands, setup hooks, or unconstrained service supervisors. The managed Service contract remains declarative and application-owned.
- Generic arbitrary command execution from plugin manifests or user-controlled configuration.
- Refactoring plugin runtime lifecycle or changing the existing plugin JSON-RPC protocol.
- New sandbox primitives, endpoint-specific network filtering, or a broad security-policy redesign.

## 9. Acceptance criteria

- An application-owned caller can launch the pinned SearXNG MCP server as a local STDIO subprocess through the existing WSL/Linux Bubblewrap substrate.
- The launcher resolves the Integration implementation from the installed, registered `.bvrplugin` component payload. It does not use the plugin Python entrypoint contract, `PluginProcessHost`/`PluginRuntimeService`, plugin initialization or status handshake, plugin credential channel, or plugin JSON-RPC.
- Child stdin/stdout/stderr have the required separate ownership and can support an MCP STDIO client in the next slice.
- Child exit, graceful shutdown, forced termination, pipe/thread cleanup, and reaping are deterministic and test-covered.
- Existing plugin launch behavior and the generated mock Tool end-to-end sandbox fixture remain unchanged and passing.
- No second sandbox implementation or duplicate generic process supervisor is introduced.
- The Web Search Tool, SearXNG MCP Integration, and SearXNG engine Service are delivered in one self-contained `.bvrplugin`; Toolbox prepares all declared runtime dependencies from package payload using application-owned provisioning, with no separate user installation, application `.venv` dependency, package code execution during installation, or network package resolution/download.
- The Service is not exposed as a Tool or Integration instance. The MCP Integration declares the Service as a component dependency and cannot start until the engine is ready.
- Toolbox owns engine process startup, readiness, stop/reap, update, and uninstall. The package supplies only a validated Python entrypoint and offline wheel payload, never arbitrary launch commands.
- Sandbox permissions remain application-resolved and no broader network/filesystem/process access is silently introduced.
- Permanent architecture documentation is updated only if the delivered process seam changes or clarifies an existing documented contract; temporary implementation progress stays in this slice.

## 10. Progress

- [x] Slice 01 accepted: `searXNG==0.1.2`, AGPL-3.0-or-later.
- [x] Inspect current launcher/process contracts and focused direct callers/tests.
- [x] Finalize the generic process-handle seam from repository evidence.
- [x] Implement the Integration-specific Bubblewrap command/context and Landlock/seccomp bootstrap path.
- [x] Verify the real WSL/Bubblewrap smoke test and existing plugin sandbox regression tests, including the generated mock Tool fixture.
- [x] Verify Integration process shutdown escalation and reaping (8 passed).
- [x] Define the general `.bvrplugin` runtime/dependency contract, verify Integration entrypoint and wheel inventory/hash declarations, and add offline structural wheel inspection. No manual install, package setup hooks, network resolution, or betterVRAMd `.venv` dependency is permitted.
- [x] Add the declarative `service` component type with a constrained package-owned Python runtime; include Services in the shared component dependency graph without exposing them as Integrations or model-facing Tools.
- [x] Add the application-owned `ManagedServiceHost` lifecycle seam: dynamic loopback port allocation, HTTP readiness before endpoint publication, early-exit observation, and stop/reap. This is a reusable lifecycle primitive, not yet wired to the SearXNG component or application startup ordering.
- [x] Add the native MCP STDIO client foundation (`initialize`, `notifications/initialized`, `tools/list`, and `tools/call`) over the existing IntegrationProcess streams. Its protocol fixture tests are added, but real-wrapper acceptance remains pending.
- [x] Confirm package build and install/update staging already process runtime wheel declarations for all component types; add package-builder coverage for Service wheel hashing.
- [x] Add the package-owned SearXNG Service entrypoint and atomic loopback-only settings generator in `packages/web-search/service.py`, plus the wrapper Integration entrypoint in `packages/web-search/integration.py`.
- [x] Add reproducible package-authoring preparation in `packages/web-search/prepare.py`: pinned engine/wrapper source revisions, resolver-produced binary wheel closure, generated manifest, and wheel SHA-256 declarations. The user still needs to run this authoring step on the target WSL Python 3.14 environment.
- [x] Wire `ManagedServiceHost` to the SearXNG Service entrypoint, package data directory, published Toolbox-managed engine source, and application-resolved launch policy. The API resolves the committed archive-backed provider, passes its source directory as `--engine-dir`, and grants read-only access to that source. User validation: 18 focused Service entrypoint/archive tests passed; API and Service entrypoint compile checks passed (2026-12-20).
- [ ] Implement dependency-ordered Service/Integration startup and deterministic Service stop/reap, update, and uninstall lifecycle.
- [x] Implement and transactionally stage the package-local dependency materializer. Fresh install and update prepare the dependency tree inside staging; injected preparation failures are covered for both paths. Focused local regression tests passed (69 tests).
- [ ] Verify that package update can replace payload and prepared runtime transactionally, preserving configuration/credentials and explicitly persistent data; verify uninstall removes managed runtime/dependencies.
- [ ] Build and install the prepared Web Search `.bvrplugin`; verify the packaged wrapper's exact launch invocation and real stdout/stderr behavior from the installed package payload.
- [ ] Confirm the configured local SearXNG endpoint is reachable with the intended existing Bubblewrap mount/network policy; document the coarse network grant accurately.
- [ ] Close Slice 02 and create Slice 03 only after acceptance.

## 11. References

- [Parent task and repository audit](TB_INTEGRATION_CONNECTIONS_TEMP.md)
- [Slice 01 — SearXNG MCP server selection](TB_INTEGRATION_CONNECTIONS_SLICE_01_MCP_SERVER_SELECTION_TEMP.md)
- Existing plugin sandbox and process implementation paths listed in §3.
