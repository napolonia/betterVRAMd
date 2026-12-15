# betterVRAMd P6 Implementation Slice 24: Application Plugin Runtime Integration

**Status:** Implemented and focused user validation passed, including enabled-mode application runtime acceptance on WSL  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 23 Linux sandbox launch path

## Goal

Connect the validated plugin process host and Linux Bubblewrap launcher to application-owned lifecycle management without weakening the sandbox boundary or enabling plugin execution implicitly.

Slice 23 provides the enforcement primitives and concrete Linux launcher. Slice 24 makes them usable by the application, with explicit configuration, application-owned paths and policies, lifecycle supervision, API integration, and shutdown cleanup.

## Entry criteria from Slice 23

- Real WSL Bubblewrap acceptance tests: **25 passed in 2.19s**, including filesystem/network/process denial and process-tree cleanup.
- Cgroup-focused launcher suite: **26 passed in 1.31s**, including delegated-controller checks, memory/process limit setup, cgroup.kill behavior, and fail-closed launcher behavior.
- Cgroup tests use controlled fixtures. A real delegated cgroup v2 acceptance run on WSL remains unverified.

## Security and lifecycle invariants

1. **Disabled by default.** Plugin process execution must remain unavailable unless an explicit application configuration switch enables it. Package install, update, discovery, configuration, and credential management remain usable while runtime execution is disabled.
2. **No unsandboxed fallback.** Unsupported platforms, unavailable Bubblewrap/namespace support, missing Landlock/seccomp, invalid paths, invalid policy, and unavailable configured cgroup enforcement all fail closed.
3. **Application-owned launch inputs.** The app supplies the Python interpreter, application package/runtime roots, plugin installation root, private plugin data/workspace roots, environment allowlist, sandbox policy, and optional delegated cgroup root. Plugin metadata cannot choose these values.
4. **Authoritative registry.** Every launch resolves the current registered installation and revalidates the installed manifest and runtime entrypoint. No caller-supplied path or unregistered package may be launched.
5. **Explicit policy.** The initial runtime policy must be restrictive and include only the exact package/data/workspace grants required by the launcher. No network, process execution, environment, device, clipboard, desktop, or host filesystem grants are inferred.
6. **Single host per plugin.** Concurrent start requests cannot create duplicate processes. State reads must refresh unexpected exits.
7. **Transactional startup.** A host is published as running only after sandbox launch, PID-bound credential-channel authentication, and plugin protocol initialization succeed.
8. **Deterministic shutdown.** API/server shutdown stops all plugin hosts with the existing graceful -> terminate -> kill escalation and closes every connection/resource.
9. **No implicit restart.** Unexpected plugin exits are reported; automatic restart is out of scope.
10. **Secrets stay out of process arguments/environment/logs.** Credential delivery continues exclusively through the authenticated private channel and existing credential store.

## Implemented so far

- Added `vramd/plugins/runtime_service.py` with one-host-per-plugin ownership, serialized lifecycle operations, registry-backed resolver use, restrictive package/data/workspace policy construction, safe status snapshots, credential-channel access, and deterministic stop/close behavior. A per-plugin mutation guard serializes package update/uninstall against concurrent starts. If cleanup cannot confirm a failed process has exited, the service blocks restart and package mutation rather than assuming it is safe.
- Added `PluginRuntimeService.from_application`, which constructs only the Linux Bubblewrap launcher when explicitly enabled. Unsupported platforms and initialization failures produce an unavailable service; no subprocess fallback exists.
- Hardened application interpreter resolution for virtual environments: preserve the configured `.venv/bin/python` launch path instead of replacing it with its resolved base-interpreter target. This retains Python's `pyvenv.cfg` discovery and venv `site-packages` semantics. The resolver independently verifies that both the launch path and resolved executable target are inside configured, read-only runtime roots, so the symlink cannot escape the mounted runtime view.
- Added disabled-by-default `[plugins]` configuration: `runtime_enabled`, private data/workspace directories, and an optional administrator-provided delegated cgroup root.
- Wired the runtime service into `BetterVRAMdAPI`, with GET runtime overview/per-plugin status and POST start/stop routes. Route bodies cannot supply commands, paths, environment variables, or policy grants. Package update/uninstall hold the service's per-plugin mutation guard so a concurrent start cannot race a package replacement.
- API shutdown stops all plugin hosts after request admission is closed and in-flight requests have drained. The service remains reusable if the API object is restarted.
- Added focused service and API tests for disabled defaults, fail-closed availability, restrictive policy, duplicate starts, failed initialization cleanup, safe status, route validation, start/stop dispatch, atomic package-mutation exclusion while a plugin is active, and fail-closed handling of an unreaped process.

## Planned implementation

### 1. Application-owned runtime service

Implemented in `vramd/plugins/runtime_service.py`. It owns:
- the authoritative registry and managed installation root;
- the Linux launch-context resolver;
- the capability-gated `LinuxBubblewrapPluginLauncher`;
- per-plugin `PluginProcessHost` instances;
- synchronization for start/stop/refresh/close;
- safe status snapshots that never expose credential material or internal paths.

The service must not create a launcher when runtime execution is disabled. On unsupported platforms or unavailable prerequisites, it reports an unavailable state and refuses start. It must not silently select a weaker launcher.

### 2. Application configuration and paths

Implemented config names: `plugins.runtime_enabled` (false by default), `plugins.data_directory`, `plugins.workspace_directory`, and optional `plugins.cgroup_root`. Private plugin subdirectories are created by the resolver with restrictive permissions. The app does not invent a cgroup root or delegate controllers.

### 3. API lifecycle surface

Implemented narrowly scoped plugin runtime operations:
- inspect runtime availability and per-plugin process state;
- start a registered plugin;
- stop a running plugin;
- stop all plugin processes during API shutdown.

All route inputs are identifiers only. The API must not accept executable paths, environment mappings, sandbox grants, cgroup paths, or arbitrary runtime commands. Existing plugin management endpoints remain independent of runtime enablement.

### 4. Tests

Add focused service/API tests for:
- disabled-by-default behavior and no launcher construction;
- unsupported platform/prerequisite failure with no process fallback;
- registry revalidation on every launch;
- private data/workspace path ownership and symlink rejection;
- duplicate/concurrent start prevention;
- failed initialization cleanup and state reporting;
- stop escalation and API shutdown cleanup;
- route validation and safe status serialization;
- credential delivery remaining bound to the exact running host;
- configured cgroup limits refusing launch if delegated enforcement cannot be prepared.

Use fake launcher/connection objects for service state-machine tests, plus existing real Bubblewrap acceptance tests as the OS enforcement evidence. Do not duplicate the broad sandbox test suite without a specific change.

### 5. Application interpreter and virtual-environment semantics

A configured Python interpreter path must be preserved as the execution path. In a virtual environment, `.venv/bin/python` may be a symlink to the base interpreter; resolving that symlink before launch bypasses the virtual environment's `pyvenv.cfg` discovery and can cause the plugin bootstrap to lose application-installed dependencies.

The runtime resolver therefore:
- verifies the resolved target is a real executable;
- rejects traversal and symlinked parent directories while allowing the final interpreter symlink;
- retains the original absolute interpreter path in the launch specification;
- requires both the preserved path and its resolved target to be contained by configured runtime roots.

The Bubblewrap runtime mounts must include both the venv root and the base interpreter's runtime root when they differ. Added a real Linux acceptance test that constructs `PluginRuntimeService.from_application`, starts a registry-installed plugin through Bubblewrap, verifies the plugin sees the application's `sys.prefix`, completes the JSON-RPC handshake, and stops cleanly. The test is now the enabled-mode application acceptance gate and must be run on the target WSL environment.

### 6. Documentation reconciliation

After implementation and user validation:
- reconcile Slice 24 implementation into `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`;
- update Slice 23's final status and preserve the real-cgroup caveat;
- keep this temporary implementation file as the active Slice 24 checklist until reconciliation is complete.

## Out of scope

- Windows AppContainer launcher.
- Automatic plugin restart or crash recovery.
- Plugin UI/marketplace changes.
- Arbitrary plugin permission editing UI.
- Dynamic sandbox-policy editing through the API.
- Enabling plugin runtime by default.
- Claiming cgroup resource enforcement on WSL without a real delegated-cgroup acceptance run.

## Acceptance gate

Slice 24 is complete only when:
- application runtime service is wired to the API lifecycle;
- runtime execution is disabled by default and cannot fall back to an unsandboxed subprocess;
- start/stop/status and application shutdown paths are covered by focused tests;
- user-run focused service/API tests pass;
- the existing real Bubblewrap acceptance tests remain green.



## Validation checkpoint

User-run validation before the interpreter-path hardening:
- Runtime service + host lifecycle: **34 passed**.
- Plugin runtime API selection: **15 passed**.
- CLI configuration: **14 passed**.

After that checkpoint, virtual-environment interpreter handling was hardened and the enabled application runtime acceptance test was added. User then ran the expanded focused suite: **56 passed in 2.76s**. This includes the real enabled-mode acceptance test, which completed rather than being skipped.

## Focused validation

Run after pulling the implementation commits:

```bash
.venv/bin/python -m pytest \
  tests/test_plugin_runtime.py \
  tests/test_plugin_linux_sandbox_launcher.py \
  tests/test_plugin_runtime_service.py \
  tests/test_plugin_host.py -q
.venv/bin/python -m pytest tests/test_api_server.py -k 'plugin_runtime or plugin_package_mutations or plugin_api' -q
.venv/bin/python -m pytest tests/test_cli_config.py -q
```

Also run syntax checks:

```bash
.venv/bin/python -m compileall -q \
  vramd/plugins/runtime.py \
  vramd/plugins/linux_sandbox_launcher.py \
  vramd/plugins/runtime_service.py \
  vramd/api/server.py \
  vramd/core/config.py
```

- [x] Runtime service and host lifecycle tests pass.
- [x] Virtual-environment interpreter path and runtime-root containment tests pass.
- [ ] Runtime API route and active-package-mutation guard tests pass.
- [ ] Config parsing/default tests pass.
- [x] Existing real Bubblewrap acceptance tests remain green.
- [x] Enabled application runtime starts, handshakes, verifies venv `sys.prefix`, and stops cleanly on WSL.
- [x] Review runtime startup/shutdown behavior through the real enabled-mode acceptance test on WSL.
