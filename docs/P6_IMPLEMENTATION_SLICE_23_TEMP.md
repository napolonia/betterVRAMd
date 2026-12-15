# betterVRAMd P6 Implementation Slice 23: Linux Sandbox Capability Probe

**Status:** Implemented; Bubblewrap probe runtime-mount correction awaiting user validation  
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

## Security boundary

This slice is prerequisite detection only. It does not create a plugin process, compile or apply seccomp filters, apply Landlock rules, enforce filesystem grants, set resource limits, or create credential IPC. A successful probe is not a claim that plugin execution is safe. The production launcher remains unavailable until those controls are implemented and verified. The probe now retains a bounded Bubblewrap stderr diagnostic so namespace failures can be identified instead of reported only as a generic failure. This diagnostic change needs a fresh focused test run. The user's WSL probe reported `bwrap: execvp /usr/bin/true: No such file or directory`. This points to an incomplete probe root: `/usr` was mounted, but the dynamic loader paths were not. The probe now read-only mounts `/lib` and optionally `/lib64` before executing the trusted test binary. This is a probe-environment correction, not a relaxation of isolation. The refreshed probe and focused tests are awaiting user validation; do not conclude that WSL namespace isolation is unavailable until this corrected smoke test has run.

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
- [x] Earlier focused validation: `.venv/bin/python -m pytest tests/test_plugin_linux_sandbox.py -q` — **20 passed in 0.20s** (before runtime-mount correction).
- [x] Earlier WSL capability report: Bubblewrap 0.11.1; Landlock ABI 7; libseccomp available; cgroup v2 controllers `cpu`, `cpuset`, `io`, `memory`, `pids`; initial diagnostic identified missing loader paths in the probe root.
- [ ] User-run validation after mounting `/lib` and optional `/lib64` in the Bubblewrap probe.
- [ ] Implement and test seccomp filter compilation/application
- [ ] Implement and test Landlock ruleset application
- [ ] Implement filesystem namespace construction and private credential IPC
- [ ] Implement process supervision and actual OS denial tests

## Next

Continue Slice 23 with the actual Linux enforcement layer. Keep the launcher disabled until filesystem, network, process, syscall, credential-channel, and cleanup behavior are all enforced and verified.
