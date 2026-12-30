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
<badge>NOT STARTED</badge>

- Complete user-facing operation cancellation and Force Quit.
- Define operation-level cancellation, cleanup and durable terminal event outcomes.
- Preserve cleanup ordering and report partial/failed cleanup accurately.
- Add lifecycle, API and UI regression coverage.

### Slice C2: Dependent-component Force Shutdown
<badge>NOT STARTED</badge>

- Implement the distinct dependent-component Force Shutdown flow, confirmation, interruption behavior and cleanup/error contract.
- Normal shutdown must remain blocked while active-use leases exist.
- Add lease, dependency, interruption and cleanup tests.

### Slice C3: CLI Tool interaction parity
<badge>NOT STARTED</badge>

- Complete interactive CLI Tool selection, approval/denial, activity/result presentation, cancellation and Force Quit.
- CLI message submission and streaming through Manager are already verified; do not rewrite the shared Worker-turn lifecycle.
- Preserve the P6 Manager → Scheduler → Worker ownership model.
- Add focused CLI interaction and lifecycle tests.

## Workstream D: Resource coordination

### Slice D1: VRAM-intensive Tool coordinator
<badge>NOT STARTED</badge>

- Implement application-owned Sleep → resource grant → Tool execution → resource release → Wake coordination.
- Cover normal completion, Tool failure, cancellation, release failure and same-turn continuation.
- Plugins must not control model residency directly.
- VRAM-intensive Tools remain unsupported until this coordinator is implemented and accepted.
- Add focused scheduler/worker/toolbox integration tests.