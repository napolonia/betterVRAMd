# Integration Connections — Slice 02: Integration Subprocess Launch (Temporary)

**Status:** Implementation and installed-runtime acceptance complete; package update/uninstall transaction verification is deferred to Slice 06. This slice owns the application-managed runtime foundation for the local SearXNG engine Service and MCP STDIO Integration process, including the native MCP STDIO client foundation.
**Parent:** [Integration Connections and Lifecycle](TB_INTEGRATION_CONNECTIONS_TEMP.md)
**Previous slice:** [Slice 01 — SearXNG MCP server selection](TB_INTEGRATION_CONNECTIONS_SLICE_01_MCP_SERVER_SELECTION_TEMP.md) (accepted)
**Branch:** `vmm-sleep-wake`

## 1. Objective

Provide the smallest reusable application-owned process-launch and lifetime boundary needed to run the selected Python MCP server as a local STDIO child under the existing WSL/Linux Bubblewrap sandbox.

The Web Search Tool, SearXNG MCP Integration, and managed SearXNG engine dependency are declared together in one `.bvrplugin`. The package contains authored component entrypoints, requirements inputs, generated provider lockfiles, and pinned source-archive metadata; it does not bundle third-party wheels or the SearXNG source tree. At install time, Toolbox acquires the declared wheel/source artifacts, verifies their hashes, and provisions the provider-isolated Python environments and managed Service source location. The user must not install a separate endpoint, prepare Python environments, or add dependencies to the application's `.venv`. Toolbox owns acquisition, verification, provisioning, startup, readiness, and cleanup. It does not execute package setup scripts, arbitrary install-time commands, or package code during installation. This is a generic `.bvrplugin` capability, not a SearXNG-specific installer. The package builder, Installation Manager provider provisioning, Integration launch contract, and managed Service runtime foundation are implemented. The installed-package real search has since been verified; package update/uninstall transaction checks are deferred to Slice 06.

The Integration process is application-managed, but its implementation belongs to the installed package. It must remain independent of the plugin Tool process protocol, plugin credentials/status handshake, and betterVRAMd plugin JSON-RPC protocol. Reuse the existing OS sandbox and process supervision primitives wherever their contracts fit.

This slice establishes process creation, stdin/stdout/stderr ownership, exit observation, and deterministic termination. The native MCP STDIO client and persistent connection lifecycle were implemented in subsequent Integration work and are now exercised by the successful installed-package real-model search.

## 2. Fixed decisions and constraints

- Selected MCP server: `danchev/searXNG`, PyPI package `searXNG==0.1.2`, AGPL-3.0-or-later accepted by the user for this separate local dependency.
- First transport: local STDIO.
- SearXNG engine is a package-managed local HTTP service dependency. Toolbox must install/provision and manage its lifecycle; the MCP wrapper is a separate Integration process that connects to it.
- The `.bvrplugin` declares the wrapper and engine Python requirements through provider lockfiles and declares the pinned engine source archive with its SHA-256 digest. Toolbox acquires and verifies those artifacts during installation, then provisions provider-isolated Python environments and the managed Service source. Package code is never executed as an installation hook.
- Launch the wrapper using an explicit executable and argument vector, including the configured `--instance-url` and explicit STDIO transport. Do not rely on the wrapper's public default endpoint.
- Child stdin/stdout are reserved for the future MCP protocol stream. Child stderr is diagnostic output and must remain separate.
- Reuse the current WSL/Linux Bubblewrap, Landlock, seccomp, process ownership, status/diagnostic, and reaping implementation where compatible.
- Do not change the existing plugin launch contract or regress the mock Tool end-to-end sandbox fixture.
- Do not add a second sandbox implementation, second process supervisor, arbitrary runtime framework, Node/npm support, or new network-policy subsystem.
- The current sandbox's network grant is coarse-grained. Record and use the existing policy mechanism; do not claim it restricts access to only the configured SearXNG endpoint.
- A directly launched Python wrapper should not require permission to spawn child processes.

## 3. CLI package authoring

A package builder is now available through `vramd toolbox package SOURCE_DIR --output FILE`. It gathers the declarative source tree, generates provider lockfiles from declared requirements, calculates missing pinned Service archive digests, builds a deterministic ZIP-based `.bvrplugin`, and runs the completed archive through `inspect_package` before publishing it. It excludes repository/virtual-environment/cache directories and the generated `.bvrplugin-runtime` tree, rejects symlinks and special files, and never executes package code or setup hooks. Existing output requires `--force`.

The builder creates the archive only; it does not install it or execute any component. For declared Python providers, the builder resolves the package's requirements inputs into hash-pinned lockfiles and includes those lockfiles in the archive. For a pinned Service source archive, it calculates and records the archive SHA-256 in the manifest. The authored workspace is not mutated, and no separate preparation script is part of the package. Toolbox later acquires and verifies the locked wheels and source archive during the Installation Manager transaction.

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
4. **Not reusable as-is:** `LinuxPluginRPCConnection` implements the betterVRAMd plugin JSON-RPC contract, including rejecting server-initiated methods. MCP STDIO uses its own separate protocol client, implemented in the later Integration work and kept outside the plugin protocol.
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

Package and launch details to validate against the pinned 0.1.2 wrapper source and Toolbox-managed engine source:

- Distribution: `searXNG==0.1.2`.
- Console command: `searxng`.
- Required arguments: explicit `--instance-url=<configured-base-url>`; explicit `--transport=stdio`.
- Optional timeout/log level may be configured only if needed; default logging is WARNING and diagnostics are written to stderr.
- STDIO protocol traffic must remain the only content on stdout.
- The wrapper calls the SearXNG `/search` endpoint and requires JSON output enabled on that instance.
- Wrapper source pin: `danchev/searXNG@7d22476b84374896ac1e0ec4745dae9a25ec512f`.
- Engine source pin: `searxng/searxng@d370bd309721f54f4548c93c13fc2161153c4634`.

The Integration launch path uses the manifest-declared package-relative Python entrypoint with the verified provider-isolated Python environment selected by Toolbox. The trusted bootstrap uses only that provider's validated purelib/platlib directories, excluding application site-packages, user site-packages, arbitrary `PYTHONPATH`, and other providers. The application supplies the Service endpoint through the generic provider-ID endpoint map. Real installed-package execution was subsequently verified by the successful model-driven Web Search acceptance.

### Runtime strategy decision (2026-12-19)

**Accepted:** use the one Python interpreter managed by betterVRAMd, with a provider-isolated environment for each declared Python runtime provider. Do not bundle another interpreter with each `.bvrplugin`. The package declares requirements and receives generated hash-pinned provider lockfiles; Toolbox acquires and materializes those wheels into the managed provider environment. A process must not import dependencies from the betterVRAMd application site-packages, user site-packages, arbitrary `PYTHONPATH`, or another provider.

The implemented provider-backed runtime boundary is:

1. The Installation Manager resolves and verifies the required Python provider, stages its wheel closure, and publishes a provider-owned environment. The environment uses the application's existing interpreter rather than bundling another interpreter.
2. The application resolves the installed Integration component and its committed Python provider requirement, then launches the trusted Integration bootstrap with isolated interpreter flags.
3. The bootstrap starts with trusted application bootstrap code and standard-library paths, then adds only the selected provider's validated purelib/platlib directories plus the selected package's entrypoint and package root.
4. The Integration's working directory, entrypoint, provider environment, and Service endpoint map are resolved from installed package metadata and committed provider state, not from package-supplied shell commands.
5. The existing Tool plugin runtime remains unchanged. This is a separate, explicit Integration runtime path. The package-local wheel materializer remains a compatibility path for declarations that still use package-carried wheel inventories.

The Installation Manager's wheel provider is the application-owned provisioning boundary. It acquires only artifacts listed in the generated lockfile, verifies SHA-256 and wheel metadata, and materializes them into a provider-isolated environment without invoking pip, setup hooks, build backends, package code, or a network resolver during installation. The separate package-local wheel materializer remains implemented for legacy package-carried runtime declarations; it is not the Web Search provider path.

Provider acquisition and publication belong inside the Installation Manager's journaled install transaction. The package/provider graph is committed only after package payload staging, wheel verification/environment publication, and pinned Service archive publication succeed. Provider rollback removes only transaction-owned staging or published artifacts. Updates and shared-provider changes are coordinated by the Installation Manager transaction; the current package update path stops active Integration processes before replacing package payload. Configuration, credentials, and explicitly persistent component data remain governed by their existing external stores and retention rules.

The interpreter version and platform/ABI are part of each Python provider's compatibility contract. The first supported target is the existing WSL/Linux x86_64 CPython 3.14 runtime. A provider lockfile that does not resolve to a compatible complete wheel set must fail provider staging clearly rather than silently fall back to application dependencies.

### Package lifecycle and runtime audit (2026-12-19)

The package lifecycle provides the transaction boundary used by package-owned runtime preparation:

- Package install stages the validated package payload and the Installation Manager stages each required Python provider and pinned Service source archive. Publication and graph commit are journaled; package and provider artifacts are not treated as installed until their respective ownership records are committed.
- Package update stages and validates the replacement before switching the installed package. The API now stops active Integration subprocesses and releases their Service references before package mutation. The broader shared-provider update transaction remains governed by the Installation Manager roadmap.
- Package uninstall stops active Integration subprocesses before package quarantine/removal. The committed dependency graph is then updated and unused Service/provider resources are released through their ownership-aware cleanup paths. Configuration and credentials follow the existing explicit retain/delete choice.
- The application lifecycle, rather than the low-level package file operations, owns process shutdown and ensures an Integration is not still using package or Service paths during mutation.

The manifest and launch contracts have been partially extended:

- Manifest v1 retains its optional package-level `runtime` declaration unchanged for legacy Tool plugins.
- Manifest v2 allows Integration and Service components to declare package-relative Python entrypoints and provider requirements. Their provider lockfiles are generated by the generic package command from declared requirements inputs; actual wheel artifacts are acquired by the Installation Manager, not embedded in the `.bvrplugin`.
- Package inspection verifies declared entrypoints, requirements/lockfile paths, and provider metadata. The Installation Manager verifies wheel identity, compatibility, and SHA-256 before publishing provider-isolated environments.
- `resolve_plugin_launch_spec` continues to use the application-selected Python interpreter with `-I -B`; its legacy Tool behavior is unchanged.
- The Integration bootstrap executes the manifest-declared script from the installed package with `-I -S -B`, adding only the selected provider's validated library directories and the package's entrypoint/package paths.
- A package may declare distinct Tool, Integration, and Service entrypoints without changing the legacy package-level Tool runtime contract.

**Current provider provisioning direction:** package-time lock generation and archive digest calculation are implemented. Toolbox installation acquires the exact wheel/source artifacts, verifies hashes, and publishes provider-isolated environments and managed Service source locations. No pip resolver, setup hook, build backend, package code, or package-authored installation command runs during installation or startup. The installed Web Search Service and Integration have since been exercised successfully through a real search. Existing legacy package-local runtime materialization remains unchanged for packages that still declare that compatibility path.

The selected SearXNG release's generated provider lock resolves the runtime closure, including `mcp[cli]` and `pyjwt[crypto]`, to 36 dependency wheels for Linux CPython 3.14 x86_64. Those wheels total approximately 11.24 MB; the `searxng-0.1.2` wrapper wheel is approximately 26.4 KB. The largest selected dependency wheel is the `cryptography` wheel at approximately 4.7 MB. These artifacts are acquired and installed by Toolbox into the provider-isolated runtime; they are not payload members of the `.bvrplugin`. **No global package archive-limit increase is justified by this dependency set.** Cross-platform wheel coverage and actual host manylinux/glibc compatibility still require environment verification.

Evidence:
- [SearXNG 0.1.2 pyproject.toml](https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/pyproject.toml)
- [SearXNG 0.1.2 PyPI release files](https://pypi.org/project/searXNG/0.1.2/)

## 7. Implementation tasks

### Inspect and specify

- [x] Fetch and inspect the current implementations and focused tests for launcher, Bubblewrap, process connection, and mock Tool integration.
- [x] Document which low-level Bubblewrap/process primitives can be reused unchanged and which are plugin-protocol-specific.
- [x] Identify the smallest plugin-independent process-handle seam and implement the Integration-specific launch spec and sandbox command builder.
- [x] Define the general `.bvrplugin` runtime/dependency provisioning contract: declarative package metadata, pinned provider artifacts, provider-isolated environments, no package install hooks/code, no package-time install or resolver execution, and transactional provider install/update behavior. Toolbox owns artifact acquisition and provider cleanup.
- [x] Evaluate the current archive limits against the SearXNG 0.1.2 Linux CPython 3.14 x86_64 runtime wheel set: 36 dependency wheels total approximately 11.24 MB, plus the 26.4 KB wrapper wheel; largest dependency wheel approximately 4.7 MB. Current outer-package limits are sufficient for this target profile; no global limit increase is justified. The nested wheel materializer still needs separate expanded-entry/byte bounds.
- [x] Add manifest-declared Integration Python entrypoints and provider requirements/lockfile declarations, preserving the legacy package-level Tool runtime contract. The bounded package-local wheel inventory remains supported as a compatibility path.
- [x] Verify declared Integration entrypoint/wheel files exist in the package and verify each wheel's SHA-256 during package inspection.
- [x] Define the Integration wheel archive contract and validate declared wheel filename/identity, CPython 3.14/Linux x86_64 compatibility tags, WHEEL/METADATA identity, RECORD SHA-256/size integrity, safe member paths/types, startup customization rejection, supported data schemes, and independent per-wheel plus aggregate expanded-size/member-count limits. This is inspection only: no extraction or package code execution occurs.
- [x] Implement bounded offline wheel materialization into the package-local dependency directory as a compatibility path and connect it to install/update staging. The current Web Search package instead uses Installation Manager provider-isolated Python environments and does not import betterVRAMd `.venv` packages or dependencies from other providers.
- [x] Update the trusted Integration bootstrap to execute the package-owned component entrypoint with the selected provider environment and only its validated library paths. Verify isolated interpreter flags and import paths. The package-local dependency path remains a compatibility mode, and the existing plugin bootstrap intentionally retains its application-venv behavior.
- [x] Audit the pinned SearXNG 0.1.2 source contract: `searxng/__main__.py` imports and invokes `searxng.main()`; `--instance-url`, `--transport=stdio`, `--timeout=30`, and `--log-level=WARNING` are accepted; logging is explicitly directed to stderr and the MCP STDIO transport owns stdin/stdout.
- [x] Add the CLI package builder and focused package/CLI tests; user confirmed 49 tests passed across the builder, CLI application, and package-inspection suites.
### Managed SearXNG engine service work

The upstream reference installer is not suitable for Toolbox package installation: it expects privileged OS package installation, a dedicated system user, a source checkout, a separate virtual environment, pip installation, and service configuration. The package must use a user-scoped runtime instead. The official minimal settings allow Valkey to remain disabled, so it is not an additional dependency for this local profile.

Required implementation tasks:
- [x] Extend the manifest/component contract with a declarative managed-Service component that can be a dependency of an Integration. The HTTP engine remains a Service, not an MCP server.
- [x] Reuse the application-managed interpreter through an Installation Manager Python runtime provider for the Service and Integration. The package-local wheel materializer remains a separate compatibility path.
- [x] Define a bounded, application-owned Service launch contract: package-relative Python entrypoint, generated package-owned settings, loopback-only bind, dynamically allocated port, and no package-provided shell commands or install/start hooks.
- [x] Add application-owned readiness probing, process exit observation, stop/reap, and dependency ordering. Integration activation starts the Service first; the Integration process retains its Service reference until exit/stop, and package mutation/shutdown stops the Integration before the Service.
- [x] Keep generated Service settings/state outside replaceable package payload in the managed component data/config directories; package updates preserve those external stores under the existing retention contract.
- [x] Make the generic CLI builder generate provider lockfiles from declared requirements and calculate missing pinned Service archive digests, then validate the final package through the existing inspector without executing package code. Toolbox acquires the actual wheels and source archive during installation.
- [x] Build and install the Web Search `.bvrplugin` through the user's CLI and Toolbox. User-confirmed runtime acceptance: the installed Web Search action completed a real search through the package-managed SearXNG engine and MCP STDIO Integration. The earlier installed start/stop check also confirmed clean Integration shutdown. Package update/uninstall transaction behavior remains deferred to Slice 06.

Upstream references:
- https://docs.searxng.org/admin/installation-searxng.html
- https://docs.searxng.org/admin/installation-scripts.html
- https://docs.searxng.org/admin/settings/settings_server.html
- https://docs.searxng.org/admin/settings/settings_valkey.html

- [x] Confirm the source-level mount and network policy needed for the wrapper to reach the package-managed local SearXNG engine: package and provider environment are read-only, the Integration receives only the declared Service endpoint map, and the existing coarse network grant is enabled when a Service endpoint is present. This does not provide endpoint-specific network filtering. Real WSL endpoint reachability was subsequently verified by the successful installed-package model-driven search.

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

- Its declared console script is `searxng = searxng.__init__:main`, but the provider environment is consumed through the package-owned `integration.py` entrypoint rather than a wheel `scripts/` executable. The entrypoint imports `main` from the Toolbox-installed provider environment and invokes it. The third-party wrapper wheel is acquired by Toolbox and is not bundled as source in the package.
- `main()` accepts `--instance-url`, `--timeout`, `--log-level`, and `--transport`. The STDIO launch contract is the package entrypoint followed by `--instance-url=<configured endpoint>`, `--transport=stdio`, `--timeout=30`, and `--log-level=WARNING`.
- The wrapper explicitly configures application logging to `sys.stderr`; its STDIO transport uses the MCP SDK's `stdio_server()` streams for protocol input/output. This is the required separation for an MCP client.
- The package's default transport is already STDIO, but the launch arguments make the intended transport explicit. The endpoint remains Integration instance configuration, not a package hard-code or a secret.
- `resolve_integration_launch_spec` now converts the validated component runtime declaration into the package-owned launch spec. It checks the package-relative Python entrypoint and prepared dependency directory, rejects symlinked path components, and accepts only application-supplied argument vectors.

Upstream evidence at the pinned commit:
- `pyproject.toml`: https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/pyproject.toml
- `searxng/__main__.py`: https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/searxng/__main__.py
- `searxng/__init__.py`: https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/searxng/__init__.py
- `searxng/server.py`: https://github.com/danchev/searXNG/blob/7d22476b84374896ac1e0ec4745dae9a25ec512f/searxng/server.py

This checkpoint was initially source-level launch-contract verification plus fixture coverage. The later installed-package model-driven Web Search acceptance described in the progress section closes the actual wrapper invocation and endpoint-reachability gap.
### Implementation checkpoint: package-owned Integration launch and import isolation

The launch contract now targets the installed Integration component rather than an application-runtime console script:

- `IntegrationLaunchSpec` carries the application-selected or provider-validated interpreter, installed package root, package-owned entrypoint/argv, selected dependency source (package-local compatibility directory or provider environment), and package working directory.
- Bubblewrap mounts the trusted application bootstrap package, the shared interpreter runtime, and the selected Integration package read-only. The package-owned entrypoint and working directory must resolve inside that installed package; the dependency directory must resolve inside the package as well.
- The Integration bootstrap starts with `-I -S -B`. It loads trusted application sandbox modules before applying Landlock/seccomp, then restores only the interpreter's non-site standard-library paths and adds the selected package's entrypoint directory, package root, and prepared dependency directory.
- It does not add the application's `.venv/site-packages`, user site-packages, `PYTHONPATH`, an arbitrary current working directory, or another package's dependency directory to the Integration import path. Package source directories are available so the entrypoint can import its own sibling modules. The legacy Tool plugin bootstrap is unchanged.
- The Integration entrypoint is run in-process with `runpy` after the existing Landlock/seccomp controls are installed. No plugin identity or credential/status handshake is introduced.
- The real Bubblewrap smoke fixture imports a private dependency from the package-local dependency directory, exercising the new path under the actual sandbox when host prerequisites are available.

The user ran the focused regression set including `tests/test_plugin_integration_launch.py`: 116 passed. The installed SearXNG package/endpoint invocation was subsequently verified by the successful real-model Web Search acceptance recorded below.

### Implementation checkpoint: Integration sandbox launch

This increment added `IntegrationLaunchSpec`, `build_integration_sandbox_bootstrap_argv`, `build_integration_bubblewrap_command`, and `LinuxBubblewrapIntegrationLauncher`. The launch spec now represents the installed package rather than an application-runtime console script.

- `IntegrationLaunchSpec` supports both the legacy package-local dependency root and the provider-backed mode. The current Web Search Integration uses the provider-validated interpreter and provider environment; the installed package and provider environment are mounted read-only alongside the trusted application bootstrap package.
- The Integration bootstrap runs with `-I -S -B`, imports trusted application sandbox modules before applying Landlock/seccomp, then restores the interpreter-only standard-library search path and adds only the selected package's entrypoint directory, package root, and prepared dependency directory. It executes the package-owned entrypoint in-process with `runpy`, so the Integration does not need child-process execution after seccomp is applied.
- The Integration path has no plugin ID, credential socket, status handshake, or plugin JSON-RPC behavior. The legacy plugin bootstrap remains unchanged and continues to use its existing application-venv runtime behavior.
- The real Bubblewrap smoke tests cover both package-local compatibility dependencies and provider-backed dependencies. The installed Web Search package and configured endpoint were subsequently verified through a successful real search.
- Bubblewrap namespace, mount, environment, resource-limit, and process-exec argument assembly is now shared by the existing plugin builder and the Integration builder. Plugin-specific mount grants, bootstrap validation, and credential/status descriptor handling remain in the plugin path.
- The Integration launcher uses the existing sandbox prerequisite probe and the same Bubblewrap parent-guard process ownership primitive. Network access remains the existing coarse policy switch.
- Focused tests cover trusted argv, mount construction, network policy, and process-execution denial. Real WSL/Bubblewrap smoke tests cover package-local compatibility and provider-backed launch. The installed SearXNG 0.1.2 provider environment and configured endpoint were subsequently verified through a successful real search.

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

The package-owned SearXNG Service entrypoint no longer assumes an `engine/` directory is bundled inside the `.bvrplugin`. It requires an explicit `--engine-dir` supplied by the application from the published archive-backed Service provider. The API host factory resolves that committed provider, passes the source directory to the entrypoint, and grants the Service read-only access to the engine source while retaining its existing managed data/config directories. The Service source handoff tests and archive provisioning tests passed together (18 passed, 2026-12-20); `py_compile` passed for the API and Service entrypoint. The package was subsequently built, installed through Toolbox, and verified through a successful installed-package real-model search.

## 8. Explicit non-goals

- Wiring the existing native MCP STDIO client to the managed Integration process, establishing the MCP session, managing capabilities/requests/notifications, cancellation, and protocol shutdown. Slice 03.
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
- The Web Search Tool, SearXNG MCP Integration, and SearXNG engine Service are declared in one `.bvrplugin`; Toolbox acquires the declared hash-pinned wheel/source artifacts and provisions their managed providers during installation, with no separate user installation, application `.venv` dependency, package code execution, or package-authored install hooks.
- The Service is not exposed as a Tool or Integration instance. The MCP Integration declares the Service as a component dependency and cannot start until the engine is ready.
- Toolbox owns engine process startup, readiness, stop/reap, update, and uninstall. The package supplies only a validated Python entrypoint, requirements/provider lock declarations, and pinned source-archive metadata, never arbitrary launch commands or install hooks.
- Sandbox permissions remain application-resolved and no broader network/filesystem/process access is silently introduced.
- Permanent architecture documentation is updated only if the delivered process seam changes or clarifies an existing documented contract; temporary implementation progress stays in this slice.

## 10. Progress

- [x] Slice 01 accepted: `searXNG==0.1.2`, AGPL-3.0-or-later.
- [x] Inspect current launcher/process contracts and focused direct callers/tests.
- [x] Finalize the generic process-handle seam from repository evidence.
- [x] Implement the Integration-specific Bubblewrap command/context and Landlock/seccomp bootstrap path.
- [x] Verify the real WSL/Bubblewrap smoke test and existing plugin sandbox regression tests, including the generated mock Tool fixture.
- [x] Verify Integration process shutdown escalation and reaping (8 passed).
- [x] Define the general `.bvrplugin` runtime/dependency contract, verify Integration entrypoint and provider lock declarations, and retain offline structural wheel inspection for compatibility packages. Package-time lock generation may resolve declared requirements; Toolbox installation acquires only the resulting hash-pinned artifacts. No manual dependency installation, package setup hooks, install-time package resolver, or betterVRAMd `.venv` dependency is permitted.
- [x] Add the declarative `service` component type with a constrained package-owned Python runtime; include Services in the shared component dependency graph without exposing them as Integrations or model-facing Tools.
- [x] Add and wire the application-owned `ManagedServiceHost` lifecycle: dynamic loopback port allocation, HTTP readiness before endpoint publication, early-exit observation, and stop/reap. The API resolves the committed archive-backed provider and starts its Service before activating a dependent Integration.
- [x] Implement the native MCP STDIO client (`initialize`, `notifications/initialized`, `tools/list`, and `tools/call`) over the IntegrationProcess streams and wire the Integration connection into the declared Tool dispatch path. Real-wrapper acceptance was subsequently demonstrated by a successful installed-package model-driven search.
- [x] Confirm package build and install/update staging already process runtime wheel declarations for all component types; add package-builder coverage for Service wheel hashing.
- [x] Add the package-owned SearXNG Service entrypoint and atomic loopback-only settings generator in `packages/web-search/service.py`, plus the wrapper Integration entrypoint in `packages/web-search/integration.py`.
- [x] Add generic package-time provider preparation to the CLI builder: resolve declared requirements into hash-pinned Python provider lockfiles and calculate the pinned Service archive digest. No `prepare.py` or package-workspace mutation is required; the user builds the archive through the CLI package command.
- [x] Wire `ManagedServiceHost` to the SearXNG Service entrypoint, package data directory, published Toolbox-managed engine source, and application-resolved launch policy. The API resolves the committed archive-backed provider, passes its source directory as `--engine-dir`, and grants read-only access to that source. User validation: 18 focused Service entrypoint/archive tests passed; API and Service entrypoint compile checks passed (2026-12-20).
- [x] Implement dependency-ordered Service/Integration startup and deterministic Service stop/reap, update, uninstall, and application-shutdown lifecycle. Integration startup acquires committed Service dependencies, injects a generic provider-ID endpoint map, and releases dependencies only after the Integration process exits or is stopped. Package update/uninstall stops active Integration processes before package mutation.
- [x] Retain the package-local dependency materializer as a compatibility path for package-carried wheel declarations. The Web Search Integration and Service use Installation Manager provider-isolated Python environments instead. Fresh install/update staging behavior for the compatibility path remains covered (69 tests).
- [ ] Verify that package update can replace payload and prepared runtime transactionally, preserving configuration/credentials and explicitly persistent data; verify uninstall removes managed runtime/dependencies.
- [x] Build/install the Web Search `.bvrplugin` and verify actual installed wrapper invocation and search-result delivery through the MCP STDIO path. The successful real-model call demonstrates functional STDIO request/response transport; the separate stderr diagnostic stream remains owned by the Integration process launcher.
- [x] Confirm the installed Integration reaches the configured local SearXNG endpoint under the Bubblewrap policy. This was initially blocked by missing resolver configuration; the narrow resolver mounts and matching Landlock grants fixed DNS, and the user confirmed a successful external search.
- [x] Close Slice 02 implementation/runtime acceptance. Transactional package update and uninstall verification remain explicitly assigned to Slice 06.

## 11. References

- [Parent task and repository audit](TB_INTEGRATION_CONNECTIONS_TEMP.md)
- [Slice 01 — SearXNG MCP server selection](TB_INTEGRATION_CONNECTIONS_SLICE_01_MCP_SERVER_SELECTION_TEMP.md)
- Existing plugin sandbox and process implementation paths listed in §3.
