# P6 Implementation Slice 101: Toolbox Automatic Startup

**Status:** Implemented and user-verified in WSL.  
**Branch:** `vmm-sleep-wake`  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`, post-acceptance Toolbox improvements, item 4

## Goal

Connect the saved global Auto-start master and per-Tool Auto-start preferences to application startup.

## Implementation

- Application initialization reads the global Auto-start master preference. When disabled, it skips plugin discovery and starts nothing automatically.
- When enabled, startup inspects validated installed plugin records and their manifests.
- For each installed plugin, startup reads the existing host-managed `bettervramd_auto_start_tools` preference map.
- A plugin runtime starts once if one or more declared Tool components have an exact boolean `true` preference. Multiple eligible Tools in one package never cause duplicate package starts.
- Non-Tool components, false/missing preferences, and broken installations are ignored.
- Configuration reads and individual plugin start failures are logged and isolated. One bad plugin does not prevent other eligible plugins or the API from starting.
- If the plugin runtime is disabled or unavailable, automatic startup is skipped without affecting API startup.
- `BetterVRAMdAPI` registers a `tool_auto_start` managed component with `VRAMdManager` when the manager is still stopped. The manager invokes the component during its normal `start()` sequence, alongside the other application components. The HTTP entry point now constructs the manager and API before calling `manager.start()`, then opens the HTTP listener. Tool startup is therefore owned by manager lifecycle, not by `main()` or HTTP server startup. Manual package Start/Stop behavior is unchanged.

## Focused validation

Added API tests covering:
- Global master disabled: discovery is not attempted.
- Multiple Auto-start Tools in one package: the package is started once.
- False preference and broken installation: no start.
- One plugin startup failure: later eligible plugins are still started.

The user ran the focused startup tests after the manager-lifecycle correction: **2 passed, 208 deselected in 5.43s**. The user also confirmed the live WSL startup behavior in all three cases: master switch enabled with a Tool Auto-start preference starts the plugin; master switch disabled skips all startup; master enabled with the individual Tool Auto-start preference disabled does not start the plugin. Terminal INFO logs showed the expected decision and completion messages.

## Test command

```bash
.venv/bin/python -m pytest tests/test_api_server.py -k "application_startup_auto or manager_owned_startup" -q
```

## Exit criteria

- [x] Global master preference gates automatic startup.
- [x] Only installed plugins with at least one Auto-start Tool are started.
- [x] Each plugin runtime is started at most once per application startup.
- [x] Startup failures are isolated per plugin.
- [x] Manual Start/Stop API and UI paths are unchanged.
- [x] User runs focused API tests (2 passed, 208 deselected).
- [x] User confirms expected startup behavior in the application.

## Notes

This slice does not change Tool availability, chat activation, dependency semantics, or the plugin package Start/Stop controls. Auto-start preferences remain independent from global chat availability.


### Follow-up: startup diagnostics

- User confirmed `plugin_runtime_enabled = true`, but Auto-start did not start the configured plugin and no startup messages were visible in the terminal.
- Added INFO-level checkpoints for the global master switch, runtime availability, installed-plugin discovery count/root, eligible Tool components, enabled per-Tool preferences, already-active skips, successful starts, and final counts. Runtime unavailability now includes its reported reason.
- This makes every intentional skip observable in the application log. The user later confirmed the startup diagnostics in WSL on 2026-12-18. Manager lifecycle ownership was subsequently corrected and verified; see the final user verification above.


### Follow-up: expose plugin runtime settings in Advanced Configuration

- User reported that Main menu Settings → Advanced Configuration did not show plugin settings.
- Root cause: `renderAdvancedConfig()` filters the configuration schema to a fixed allowlist of specialist groups, and `Plugins` was absent.
- Added `Plugins` to the allowlist so the existing schema-driven controls expose the plugin runtime settings without duplicating their definitions.
- Added a source-level regression test in `tests/test_toolbox_navigation.js`.
- Commits: `10b9ea938c65da86a571144fb3b21bf31551439b` (UI), `c9ac8acc9baab08fb07f035f4fe0766e5d16baa2` (test).
- WSL validation pending.


### Startup lifecycle integration correction

- Moved Tool auto-start ownership into `VRAMdManager`'s managed-component lifecycle. `BetterVRAMdAPI` contributes the lifecycle adapter before manager startup; `VRAMdManager.start()` calls it in the same component sequence as the rest of application initialization.
- The API entry point now constructs the manager and API before calling `manager.start()`, then starts the HTTP listener afterwards.
- Added a regression test that verifies API construction registers the manager-owned startup component and that its `start()` delegates to Tool auto-start. Existing package-level eligibility and failure-isolation tests remain in place.
- Commits: `9ab8776d82866b1d5cf24f06b4ab73603a06bc47` (startup operation), `e5a21662f1c7c49c3fb0e6f909305180b9153cf2` (application entry point), `1737336af6a9cf582d8a40c45f9c2e981e9976ff` (tests).
- WSL validation pending.

- Manager ownership correction commits: `440e931e9214db0ba465b633ce58c629c59ad1a3` (managed component registration), `dc8f9d565aec3f51d9446fe35946a1c3f26a5106` (manager-first entry point), plus the manager-ownership regression test.


## Final user verification — 2026-12-18

- Focused manager-owned startup tests: **2 passed, 208 deselected in 5.43s**.
- Live WSL startup confirmed successful package startup when both master and per-Tool Auto-start are enabled.
- Live WSL startup confirmed no discovery/start when the global master switch is disabled.
- Live WSL startup confirmed no package start when the master is enabled but no Tool component has Auto-start enabled.
- Slice 101 is closed.
