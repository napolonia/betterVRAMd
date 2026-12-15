# betterVRAMd P6 Implementation Slice 11: Plugin Process Host and Lifecycle

**Status:** Complete; implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 10, JSON-RPC stdio protocol  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> Security boundary: this slice adds lifecycle supervision contracts, not a production process launcher. No installed plugin code can be started by the new host unless the application injects a trusted sandbox-enforcing launcher. No such production launcher exists yet.

## 1. Purpose

Add the application-owned lifecycle manager that will supervise one isolated plugin process. It builds on Slice 10's JSON-RPC protocol decision and establishes startup negotiation, readiness, observed exit, graceful shutdown, and forced termination escalation.

## 2. Scope

Included:
- Explicit sandbox-launcher dependency. There is no default or unsandboxed subprocess fallback.
- A process-connection contract for a future OS/sandbox adapter.
- JSON-RPC lifecycle method contract: `initialize`, `initialized`, and `shutdown`.
- Protocol version negotiation before the host reports a plugin as running.
- Explicit lifecycle states and process exit observation.
- Startup failure cleanup and bounded shutdown escalation: protocol shutdown, terminate, then kill.
- No automatic restart after crash or unexpected exit.
- Focused fake-launcher tests that never execute plugin code.

Excluded:
- Concrete OS subprocess launcher, executable/entrypoint resolution, or process environment construction.
- Sandbox policy or OS enforcement. These must be implemented before a production launcher is supplied.
- Manifest entrypoint declarations; manifest v1 currently has no runtime entrypoint contract.
- Concurrent JSON-RPC request multiplexing, host callbacks, heartbeat, cancellation, component discovery, and Tool invocation.
- Toolbox/API/UI integration.

## 3. Lifecycle contract

### Startup

1. The host requires an application-owned `SandboxedPluginLauncher`; if absent, startup fails closed.
2. The launcher is responsible for validating the installed plugin and enforcing sandbox policy before creating a child process.
3. The host sends JSON-RPC request `initialize` with `protocolVersion` and `pluginId`.
4. The plugin must return an object containing the exact supported `protocolVersion`.
5. The host verifies that the process is still alive, sends the `initialized` notification, and only then marks it `running`.
6. Any failure marks startup failed and attempts bounded terminate/kill cleanup. It does not retry or restart automatically.

### Runtime observation

- States: `stopped`, `starting`, `running`, `stopping`, `exited`, and `failed`.
- The host observes child exit through `poll()`; exit code zero becomes `exited`, non-zero becomes `failed`.
- A crashed process is not automatically restarted.
- The host retains only a failure description and exit code; it does not capture command lines or environment variables.

### Shutdown

1. Send JSON-RPC request `shutdown`.
2. Wait for graceful process exit.
3. If the deadline expires, request OS-level `terminate` and wait again.
4. If that deadline expires, issue `kill` and wait for reaping.
5. If the process still cannot be reaped, report `PluginShutdownError` and mark the host failed.

The shutdown response does not itself prove the process has exited; the host waits for process termination.

## 4. Security and integration boundary

- `PluginProcessHost` never calls `subprocess.Popen`, resolves a package entrypoint, or constructs a command.
- The launcher is a required injected dependency for startup. Omitting it produces `PluginSandboxUnavailableError`.
- The launcher interface is an application trust boundary, not a sandbox implementation. Only a future launcher that enforces the approved policy may be connected in production.
- The process connection adapter must use Slice 10 JSON-RPC framing, bound transport operations, keep stdout protocol-only, and drain/segregate stderr.
- Tests use an in-memory fake launcher and fake process connection. They do not execute installed package code.
- Since manifest v1 has no entrypoint/runtime declaration and sandbox enforcement is not implemented, there is deliberately no production launcher in this slice.

## 5. Implementation checklist

- [x] Define sandbox-gated launcher and process-connection interfaces.
- [x] Implement protocol initialization and version negotiation.
- [x] Implement lifecycle states and unexpected-exit observation.
- [x] Implement graceful shutdown and terminate/kill escalation.
- [x] Add fake-process tests for startup, negotiation, crash, shutdown, escalation, and fail-closed behavior.
- [x] User-run focused validation: `tests/test_plugin_host.py` — **15 passed in 0.09s**.
- [x] Reconcile implementation and lifecycle contract with the master design.

## 6. Validation

Run:

```bash
.venv/bin/python -m pytest tests/test_plugin_host.py -q
```

These tests validate lifecycle orchestration against a fake process connection. They do not validate native process creation, stdio pipe behavior, or OS sandbox enforcement.

## 7. Changelog

- 2026-12-15: Added sandbox-gated plugin lifecycle host and fake-process tests.
- 2026-12-15: Kept concrete process creation disabled until sandbox enforcement and a manifest runtime-entrypoint contract are designed.
- 2026-12-15: Fixed cleanup after an unreaped child so local transport handles are closed while preserving the failed lifecycle state. User validation passed: **15 passed in 0.09s**.
