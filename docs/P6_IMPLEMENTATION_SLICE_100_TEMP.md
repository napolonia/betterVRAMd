# P6 Implementation Slice 100: Toolbox Global Settings

**Status:** Implementation committed; focused user validation pending.  
**Branch:** \`vmm-sleep-wake\`  
**Design reference:** \`docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md\`, post-acceptance Toolbox improvements, item 3

## Goal

Refresh Toolbox → Settings and add the global Auto-start master preference without connecting automatic startup orchestration yet.

## Implementation

- Added the \`toolbox_settings\` table to the existing application-owned Tool availability SQLite database.
- Added strict boolean read/write methods for the global Auto-start master preference, disabled by default.
- Added \`GET /v1/plugins/settings\` and \`POST /v1/plugins/settings\`; malformed or non-boolean updates are rejected.
- Redesigned Toolbox Settings with a master switch and collapsed per-Tool settings sections.
- Each Tool section exposes global availability and its existing component Auto-start preference. The latter continues to use the reserved \`bettervramd_auto_start_tools\` plugin configuration key.
- Kept availability, per-Tool Auto-start preference, global Auto-start master, and runtime state independent.
- The master switch changes only the saved preference. Automatic startup is intentionally not wired in this slice.

## Focused validation

\`\`\`bash
node --check vramd/web/app.js
node --test tests/test_toolbox_navigation.js
.venv/bin/python -m pytest tests/test_plugin_tool_availability.py -q
.venv/bin/python -m pytest tests/test_api_server.py -k "toolbox_auto_start_settings_api" -q
\`\`\`

## Exit criteria

- Settings loads the master value and per-Tool preferences from persistent storage.
- The master preference survives API restart.
- Each Tool section remains collapsed by default.
- Global availability continues to update the existing chat selector.
- Per-Tool Auto-start preferences remain independently editable.
- No plugin is started or stopped by changing these settings.

**Next:** Implement application startup orchestration as a separate slice. It must honor the global master and each eligible Tool's Auto-start preference while leaving manual Start/Stop independent.
