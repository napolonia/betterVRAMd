# P6 Implementation Slice 100: Toolbox Global Settings

**Status:** Implementation committed; focused automated validation passed. Browser appearance confirmation pending.  
**Branch:** `vmm-sleep-wake`  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`, post-acceptance Toolbox improvements, item 3

## Goal

Refresh Toolbox → Settings and add the global Auto-start master preference without connecting automatic startup orchestration yet.

## Implementation

- Added the `toolbox_settings` table to the existing application-owned Tool availability SQLite database.
- Added strict boolean read/write methods for the global Auto-start master preference, disabled by default.
- Added `GET /v1/plugins/settings` and `POST /v1/plugins/settings`; malformed or non-boolean updates are rejected.
- Redesigned Toolbox Settings with a master switch and collapsed per-Tool settings sections.
- Each Tool section exposes global availability and its existing component Auto-start preference. The latter continues to use the reserved `bettervramd_auto_start_tools` plugin configuration key.
- Kept availability, per-Tool Auto-start preference, global Auto-start master, and runtime state independent.
- The master switch changes only the saved preference. Automatic startup is intentionally not wired in this slice.

## Focused validation

User-reported results:

- `node --check vramd/web/app.js`: passed (no syntax errors).
- `node --test tests/test_toolbox_navigation.js`: **16/16 passed**.
- `.venv/bin/python -m pytest tests/test_plugin_tool_availability.py -q`: **17 passed**.
- `.venv/bin/python -m pytest tests/test_api_server.py -k "toolbox_auto_start_settings_api" -q`: **1 passed, 206 deselected**.

The user previously confirmed the Manage redesign in the browser. Browser confirmation of the Settings page appearance and persistence has not yet been recorded.

## Exit criteria

- [x] Settings loads the master value and per-Tool preferences from persistent storage.
- [x] The master preference persists through the application-owned SQLite store and the API read/write path.
- [x] Each Tool section remains collapsed by default.
- [x] Global availability continues to update the existing chat selector.
- [x] Per-Tool Auto-start preferences remain independently editable.
- [x] No plugin is started or stopped by changing these settings.
- [ ] User confirms the Settings page appearance and persistence in the browser.

**Next:** No startup orchestration is included in this slice. It remains a separate backlog item in `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md` and should not begin until the Settings UI is closed.


## Follow-up fixture update — 2026-12-18

Added manifest-driven settings coverage using the Mock-test plugin. The Mock-test `test_tool` Tool declares a toggle, text field, enum choice, and bounded integer. The Settings UI renders declared schema fields and persists edits through the existing plugin config endpoint. This is a UI fixture only; the settings do not affect Tool execution, and production Tools are not required to declare settings.


## Follow-up validation correction — 2026-12-18

The first local validation run exposed two stale assertions after the Tool settings schema became supported: the Toolbox copy assertion still expected the previous wording, and the config-schema test still asserted that Tools must reject `config_schema`. Updated the UI assertion to the current copy and replaced the obsolete rejection test with acceptance/preservation plus invalid-schema rejection coverage. User rerun pending.


## Update lifecycle refinement — 2026-12-18

The Toolbox Update action now requests an orderly runtime stop as part of the backend package-mutation guard. Shutdown and package replacement are serialized under the runtime service lock, preventing a concurrent start from racing between stop and update. If shutdown cannot reap the process, the update is rejected and package files remain untouched. Uninstall retains its existing explicit-stop requirement.

Focused regression coverage verifies automatic shutdown for update mutations and preserves the default guard behavior for other package mutations. User validation pending.


## Update UI correction — 2026-12-18

The Manage page now keeps Update available while a plugin is running or stopped. Only startup/shutdown transitions and pending cleanup disable the action. Selecting a package disables the Update button during the upload; the backend mutation guard performs the orderly stop before replacing the package. This connects the automatic-stop lifecycle to the actual UI entry point.

## Notification visibility refinement — 2026-12-18

Global notices now remain visible for 8 seconds by default and 12 seconds for error-like messages. Replacing or clearing a notice cancels its previous dismissal timer, and each timer checks that its message is still current before hiding it. This prevents a delayed timer from removing newer operation feedback.

Focused Toolbox navigation coverage verifies the success/error durations and stale-timer protection. User validation pending.
