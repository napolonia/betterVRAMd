# betterVRAMd P6 Implementation Slice 40: Toolbox Navigation and Page-Shell Scaffolding

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 39, application-owned chat Tool orchestration  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`, especially the Toolbox information architecture, global management/per-chat activation, and WebUI handoff sections.

## Goal

Convert the existing Tools / Plugins navigation into the agreed Toolbox entry point and establish the three agreed page destinations: **Manage**, **Settings**, and **Mock-test**.

This is deliberately a navigation and page-shell slice only. It must not attempt package-management redesign, global settings behavior, mock execution UX, chat Tool selection, approvals, or activity rendering.

## Existing implementation discovered before changes

- `vramd/web/index.html` already contains a Tools / Plugins sidebar group with Discover / Add, Registry, and Manage / Activate destinations.
- The existing `#view-tools` panel is a single view with three legacy subviews: `#tools-discover`, `#tools-registry`, and `#tools-manage`.
- `vramd/web/app.js` validates the top-level `tools` view and switches those legacy subviews through `activateView(viewName, anchor)`.
- The legacy catalog form/list DOM is referenced by existing frontend behavior. Slice 40 must preserve required DOM IDs and avoid breaking those existing handlers while establishing the new navigation shell.
- The chat Configure drawer already has a Tools tab placeholder and an Open Tools / Plugins action. Its behavior is not changed in this slice.

## Scope

1. Rename the sidebar group from **Tools / Plugins** to **Toolbox**.
2. Replace the visible submenu destinations with:
   - **Manage** (`toolbox-manage`)
   - **Settings** (`toolbox-settings`)
   - **Mock-test** (`toolbox-mock-test`)
3. Keep the existing top-level view identity (`tools`) unless source inspection demonstrates a compelling reason to change it. This avoids unnecessary navigation/history compatibility changes.
4. Add three distinct page-shell regions with clear headings and concise descriptions.
5. Keep existing legacy catalog DOM and handlers intact during this transition. Any legacy controls not yet incorporated into the new shells must remain non-destructive and must not be presented as the final Toolbox experience.
6. Ensure direct sidebar navigation, browser back/forward navigation, active-state styling, and default Toolbox landing behavior work consistently.
7. Update only navigation/page-shell frontend tests or static checks needed to prove this slice.

## Non-goals

- Rebuilding package installation, inspection, update, or uninstall.
- Implementing Manage inventory, component lifecycle, readiness, or configuration.
- Implementing global Settings persistence or policy behavior.
- Implementing the Mock-test workflow or runtime controls.
- Implementing chat Tools selection or chat-specific overrides.
- Implementing Tool activity, approvals, cancellation, or Force Quit.
- Changing backend APIs, plugin manifests, runtime, authorization, or scheduler behavior.
- CLI integration.

## Acceptance criteria

- Sidebar visibly says **Toolbox** and exposes exactly Manage, Settings, and Mock-test.
- Each destination opens its own distinct page-shell region with the correct title and anchor.
- The default Toolbox destination is Manage.
- Browser back/forward restores the selected Toolbox destination.
- Active navigation state and `aria-current` are correct for each destination.
- Existing legacy plugin/catalog DOM IDs and event handlers remain present and do not cause runtime errors.
- Existing navigation behavior for Chat, Models, Monitoring, History, Library, Terminal, and Logs remains unchanged.
- Focused frontend tests and static syntax checks pass.

## Implementation record

### Pre-implementation source audit

- Confirmed the existing sidebar and `#view-tools` structure described above.
- Confirmed `activateView` originally recognized `tools-discover`, `tools-registry`, and `tools-manage`; the implementation now routes the three new Toolbox anchors while preserving the legacy DOM separately.
- Renamed the sidebar group to Toolbox and replaced its visible destinations with Manage, Settings, and Mock-test.
- Added distinct Manage, Settings, and Mock-test page shells. Manage is the default landing destination.
- Preserved the legacy catalog form/list DOM IDs and existing plugin refresh/render handlers in a hidden compatibility container. The new Manage shell does not expose the legacy descriptor-management UI as if it were installed-package management.
- Updated `activateView` to select the three Toolbox shells and update the page title/active navigation state. The existing top-level `tools` view and browser-history mechanism remain unchanged.
- Updated the chat Configure shortcut label to Open Toolbox.
- Added `tests/test_toolbox_navigation.js` to cover the visible destinations, page shells/default, hidden legacy DOM compatibility, route selection, active state, and the existing browser-history hook.
- No backend behavior or chat Tool selection behavior changed.

### Validation

Implementation commits: `2116563` (HTML navigation/page shells), `a111f4f` (subview routing), `1cc7b6f` (legacy catalog isolation), `8342174` (hide legacy catalog controls), and `5bdf309` (focused navigation tests). Documentation commits: `2d01348` (slice specification), `a53cda5` (implementation record), and `51214c6` (main design reconciliation). Static source review confirms the three navigation anchors, default Manage route, distinct page shells, hidden legacy DOM compatibility wrapper, and existing `popstate` handler integration. User-run focused validation completed:

```text
node --test tests/test_toolbox_navigation.js: 4 passed, 0 failed
node --check vramd/web/app.js: user validation reported clean
```

The hidden legacy catalog wrapper described above was temporary transition scaffolding. Slice 41 removes it and the associated metadata-only UI/handlers after the user clarified that no legacy placeholder functionality needs to be preserved.
