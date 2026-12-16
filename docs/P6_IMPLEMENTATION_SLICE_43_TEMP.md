# betterVRAMd P6 Implementation Slice 43: Toolbox Manage Installed Plugins

**Status:** Implemented and user-validated  
**Branch:** \`vmm-sleep-wake\`  
**Predecessor:** Slice 42, live per-chat Tool selector  
**Design reference:** \`docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md\`

## Goal

Replace the Manage page placeholder with the actual installed-plugin inventory and safe package/runtime lifecycle controls. Use the existing application-owned APIs; do not revive the removed descriptor catalog.

## Behavior

- List registered plugin installations from \`GET /v1/plugins\`, including validated manifest metadata, version, status and validation errors.
- Display application-owned runtime availability from \`GET /v1/plugins/runtime\` and per-plugin process state.
- Install a local \`.bvrplugin\` package through \`POST /v1/plugins/install\`; enforce the existing 16 MiB API limit in the UI.
- Update a stopped plugin through \`PUT /v1/plugins/{id}/package\`.
- Start and stop plugin processes through the existing runtime endpoints. Start remains unavailable when the application sandbox runtime is unavailable.
- Uninstall through \`DELETE /v1/plugins/{id}\`, retaining configuration and credentials by default and requiring confirmation.
- Refresh the inventory after lifecycle operations and refresh the chat Tool selector after install/uninstall.
- Report orphaned unregistered plugin directories without automatically adopting, executing or deleting them.

## Boundaries

- Global Tool enable/disable remains in Toolbox Settings, not Manage or chat.
- Plugin configuration, credentials, Integration instances, sandbox overrides and fine-grained component controls remain separate slices.
- Runtime availability is not inferred from package installation; a plugin may be installed while runtime execution is unavailable.
- Package update/uninstall are disabled while a plugin process may still be active or cleanup is pending.
- No plugin code is imported or executed by the browser.

## Acceptance criteria

- Manage displays the actual registered installation inventory and broken-installation diagnostics.
- Install/update/uninstall use the existing validated backend package transactions.
- Runtime Start/Stop use the existing application-owned sandbox service.
- Unregistered directories are reported only; no auto-adoption.
- Focused frontend tests and JavaScript syntax validation pass.

## Implementation record

- Replaced the Manage placeholder with installed-plugin cards, package installation, package update, runtime Start/Stop and safe uninstall with an explicit retain/delete configuration-and-credentials choice.
- Added bounded package upload encoding and status/error rendering.
- Added orphan-directory warning and post-mutation refresh of inventory and chat Tool candidates.

## Validation

User-run validation passed:

\`\`\`bash
`node --test tests/test_toolbox_navigation.js` — **6 passed**; `node --check vramd/web/app.js` — passed.
\`\`\`
