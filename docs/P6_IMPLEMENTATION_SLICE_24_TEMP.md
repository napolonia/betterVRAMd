# betterVRAMd P6 Implementation Slice 24: Application Plugin Runtime Integration

**Status:** Planning baseline, implementation not started  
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

## Planned implementation

### 1. Application-owned runtime service

Add a small service (proposed: `vramd/plugins/runtime_service.py`) that owns:
- the authoritative registry and managed installation root;
- the Linux launch-context resolver;
- the capability-gated `LinuxBubblewrapPluginLauncher`;
- per-plugin `PluginProcessHost` instances;
- synchronization for start/stop/refresh/close;
- safe status snapshots that never expose credential material or internal paths.

The service must not create a launcher when runtime execution is disabled. On unsupported platforms or unavailable prerequisites, it reports an unavailable state and refuses start. It must not silently select a weaker launcher.

### 2. Application configuration and paths

Add an explicit disabled-by-default runtime enable switch and optional delegated cgroup root. Derive private plugin data/workspace roots from the app's managed data directory. Validate configured paths before constructing a launcher. Do not invent a cgroup root or automatically delegate controllers.

The exact config names and path defaults will be finalized against the current configuration conventions before implementation.

### 3. API lifecycle surface

Add narrowly scoped plugin runtime operations:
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

### 5. Documentation reconciliation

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

