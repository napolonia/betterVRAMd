- [x] Missing, cyclic, blocked Service and unresolved Integration-selection cases have actionable explanations.
- [x] Unsupported/unavailable runtime and stopped runtime states never claim active enforcement.
- [x] User validates the Manage/Settings presentation in the browser.

### Slice B2: Persistent global sandbox defaults and per-plugin overrides
<badge color="success">CLOSED · USER VALIDATED</badge>

**Agreed scope**
- The persistent policy system applies to package-level plugin runtimes only. Integration and Managed Service processes retain their existing independent policies and launch paths.
- Resolution order is fixed application baseline → global defaults → explicit per-plugin override. Omitted per-plugin fields inherit the global default.
- Filesystem roots remain application-resolved and fixed: installed package read-only, private plugin data read/write, and private plugin workspace read/write. This slice does not permit custom filesystem roots.
- User-configurable controls cover network, child-process execution, environment-variable allowlists, open-file limits and cumulative CPU-time limits. CPU seconds are not a CPU quota.
- System information, device access, clipboard and desktop automation remain denied/unsupported. Memory and process-count caps still require a configured delegated cgroup v2 root and are not exposed in the Settings UI.
- Changes apply on the next package-runtime start; they do not alter an already-running process. Runtime remains disabled by default and launch continues to fail closed.

**Implementation**
- Added SandboxPolicyStore, separate from plugin-authored configuration, with strict schema validation, private directory/file permissions, atomic replacement, duplicate-key rejection, symlink/special-file refusal, and fail-closed handling of corrupt state.
- Wired global and per-plugin policy resolution into PluginRuntimeService using the requested plugin identity.
- Added GET/PUT /v1/plugins/sandbox-policy, PUT /v1/plugins/{plugin_id}/sandbox-policy, and DELETE /v1/plugins/{plugin_id}/sandbox-policy.
- Added Toolbox → Settings controls for global defaults, per-plugin inheritance/overrides, reset-to-global, and an effective-policy summary.
- Updated permanent Toolbox Architecture documentation with the policy scope and current enforcement boundaries.

**Implementation commits**
- f004c8d3 persistent sandbox policy store.
- 22124744, 90cbb128 runtime policy wiring and plugin-identity binding.
- cd417f86 policy settings API.
- 29215b9c, 8d074bd2, f1cc5259, d9785fa7 Settings UI and styling.
- feddc390, c707a512, 7c884600, 0905b652, f63f01cb, 6182e2d3, c53f9d6f, be539ee8 persistence, runtime, API and UI regression coverage.
- 987ea923, 3041dfc5, c5449f7b, 7eb8ff07, ea6f5938, d9c9a58a follow-up UI resilience, inherited-limit preservation, and policy validation fixes.
- d8cb5fc3, ca08d92e, ca997f76, bf172337, 3dd97923, 3b9fb536, 495ffc99, 138c8ff6, 34cb6500, 9668c9e5, 64920072 final inheritance, wording, effective-source, determinism and test cleanup refinements.
- 1bacb29b, 5d82dbae, dc10c3ed, 3a729657, af337861 clarify trusted-runtime read-only baseline and denied host paths.
- c1faf26e, fbc3fbba permanent architecture documentation.

**Focused validation commands**
```bash
.venv/bin/python -m pytest \
    tests/test_plugin_sandbox_policy.py \
    tests/test_plugin_sandbox_policy_store.py \
    tests/test_plugin_runtime_service.py \
    tests/test_api_server.py -k 'sandbox_policy or plugin_runtime'
node --check vramd/web/app.js
node --test tests/test_toolbox_navigation.js
```

**Validation completed**
- [x] Focused Python sandbox-policy/runtime/API selection: **71 passed, 270 deselected**.
- [x] `node --check vramd/web/app.js` passed.
- [x] `node --test tests/test_toolbox_navigation.js`: **26 passed, 0 failed**.
- [x] Full JavaScript suite: **186 passed, 0 failed**.
- [x] Full Python suite: **2,983 passed, 0 failed** in 27m 29s.
- [x] User ran the full Python suite after focused fixes: **2,983 passed, 0 failed**.
- [x] User ran the full JavaScript suite after focused fixes: **186 passed, 0 failed**.
- [x] Browser validation confirmed global settings persist after refresh/restart and plugin overrides persist independently.
- [x] Browser validation confirmed inheritance and reset-to-global behavior, with the effective-policy summary reflecting fixed baseline → global defaults → per-plugin override precedence.
- [x] User confirmed the Settings wording and layout, including package-runtime scope, the fixed filesystem baseline, unsupported capabilities, and conditional cgroup v2 controls.
- [x] User browser-validated the Plugin runtime sandbox Settings submenu collapse/expand behavior.
- [x] The lifecycle regression test passed three consecutive isolated runs after excluding unrelated startup/recovery work from its timing window.

## Workstream C: Operations and CLI parity

### Slice C1: Operation cancellation and Force Quit
<badge>IN PROGRESS</badge>

**Scope and ownership**
- Controls target one durable Tool operation, identified by its application-generated `tool_event_id`. They do not cancel the entire inference request or logical Worker turn.
- The API/orchestration layer owns operation registration, identity checks, event transitions and the user-facing control endpoints. The execution host owns the actual cancellation/termination mechanics.
- Cover both package-runtime Tool actions and Tool actions dispatched through an MCP Integration. Do not silently substitute component Stop or C2 Force Shutdown.
- A cancellation request is cooperative and must not be recorded as terminal `cancelled` until execution has actually stopped. If the operation finishes before cancellation takes effect, its real completion outcome wins.
- Force Quit is the explicit escalation for the exact active operation's execution process. Confirm process exit/reaping before reporting that it stopped; retain cleanup-pending/error information if reaping fails.
- Release Integration active-use leases and dependent Service references only after the corresponding Integration process has actually exited. Do not interrupt unrelated component instances or sibling operations.
- No cancellation, timeout, transport failure or Force Quit path may retry or replay the action. The existing Worker turn receives one correlated terminal Tool outcome and remains responsible for continuation.

**Implementation checkpoints**
1. Define a bounded in-memory active-operation registry keyed by `tool_event_id`, with conversation/request/Tool-call correlation, race-safe state transitions and control callbacks bound only by the trusted dispatch path.
2. Define and implement cooperative cancellation for both the native plugin JSON-RPC action protocol and MCP `notifications/cancelled`. The current transports serialize request reads and do not yet expose an operation-cancellation contract; notification writes must not block behind the outstanding action request.
3. Refactor runtime/connection locking so an operation can be cancelled or force-quit while its invocation is waiting, without allowing concurrent action dispatch or racing package mutation.
4. Implement exact-process Force Quit with process-tree cleanup, bounded wait/reap, dependency/lease release ordering and truthful partial-failure reporting.
5. Add application-owned API routes that accept the exact conversation and Tool-event identity, reject stale/terminal/foreign operations, and distinguish cancel-requested from confirmed terminal outcomes.
6. Add WebUI operation controls and live activity updates; preserve the existing chat-generation Cancel and approval flow as separate controls.
7. Add deterministic concurrency/lifecycle, Integration lease, API authorization/race, durable event and UI regressions; update permanent Toolbox architecture/implementation docs after acceptance.

**Initial audit**
- Durable Tool events already support `pending`, `awaiting_approval`, `running`, `completed`, `failed`, `cancelled` and `interrupted`; the database rejects invalid terminal-state replay.
- Native package actions currently hold `PluginRuntimeService`'s lock while waiting in `PluginProcessHost.call_action`; the host serializes actions and the process connection serializes request/response reads. Those boundaries currently prevent an independent cancellation request from reaching the in-flight action.
- MCP Integration calls likewise hold the connection/client locks across the blocking request. The MCP transport has no exposed active-request cancellation method yet.
- Existing plugin Stop already implements graceful shutdown → terminate → kill/reap. C1 Force Quit must remain an operation-specific immediate escalation, not reuse the component/package Stop route.
- Existing Integration active-use leases and managed-process ownership are authoritative; operation interruption must preserve their release ordering.

**Implementation checkpoint · 2026-12-30**
- Native package-runtime actions carry the durable Tool event ID through the runtime service and host. The runtime service no longer holds its global lock while waiting for plugin code, so operation controls can reach the active host concurrently.
- Native JSON-RPC tracks the outstanding request and writes `$/cancelRequest` independently of the response wait. The host exposes exact-operation cooperative Cancel and process-tree Force Quit; Force Quit confirms child/process-scope reaping and fails closed when cleanup is uncertain.
- MCP STDIO now tracks the active `tools/call` request and Tool event ID. `notifications/cancelled` is written through a separate write lock while the request reader remains blocked. MCP error code `-32800` is distinguished as a confirmed cancellation.
- IntegrationConnection and IntegrationConnectionManager carry the operation ID, maintain a bounded-to-active-operation lookup, and route Cancel/Force Quit to the exact connection. Normal Stop still waits for an in-flight call; Force Quit serializes against component Stop and removes the retired connection only after its managed process is reaped.
- Managed Integration Force Quit is wired to the existing process host. Its Service dependency lease is released only after process exit is confirmed; a failed kill/reap retains the dependency reference and surfaces an error.
- Added application-owned Cancel and Force Quit routes requiring the exact conversation ID and durable Tool event ID. Active callbacks are registered only by trusted dispatch, and stale, terminal, foreign-conversation or mismatched events are rejected.
- Cancel is only a request. The durable event remains `running` until the execution host confirms cancellation. A normal result wins if the Tool completes despite the request. A confirmed cooperative cancellation is persisted as `cancelled`; successful Force Quit is persisted as `interrupted` after the execution thread observes process termination.
- Failure exceptions now retain the durable Tool event ID into the Worker activity/result handoff, so terminal outcomes remain correlated to the original Tool call and the existing Worker turn continues through its normal failure-result path.
- Live activity now receives the durable Tool event ID only after the native/MCP request has actually been written and its active request ID is available. This avoids exposing controls during the small registration-to-dispatch window. Approval-resumed operations publish the same activity update through the still-open Worker stream.
- Native runtime Stop no longer holds the service-wide lock while waiting for the process. A per-plugin lifecycle-control count blocks restart during Stop/Force Quit, and service dependency release is guarded so concurrent Stop and Force Quit release it once. Package-mutation stop also releases the service lock while waiting, leaving Force Quit reachable.
- Integration Force Quit uses a separate active-operation lock rather than the connection-map lock. This lets it kill an operation even when normal component Stop is holding the connection-map lock while waiting for the in-flight call. Added a regression test for that escalation path.
- Live WebUI Cancel and Force Quit controls are shown on running Tool activity. Force Quit uses the application's confirmation dialog. After Cancel is requested, Force Quit remains available as escalation; neither control changes chat-generation Cancel or the approval flow.
- Added focused tests for native/MCP request-start callbacks, MCP notification delivery/cancellation errors, Integration routing and Force Quit during Stop, native Force Quit during Stop, API conversation/event identity, durable cancelled/interrupted event outcomes, and WebUI control wiring. The first user-run batch exposed an incomplete `object.__new__` RPC test fixture and a slow Integration Stop-escalation test that unnecessarily used a real Bubblewrap process. Both were corrected with explicit lock initialization and deterministic synchronization fakes with bounded joins.
- **User validation · 2026-12-30:** all nine focused Python modules passed: `382 passed in 263.32s`. This includes host, process connection, runtime service, MCP STDIO, Integration connections, managed Integration process, Integration adapters, Integration dispatch and API server. The complete JavaScript suite also passed: `187 passed`. Earlier isolated compatibility failures were resolved and included in the clean 382-test run.
- **User validation · 2026-12-30:** complete Python regression suite passed: `3001 passed in 1230.35s` (20m 30s). The earlier focused 382-test run and complete 187-test JavaScript suite also remain green.
- Still open in C1: live-browser review of Cancel/Force Quit (including escalation while component Stop waits), any race/cleanup fixes those checks expose, and permanent Toolbox documentation updates after acceptance.

**Recorded focused validation commands**
```bash
.venv/bin/python -m pytest \
  tests/test_plugin_host.py \
  tests/test_plugin_process_connection.py \
  tests/test_plugin_runtime_service.py \
  tests/test_plugin_mcp_stdio.py \
  tests/test_plugin_integration_connections.py \
  tests/test_plugin_managed_integration_process.py \
  tests/test_plugin_integration_adapters.py \
  tests/test_plugin_integration_dispatch.py \
  tests/test_api_server.py

node --check vramd/web/app.js
node --test tests/*.js
```
Both commands passed in the user's 2026-12-30 validation run (382 Python tests; 187 JavaScript tests).

### Slice C2: Dependent-component Force Shutdown
<badge>NOT STARTED</badge>

- Implement the distinct dependent-component Force Shutdown flow, confirmation, interruption behavior and cleanup/error contract.
- Normal shutdown must remain blocked while active-use leases exist.
- Add lease, dependency, interruption and cleanup tests.

### Slice C3: Use Toolbox Tools from the interactive CLI
<badge>NOT STARTED</badge>

**Scope**
- Bring the Toolbox Tool-use experience to the interactive CLI: present available Tools, let the user approve or deny approval-gated actions, show Tool activity and results, and provide operation cancellation and Force Quit.
- CLI message submission and streaming through Manager are already verified. Extend the CLI interaction layer without rewriting the shared Worker-turn lifecycle.
- Preserve the P6 Manager → Scheduler → Worker ownership model and the existing application-owned Tool-operation lifecycle.
- Add focused CLI interaction, approval, activity/result, cancellation, Force Quit, and lifecycle tests.

**Explicitly out of scope**
- Chat-history browsing, selection, and management remain WebUI-only; do not implement them in the CLI.
- This slice is specifically about using Toolbox from the CLI. It does not reopen the completed P3 CLI baseline or require general CLI parity with every WebUI feature. The broader post-P3 CLI parity review is tracked as P9 in `ROADMAP.md`.

## Workstream D: Resource coordination

### Slice D1: VRAM-intensive Tool coordinator
<badge>NOT STARTED</badge>

- Implement application-owned Sleep → resource grant → Tool execution → resource release → Wake coordination.
- Cover normal completion, Tool failure, cancellation, release failure and same-turn continuation.
- Plugins must not control model residency directly.
- VRAM-intensive Tools remain unsupported until this coordinator is implemented and accepted.
- Add focused scheduler/worker/toolbox integration tests.