# betterVRAMd P6 Implementation Slice 12: Component Catalog and Dependency Resolution

**Status:** Complete; implemented and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 11, Plugin Process Host and Lifecycle  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> Scope boundary: this slice discovers declared components and computes readiness from an explicit enablement snapshot. It does not persist enablement, activate components, start plugin processes, connect Integrations, or execute Tools.

## 1. Purpose

Build the first application-owned component catalog from validated installed-plugin discovery results. Resolve the manifest-declared dependency graph across plugins, including Tool-to-Integration, Integration-to-Tool, and shared dependencies.

## 2. Included

- Deterministic catalog of components from plugins whose discovery status is `installed`.
- Stable component identity as the pair `(plugin_id, component_id)`.
- Component metadata: owning plugin, name, type, description, Integration type, and declared dependencies.
- Explicit global enablement input; components default to disabled.
- Readiness states:
  - `disabled`: component is not globally enabled.
  - `ready`: component is enabled and all dependencies are enabled and ready.
  - `blocked`: component is enabled but one or more dependencies are missing, unavailable, disabled, or cyclic.
- Blocker references for missing or non-ready dependencies.
- Detection of all members of dependency cycles. Dependants of a cycle are blocked by the relevant dependency but are not themselves mislabeled as cycle members.
- Deterministic ordering and immutable result records.
- Iterative graph traversal and dependency-first resolution to avoid Python recursion limits on large valid installation sets.
- Focused tests using synthetic discovery snapshots; no plugin code is run.

## 3. Excluded

- Persistence/API for global component enablement or per-chat activation.
- Process activation, Integration connection management, shared connection reference counting, or shutdown.
- Runtime health/readiness probes. `ready` here means dependency-graph-ready only, not process- or service-ready.
- Selection among multiple compatible Integration instances.
- Dependency version/capability constraints; manifest v1 dependencies remain exact plugin/component references.
- Permission evaluation, sandbox enforcement, and Tool invocation.

## 4. Resolution rules

1. Only a discovered plugin with status `installed` and a validated manifest contributes components. Broken, orphaned, pending-uninstall, and unavailable installations do not.
2. Component references are globally unique pairs of plugin ID and component ID.
3. No component is enabled by installation. The caller supplies the current enabled-component set.
4. An enabled component with a missing or undiscovered dependency is blocked.
5. An enabled component whose dependency is disabled or blocked is blocked, with the direct dependency listed as a blocker.
6. A dependency cycle blocks every member of that cycle. Components depending on cycle members are blocked through normal dependency propagation.
7. A component with no dependencies is ready when enabled.
8. The resolver is a pure calculation over a discovery snapshot and enablement set. It does not mutate registry, plugin configuration, or runtime state.

## 5. Implementation checklist

- [x] Add immutable component identity, metadata, catalog, and resolution records.
- [x] Build the catalog from validated plugin discovery snapshots.
- [x] Resolve cross-plugin and bidirectional dependencies.
- [x] Handle missing/broken dependencies, disabled dependencies, and cycles.
- [x] Keep components disabled by default and reject enablement references to unknown components.
- [x] Use iterative graph traversal for deep dependency graphs.
- [x] Add focused synthetic tests, including a 1,200-component dependency chain.
- [x] User-run focused validation: `tests/test_plugin_components.py` — **10 passed in 0.12s**.
- [x] Reconcile implementation and dependency-resolution contract with the master design.

## 6. Validation

Run:

```bash
.venv/bin/python -m pytest tests/test_plugin_components.py -q
```

These tests validate catalog construction and dependency graph readiness only. They do not validate persistent enablement, plugin runtime activation, Integration connection lifecycle, or sandbox enforcement.

## 7. Changelog

- 2026-12-15: Added deterministic component catalog and dependency readiness resolver.
- 2026-12-15: Added cycle detection and iterative dependency-first evaluation to handle deep graphs without recursive traversal.
- 2026-12-15: User validation passed: **10 passed in 0.12s**.
