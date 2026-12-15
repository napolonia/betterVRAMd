# betterVRAMd P6 Implementation Slice 23: Linux Sandbox Capability Probe

**Status:** Capability probe, Landlock, seccomp, and Bubblewrap command builder user-validated; Linux backend implementation in progress  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 22 platform sandbox enforcement design

## Goal

Establish a real runtime capability report for Linux before implementing process launch. This avoids guessing from kernel version strings or assuming WSL exposes the same primitives as a conventional Linux installation.

## Implemented

- Added `vramd/plugins/linux_sandbox.py`.
- Added immutable `LinuxSandboxCapabilities` report:
  - platform;
  - trusted Bubblewrap executable path and version;
  - result of an actual Bubblewrap user/PID/IPC/UTS/network namespace and mount probe, including a bounded stderr diagnostic on failure;
  - Landlock ABI queried through `landlock_create_ruleset(..., LANDLOCK_CREATE_RULESET_VERSION)`;
  - loadability of the system libseccomp library;
  - available cgroup v2 controllers.
- Bubblewrap executable validation requires an absolute, regular, non-symlink executable, executable permission, root/current-user ownership, and no group/world write permission.
- The namespace probe invokes Bubblewrap with an argument array, minimal environment, closed inherited descriptors, bounded timeout, and only executes the trusted `/usr/bin/true` test program.
- Unsupported platforms and missing prerequisites are reported explicitly.
- `ready_for_backend` is true only when Linux, Bubblewrap, the namespace probe, Landlock ABI 1+, and loadable libseccomp are all present.
- Exported the probe API from `vramd.plugins`.
- Began the Landlock enforcement layer in `vramd/plugins/landlock.py`:
  - runtime ABI detection and ABI-aware filesystem rights;
  - no-follow, descriptor-relative path traversal for grant roots;
  - single-threaded bootstrap requirement;
  - `no_new_privs`, ruleset creation, path-beneath grants, and self-restriction;
  - read-only and read/write grants scoped to regular files or directories, without granting device-node creation or device ioctl access.
- Added subprocess-based OS enforcement tests in `tests/test_plugin_landlock.py` for read-only access, write denial, unlisted-path denial, read/write scope, symlink rejection, and ABI handling.
- Added `vramd/plugins/seccomp.py` with libseccomp-backed filter construction, explicit denial of dangerous kernel interfaces, policy-controlled network and process-creation restrictions, `no_new_privs`, and thread-synchronized filter loading. The filter defaults to allow and is a capability-denial layer, not a syscall allowlist.
- Added subprocess tests in `tests/test_plugin_seccomp.py` for network/process denials, thread compatibility, and explicitly granted network/process capabilities. User-run validation: `.venv/bin/python -m pytest tests/test_plugin_seccomp.py tests/test_plugin_landlock.py tests/test_plugin_linux_sandbox.py -q` — **38 passed in 0.93s**.
- Added `vramd/plugins/linux_launcher.py` with a transactional Bubblewrap spawn primitive. The command factory receives the child socket FD; the primitive verifies that exactly that descriptor is named by one `--preserve-fd`, invokes the trusted command with `close_fds=True` and `pass_fds=(child_fd,)`, closes the parent's child-endpoint copy immediately after spawn, authenticates the kernel-reported peer against the exact spawned PID, and terminates/reaps the child on authentication failure. It returns no process handle until authentication succeeds. The child receives dedicated stdin/stdout pipes for JSON-RPC; stderr remains separate and is currently discarded. Added a real Linux subprocess test for descriptor inheritance and PID authentication, plus fail-closed command validation. User-run validation: combined launcher, credential transport, and Bubblewrap tests — **30 passed in 2.12s**.
- Added `vramd/plugins/unix_credential_channel.py` with a Linux Unix-domain socket-pair transport. The host creates the pair before launch; the child endpoint is intended to be inherited through the sandbox. The plugin-side first-message handshake uses kernel `SCM_CREDENTIALS`; the host enables `SO_PASSCRED` and verifies the actual sender PID and expected UID before allowing delivery. Credential frames are length-prefixed, bounded, serialized, and sent over the private stream. Plugin-side helpers announce identity and receive one bounded frame. This transport is exported but is not yet wired into a concrete launcher or Bubblewrap FD-preservation flow.
- Added `tests/test_plugin_unix_credential_channel.py` with real subprocess tests for peer PID authentication, wrong PID/plugin rejection, private frame delivery, and channel lifecycle. User-run combined validation: `.venv/bin/python -m pytest tests/test_plugin_unix_credential_channel.py tests/test_plugin_credential_channel.py tests/test_plugin_host.py -q` — **37 passed in 0.32s**.
- Added `vramd/plugins/process_connection.py` with `LinuxPluginRPCConnection`, adapting an authenticated process to the existing host protocol. It uses dedicated stdin/stdout pipes, the existing bounded JSON-RPC framing, a single outstanding request at a time, response-ID correlation, remote error propagation, bounded reader queue, and process lifecycle methods. Plugin stdout is protocol-only; stderr is separate. Added real subprocess integration tests for initialize/initialized/shutdown, remote errors, and mismatched response IDs. User-run validation: combined process-connection, launcher, credential, Bubblewrap, and host tests — **52 passed in 1.99s**.
- Added `vramd/plugins/linux_sandbox_launcher.py` with `LinuxBubblewrapPluginLauncher`, the concrete `SandboxedPluginLauncher` adapter. It refuses to construct without a ready capability report, accepts only an application-owned resolver returning `LinuxPluginLaunchContext`, adds the trusted application package to read-only runtime mounts, builds the trusted Landlock/seccomp bootstrap and Bubblewrap command around the inherited credential FD, performs the authenticated spawn transaction, and adapts it to `LinuxPluginRPCConnection`. If transport construction fails after spawn, it terminates/reaps the child and closes the credential channel. Focused tests cover command assembly, descriptor preservation, unavailable prerequisites, and environment allowlist rejection.
- Added `vramd/plugins/cgroup_v2.py` with delegated cgroup v2 resource scopes. The application must supply an explicit delegated root on a cgroup2 mount; the root must be a non-root, real directory with the required `memory`/`pids` controllers already enabled for child cgroups. The manager never enables controllers or writes above that root. It creates a unique per-plugin leaf, applies and reads back `memory.max` and/or `pids.max`, and refuses cleanup while members remain.
- Added a trusted Python exec wrapper that is started by the process launcher, writes its own PID to the pre-opened leaf `cgroup.procs`, closes that descriptor, and immediately `execv`s Bubblewrap. The PID is unchanged across exec, so existing credential-channel PID authentication remains valid. This closes the post-spawn placement race: Bubblewrap and all descendants start inside the configured limits, before the trusted sandbox bootstrap can import plugin code. The wrapper runs with isolated Python and an empty inherited environment; the cgroup descriptor is not passed through to Bubblewrap.
- Wired optional application-configured `cgroup_root` into `LinuxBubblewrapPluginLauncher`. Policies with `memory_bytes` or `process_count` fail closed when no delegated root is configured or its controllers are unavailable. Bubblewrap command construction accepts those limits only when the launcher has successfully prepared a resource scope. Resource scopes are cleaned after process exit, and failed launch transactions attempt cleanup without removing a populated cgroup.
- Added focused tests for cgroup2 mount parsing, delegated-controller checks, memory/process limit application, safe cleanup, trusted wrapper argument construction, PID-preserving cgroup placement, and launcher fail-closed behavior. User-run validation is pending.
- Added `LinuxPluginLaunchContextResolver`, which reads the authoritative `PluginRegistry`, validates the registered installation and manifest through `discover_installed_plugins`, resolves the package-relative runtime entrypoint using the application-supplied interpreter, and derives package/data/workspace paths from explicit application-managed roots. Runtime roots and the application package are supplied by the app; the resolver does not accept an interpreter or filesystem root from plugin metadata. It creates private per-plugin data/workspace directories with restrictive permissions and rejects symlinked path components. The launcher also keeps plugin-approved environment variables out of the trusted Bubblewrap process environment; they are applied only inside the sandbox. Focused tests cover trusted executable/entrypoint resolution, private storage creation, unregistered/broken installations, symlinked storage roots, and environment separation. User-run focused resolver/launcher validation: **54 passed in 1.15s**.
- Extended `build_bubblewrap_command` with an optional, explicitly supplied credential descriptor. When present, it emits Bubblewrap `--preserve-fd` for that descriptor; descriptor values below 3, booleans, non-integers, and negative values are rejected. The eventual launcher must still pass only the child socket endpoint through `subprocess.Popen(pass_fds=...)`, close its local child copy after spawn, and never pass the host endpoint.
- Added builder tests for descriptor preservation and invalid descriptor rejection. User-run validation: `.venv/bin/python -m pytest tests/test_plugin_bubblewrap.py tests/test_plugin_unix_credential_channel.py -q` — **23 passed in 0.39s**.
- Bubblewrap applies `RLIMIT_CPU` and `RLIMIT_NOFILE` before executing the trusted bootstrap when `cpu_seconds` or `open_files` are configured. Memory and process-count caps are applied through the delegated cgroup v2 scope; `RLIMIT_AS` is not misrepresented as a memory cap, and `RLIMIT_NPROC` is not misrepresented as a per-plugin process cap. Builder tests cover both RLIMIT controls and reject cgroup-dependent limits unless the launcher supplies a prepared resource scope.
- Added `vramd/plugins/sandbox_bootstrap.py` with `build_sandbox_bootstrap_argv`. Bubblewrap can now be instructed to execute a trusted application-owned Python `-I -B -c` bootstrap rather than the plugin entrypoint directly. The bootstrap reconstructs the resolved policy, applies Landlock first and seccomp second, then announces the inherited credential socket identity and runs the plugin entrypoint in-process with `runpy`; no post-seccomp `execve` is needed. The application package and trusted runtime roots are added as read-only Landlock grants, and the serialized policy payload is bounded. Path roots are checked for symlinks/non-directories.
- `build_bubblewrap_command` accepts this bootstrap argv only when it matches the trusted command shape, the application package is mounted read-only, the plugin entrypoint matches the resolved launch spec, and the bootstrap credential FD matches the descriptor preserved into the namespace.
- Seccomp's network-denial rules now continue to deny socket creation and network connection operations but leave `recvfrom`/`sendmsg`/`recvmsg` available for the one explicitly inherited private AF_UNIX credential descriptor. The launcher must pass no other sockets or unexpected descriptors. A focused regression test exercises `sendmsg` and `recv` on an existing socket pair.
- Added `tests/test_plugin_sandbox_bootstrap.py` and a Bubblewrap integration test for the trusted bootstrap command. User-run focused validation: `.venv/bin/python -m pytest tests/test_plugin_sandbox_bootstrap.py tests/test_plugin_bubblewrap.py tests/test_plugin_seccomp.py tests/test_plugin_unix_credential_channel.py -q` — **33 passed, 1 failed** initially due solely to a case-sensitive expected error-message string; after correcting the message, `.venv/bin/python -m pytest tests/test_plugin_sandbox_bootstrap.py -q` — **4 passed in 0.13s**. The full focused set has not yet been rerun after the wording correction.
- Added `vramd/plugins/bubblewrap.py` with a fail-closed Bubblewrap argument builder: user/PID/IPC/UTS namespaces, optional isolated network namespace, minimal proc/dev/tmpfs, cleared environment, read-only runtime/package mounts, policy-scoped writable data/workspace and explicit filesystem grants. It rejects symlinked/non-directory roots, overlapping mounts, missing exact package/data/workspace grants, unmounted runtime executables, unapproved environment names, and working directories outside approved mounts. This builder does not execute Bubblewrap or launch plugin code.
- Added `tests/test_plugin_bubblewrap.py` for mount layout and fail-closed validation. The overlap case is correctly tested at the `SandboxPolicy` boundary, where invalid overlapping grants are rejected before reaching the builder. User-run validation: `.venv/bin/python -m pytest tests/test_plugin_bubblewrap.py -q` — **9 passed in 0.08s**.
- Corrected the Landlock syscall mapping: create-ruleset is syscall 444, add-rule is 445, and restrict-self is 446. Added a regression test for the distinct operation numbers.

## Security boundary

The backend now has a composed launch path: a trusted application resolver supplies the launch specification and filesystem roots; the adapter builds a Bubblewrap namespace and trusted bootstrap; the bootstrap applies Landlock and seccomp before importing plugin code; the inherited private Unix credential endpoint is authenticated to the spawned PID; and JSON-RPC is carried over dedicated stdio pipes. The adapter fails closed when the capability report is not ready, the resolver/context is invalid, a mount or policy cannot be represented, or the credential handshake fails. This composition is not yet enabled by the application and has not yet been validated end-to-end with a real Bubblewrap-launched plugin. In particular, delegated cgroup v2 enforcement is now implemented in the Linux launch path but its focused user-run tests and a real delegated-cgroup acceptance run remain outstanding. Actual OS-denial, process-tree cleanup, and application-resolver acceptance tests also remain outstanding. The production plugin manager must continue to leave execution unavailable until those remaining controls and end-to-end tests are complete.

The capability probe retains a bounded Bubblewrap stderr diagnostic so namespace failures can be identified instead of reported only as a generic failure. The first WSL run exposed an incomplete smoke-test root: `/usr` was mounted, but the dynamic loader paths were not. The probe now read-only mounts `/lib` and optionally `/lib64` before executing the trusted test binary. User validation confirms that Bubblewrap namespace and mount setup succeeds in the WSL environment.

## Validation

Run:

```bash
.venv/bin/python -m pytest tests/test_plugin_linux_sandbox.py -q
```

- [x] Capability report and readiness logic
- [x] Bubblewrap executable trust checks
- [x] Runtime Landlock ABI query
- [x] libseccomp loadability probe
- [x] cgroup v2 controller discovery
- [x] Real namespace-probe command contract
- [x] User-run focused validation after runtime-mount correction: `.venv/bin/python -m pytest tests/test_plugin_linux_sandbox.py -q` — **21 passed in 0.13s**.
- [x] User-run WSL capability probe: Bubblewrap 0.11.1; namespace probe passed; Landlock ABI 7; libseccomp available; cgroup v2 controllers `cpu`, `cpuset`, `io`, `memory`, `pids`; `failure_code=None`, `namespace_error=None`.
- [x] Implement and test seccomp filter compilation/application; user-run validation: `.venv/bin/python -m pytest tests/test_plugin_seccomp.py tests/test_plugin_landlock.py tests/test_plugin_linux_sandbox.py -q` — **38 passed in 0.93s**.
- [x] User-run validation of Landlock ruleset application and actual filesystem denials: `.venv/bin/python -m pytest tests/test_plugin_landlock.py tests/test_plugin_linux_sandbox.py -q` — **33 passed in 0.52s**.
- [x] Implement Bubblewrap filesystem namespace command construction; user-run validation: `tests/test_plugin_bubblewrap.py` — **9 passed in 0.08s**.
- [x] Implement standalone Linux Unix socket-pair credential transport and kernel peer authentication; user-run combined validation: **37 passed in 0.32s**.
- [x] Add explicit child credential descriptor preservation to Bubblewrap command construction; user-run validation: **23 passed in 0.39s**.
- [x] Validate trusted bootstrap, Bubblewrap integration, seccomp credential socket receive, and Unix credential transport: **33 passed, 1 message-case mismatch**; after correction, bootstrap tests **4 passed**. Full focused set should be rerun before declaring the combined set green.
- [x] Apply CPU-time and open-file RLIMITs before bootstrap; keep memory/process-count enforcement delegated to cgroup v2.
- [ ] Validate delegated cgroup v2 scope creation, controller checks, memory.max/pids.max, and cleanup tests.
- [ ] Validate race-free cgroup placement wrapper and launcher fail-closed behavior on the user environment.
- [x] Implement transactional descriptor inheritance, child-endpoint closure, and peer PID authentication in `linux_launcher.py`; user-run validation: **30 passed** in the combined launcher/credential/Bubblewrap suite.
- [x] Implement authenticated process JSON-RPC connection and lifecycle pipe handling; user-run validation: **52 passed** in the combined process/launcher/credential/Bubblewrap/host suite.
- [x] Assemble a concrete fail-closed `SandboxedPluginLauncher` and registry-backed launch-context resolver; user-run focused resolver/launcher validation: **54 passed in 1.15s**.
- [x] Integrate private credential IPC into the Bubblewrap launch transaction through the trusted bootstrap and inherited descriptor
- [ ] Implement process supervision and actual OS denial tests

## Next

The capability probe, Landlock primitive, seccomp primitive, Bubblewrap command builder, standalone Unix credential transport, transactional spawn primitive, JSON-RPC adapter, concrete launcher, and registry-backed launch-context resolver are implemented. The resolver uses registered installation records and validated installed manifests, with application-supplied interpreter/runtime/application roots and explicit private data/workspace roots. It rejects linked path components and creates private per-plugin storage. Next, validate the delegated cgroup v2 implementation and run integrated OS-denial/process-tree cleanup acceptance tests. Application service wiring remains pending. Keep production plugin execution disabled until filesystem, network, process, syscall, credential-channel, resource, and cleanup behavior are all enforced and verified.
