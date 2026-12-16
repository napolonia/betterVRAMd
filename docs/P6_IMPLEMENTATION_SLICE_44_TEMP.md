# betterVRAMd P6 Implementation Slice 44: Toolbox Global Settings

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 43, Toolbox Manage installed plugins  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## Goal

Expose persistent global Tool availability in Toolbox Settings, using the existing application-owned ToolAvailabilityService and API. Keep global availability distinct from per-chat activation.

## Behavior

- List currently installed Tool components from `GET /v1/plugins/tools`.
- Display each Tool's global enabled state and dependency readiness.
- Allow users to enable or disable a Tool globally through `POST /v1/plugins/tools/availability` with plugin_id, component_id and enabled.
- Do not allow enabling a Tool whose declared dependencies are not ready.
- Refresh the chat Tools selector immediately after a global change so every existing and new chat sees the current eligibility boundary.
- Keep per-chat overrides intact. Global disable makes a Tool unavailable to every chat; global enable makes it eligible for selection, without automatically activating it in any chat.
- Refresh settings when entering the Settings subview; provide an explicit refresh control.

## Boundaries

- No new persistence layer or endpoint. Global state remains in ToolAvailabilityStore.
- No per-chat controls on this page.
- No action approvals or permissions are granted by globally enabling a Tool.
- Agent defaults and Integration configuration remain separate work.

## Acceptance criteria

- Settings displays actual installed Tool components and current global state.
- Global changes persist through the existing API and are reflected in Chat Tools.
- Dependency-not-ready Tools cannot be enabled from the UI.
- Global enable does not silently activate a Tool in any conversation.
- Focused frontend tests and JavaScript syntax validation pass.

## Implementation record

- Replaced the Settings placeholder with a live global Tool availability list.
- Added dependency-aware global enable/disable switches.
- Refreshes both global settings and chat Tool inventory after a successful change.
- Reuses the existing backend global availability store/API.

## Validation

User-run validation passed:

```bash
`node --test tests/test_toolbox_navigation.js` — **7 passed**; `node --check vramd/web/app.js` — passed.
```
