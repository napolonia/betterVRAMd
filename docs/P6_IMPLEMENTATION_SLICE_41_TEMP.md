# betterVRAMd P6 Implementation Slice 41: Remove Legacy Catalog Placeholders

**Status:** Implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 40, Toolbox navigation and page-shell scaffolding  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## Goal

Remove the obsolete pre-P6 descriptor-catalog UI and its client-side handlers now that the real installed-plugin/runtime foundation and Toolbox architecture exist. Do not retain dead DOM identities or handlers solely for compatibility with the placeholder implementation.

## Scope

- Remove the hidden legacy catalog wrapper and its Discover / Add, Registry, and legacy Manage subviews.
- Remove the old catalog form, permission-grant toggles, catalog refresh/render/update functions, and their event handlers from `vramd/web/app.js`.
- Remove the obsolete chat links that navigated to the catalog placeholder.
- Replace the inaccurate chat composer copy claiming that no executable Tools exist with a clear per-chat Tools area reserved for the agreed live selector.
- Keep the real plugin package, registry, runtime, availability, authorization, approval, and Tool invocation APIs untouched.
- Keep the three Toolbox page shells and navigation/history behavior from Slice 40.

## Explicit boundaries

The removed UI was a metadata-only descriptor catalog. It is not the installed-plugin system. In particular, retain real backend paths and services for installed plugin discovery, package install/update/uninstall, plugin configuration, runtime lifecycle, `GET /v1/plugins/tools`, `POST /v1/plugins/tools/availability`, action authorization, approvals, and chat Tool execution.

The chat selector is not implemented by this cleanup slice. Its UI container is established; the next slice wires it to the real availability API and implements explicit per-chat selection for both new and existing conversations. Do not claim that the selector is functional until that work and its tests are complete.

## Acceptance criteria

- No legacy descriptor-catalog DOM IDs or hidden compatibility wrapper remain.
- No legacy descriptor-catalog renderer, refresh function, state, or form handlers remain in the WebUI.
- The chat no longer claims that executable Tools are unavailable.
- The chat composer exposes a dedicated area for the per-chat Tool selector.
- Real plugin and Tool backend services/APIs remain intact.
- Toolbox Manage, Settings, and Mock-test navigation shells remain unchanged.
- Focused frontend tests and JavaScript syntax validation pass.

## Implementation record

### Source audit and changes

- Confirmed the old catalog UI described itself as metadata-only and non-executable; its form attempted to POST to the obsolete `/v1/plugins` descriptor route and its toggles attempted metadata-only PATCH updates.
- Confirmed that the real P6 APIs are distinct: installed package discovery and lifecycle, Tool inventory, global/chat availability, approvals, and trusted runtime invocation remain in the backend.
- Removed the hidden legacy DOM wrapper and its old catalog subviews/forms/lists/status controls.
- Removed the matching frontend catalog renderer, refresh/update helpers, state, and event handlers.
- Replaced the composer popover's inaccurate "no executable tools" placeholder with a dedicated per-chat Tool list/status mount point. The actual live selector is deferred to the next slice.
- Preserved the Toolbox navigation/page shells and real plugin backend.

### Validation

User-run validation completed:

```text
node --test tests/test_toolbox_navigation.js: 4 passed, 0 failed
node --check vramd/web/app.js: clean
```
