# betterVRAMd P6 Implementation Slice 38: Operational Plugin Toolbox

**Status:** Implemented; initial local validation passed; Toolbox navigation correction committed, revalidation pending  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 37, Chat Tool Activity and Approval UI

## Goal

Replace the retired descriptor-only Tools / Plugins placeholder with a usable WebUI for the installed-plugin backend, and make the harmless `mock-test-tool` fixture operable through the normal chat pipeline.

Slice 37 already provides chat activity rendering, approval controls, and continuation. Slice 38 connects Toolbox management to the installed-plugin/runtime/availability APIs so that the fixture can be installed, started, enabled and tested without relying on manual API calls.

## Scope

- Show installed plugin packages from `GET /v1/plugins`, including manifest identity, discovery status, declared components and Tool actions.
- Show application plugin runtime readiness from `GET /v1/plugins/runtime`.
- Start and stop installed plugin processes through the existing per-plugin runtime endpoints.
- Install a validated `.bvrplugin` package through the existing `POST /v1/plugins/install` endpoint.
- Uninstall through the existing safe uninstall endpoint, retaining plugin configuration by default.
- Show global Tool availability separately from chat activation.
- Manage global Tool availability through `POST /v1/plugins/tools/availability`.
- Manage per-chat activation through the same endpoint with a conversation ID.
- Provide the existing mock fixture installer and a chat-based smoke-test procedure.
- Keep action approvals independent. The UI must not invoke plugin actions through an untrusted or approval-bypassing route.

## Explicit non-goals

- No automatic plugin process start or restart at application startup.
- No unsandboxed fallback or direct browser-to-plugin communication.
- No direct test-action endpoint that bypasses the normal chat dispatch and authorization path.
- No online plugin catalogue, MCP server UI, Integration connection editor, or broad Toolbox redesign beyond the installed-plugin workflow.
- No changes to the still-open lifecycle policy questions in `P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`.

## Implementation

- Replaced descriptor-only HTML with an operational Toolbox: runtime status, package installation, installed plugin cards, global Tool availability and mock fixture instructions.
- Replaced the old descriptor renderer and catalog API calls with installed-plugin discovery, runtime status and Tool availability calls.
- Added explicit Start / Stop and safe Uninstall controls.
- Added per-chat Tool activation controls in Configure → Tools.
- Added package upload using the existing bounded `.bvrplugin` installation endpoint.
- Updated the mock fixture README to use the WebUI as the primary manual test path, with the existing CLI helper retained as an optional fallback.
- Added focused static contract tests in `tests/test_webui_toolbox.js`.
- Follow-up correction: replaced stale three-view Toolbox navigation IDs with the current anchored Install / Installed plugins / Tool availability sections. Added a regression test for the submenu targets.

## Files

- `vramd/web/index.html`
- `vramd/web/app.js`
- `vramd/web/style.css`
- `examples/mock_test_tool/README.md`
- `tests/test_webui_toolbox.js`

## Validation

Pending local validation. Run:

```bash
node --check vramd/web/app.js
node --test tests/test_webui_toolbox.js tests/test_webui_chat_interactions.js
```

Then manually verify:
1. Install the fixture with `.venv/bin/python scripts/install_mock_test_tool.py`.
2. Refresh Toolbox and confirm the installed package and declared actions appear.
3. Start and stop its process from the Installed plugins card.
4. Enable Test Tool globally.
5. Activate Test Tool in a saved chat.
6. Exercise the echo action and approve it.
7. Exercise the controlled failure action and inspect the persisted Tool event.
8. Confirm a fresh application start does not resume or repeat interrupted Tool operations.

## Lifecycle boundary

The Toolbox exposes explicit process Start / Stop controls. It does not infer that global Tool availability means a plugin process should automatically start, and it does not add process auto-restart. The broader startup/component lifecycle questions remain governed by the plugin design document and are not silently resolved by this UI slice.

## Status

Implementation committed to `vmm-sleep-wake`. The initial combined local JavaScript run passed 66/66 tests; a subsequent navigation regression fix and its new test require a focused rerun. This slice makes the existing backend operable from the WebUI but does not claim that startup component preparation or automatic process activation has been implemented.
