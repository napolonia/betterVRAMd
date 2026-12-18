# P6 Implementation Slice 101: Toolbox Automatic Startup

**Status:** Implementation committed; focused API test passed (1/1); application startup behavior confirmation pending.  
**Branch:** `vmm-sleep-wake`  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`, post-acceptance Toolbox improvements, item 4

## Goal

Connect the saved global Auto-start master and per-Tool Auto-start preferences to application startup.

## Implementation

- API startup reads the global Auto-start master preference. When disabled, it skips plugin discovery and starts nothing automatically.
- When enabled, startup inspects validated installed plugin records and their manifests.
- For each installed plugin, startup reads the existing host-managed `bettervramd_auto_start_tools` preference map.
- A plugin runtime starts once if one or more declared Tool components have an exact boolean `true` preference. Multiple eligible Tools in one package never cause duplicate package starts.
- Non-Tool components, false/missing preferences, and broken installations are ignored.
- Configuration reads and individual plugin start failures are logged and isolated. One bad plugin does not prevent other eligible plugins or the API from starting.
- If the plugin runtime is disabled or unavailable, automatic startup is skipped without affecting API startup.
- The orchestration runs after the API server and queue workers have started. Manual package Start/Stop behavior is unchanged.

## Focused validation

Added API tests covering:
- Global master disabled: discovery is not attempted.
- Multiple Auto-start Tools in one package: the package is started once.
- False preference and broken installation: no start.
- One plugin startup failure: later eligible plugins are still started.

Focused automated validation passed on the user's WSL environment: `1 passed, 208 deselected in 1.43s`. Application startup behavior confirmation is still pending.

## Test command

```bash
.venv/bin/python -m pytest tests/test_api_server.py -k "application_startup_auto" -q
```

## Exit criteria

- [x] Global master preference gates automatic startup.
- [x] Only installed plugins with at least one Auto-start Tool are started.
- [x] Each plugin runtime is started at most once per application startup.
- [x] Startup failures are isolated per plugin.
- [x] Manual Start/Stop API and UI paths are unchanged.
- [x] User runs focused API tests (1 passed, 208 deselected).
- [ ] User confirms expected startup behavior in the application.

## Notes

This slice does not change Tool availability, chat activation, dependency semantics, or the plugin package Start/Stop controls. Auto-start preferences remain independent from global chat availability.


### Follow-up: startup diagnostics

- User confirmed `plugin_runtime_enabled = true`, but Auto-start did not start the configured plugin and no startup messages were visible in the terminal.
- Added INFO-level checkpoints for the global master switch, runtime availability, installed-plugin discovery count/root, eligible Tool components, enabled per-Tool preferences, already-active skips, successful starts, and final counts. Runtime unavailability now includes its reported reason.
- This makes every intentional skip observable in the application log. User validation is pending after pulling commit `77d0ae646334bd5312fc070fbcad02df8ae4fecf` and restarting the API.


### Follow-up: expose plugin runtime settings in Advanced Configuration

- User reported that Main menu Settings → Advanced Configuration did not show plugin settings.
- Root cause: `renderAdvancedConfig()` filters the configuration schema to a fixed allowlist of specialist groups, and `Plugins` was absent.
- Added `Plugins` to the allowlist so the existing schema-driven controls expose the plugin runtime settings without duplicating their definitions.
- Added a source-level regression test in `tests/test_toolbox_navigation.js`.
- Commits: `10b9ea938c65da86a571144fb3b21bf31551439b` (UI), `c9ac8acc9baab08fb07f035f4fe0766e5d16baa2` (test).
- WSL validation pending.
