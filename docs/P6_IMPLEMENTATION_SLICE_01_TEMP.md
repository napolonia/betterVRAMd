# P6 Implementation Slice 01 — Plugin Manifest Foundation (Temporary)

**Status:** Complete (2026-12-14)  
**Branch:** `vmm-sleep-wake`  
**Design reference:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`  
**Purpose:** Focused implementation plan for the first P6 slice. This file is the working starting point for Slice 01; the main design document remains the source of agreed architectural decisions.

> This is an implementation work plan, not a replacement for the P6 design document. Update the checklist here as Slice 01 progresses. Only update the main P6 Master Task Checklist when the corresponding major task is actually complete.

## 1. Agreed slice

Implement the plugin manifest contract and validation foundation before package installation or executable runtime work.

A plugin has **one manifest** describing the plugin and **all Tools and Integrations it provides**. Each component is independently identifiable and declares its own dependencies. A plugin may provide Tools, Integrations, or both.

The manifest is package-level metadata. It does not grant permissions or authorize execution. betterVRAMd remains the authority for validation, permissions, sandbox policy, installation and runtime safeguards.

## 2. Goals

- Define a versioned, machine-readable plugin manifest.
- Describe plugin identity and metadata.
- Declare every Tool and Integration supplied by the plugin in that same manifest.
- Give each component its own stable identifier and component type.
- Declare dependencies per component, allowing dependencies between Tools and Integrations in either direction.
- Describe Tool actions and their declared requirements sufficiently for later application-side policy enforcement.
- Validate manifests deterministically and report useful, actionable errors.
- Add focused automated tests for valid, invalid and security-relevant manifest input.
- Avoid unintended regressions to unrelated application behavior. Existing plugin/Tools backend and WebUI placeholders are not compatibility requirements and may be replaced in later implementation slices.

## 3. Explicit boundaries

Not part of Slice 01:

- Installing, updating or removing plugin packages.
- Executing plugin code or starting plugin processes.
- Sandbox implementation or enforcement.
- Credential storage or Integration connections.
- MCP server connections or the MCP adapter.
- Tool invocation, approvals or conversation events.
- Implementing the finished Toolbox UI (deferred to its appropriate later slice).

The existing plugin/Tools UI and backend surfaces are placeholders, not established product behavior or a binding architecture. They may be redesigned, replaced or removed when the later slices implement the agreed system. Do not spend Slice 01 effort preserving placeholder-specific UI, API shapes or catalog assumptions. Keep only compatibility that is demonstrably needed by unrelated application behavior.

Do not treat manifest declarations, existing catalog grants, or plugin-provided metadata as authorization. Runtime enforcement will be implemented by betterVRAMd in later slices.

## 4. Manifest contract: required concepts

The exact field names and detailed schema are to be settled during implementation, while preserving these agreed requirements.

### Plugin-level metadata

- Manifest/schema version, so future contract changes can be validated explicitly.
- Plugin identifier.
- Display name.
- Plugin version.
- Optional description and publisher/author metadata where useful.
- A declaration containing all components supplied by this plugin.

### Component declarations

Each component declaration must include:

- A stable component identifier, unique within the plugin.
- Its component type: Tool or Integration.
- Human-readable name and description.
- Component-specific dependencies.
- Any type-specific metadata required by the component contract.

A component dependency must identify the required component unambiguously. The validator must reject malformed references, duplicate component IDs and references that cannot be resolved within the declared package contract. Cross-plugin dependency resolution belongs to the later dependency/runtime work; do not silently assume all dependencies are local.

### Tool declarations

A Tool declaration must describe its model-facing identity and its available actions. Actions must be individually identifiable and carry declarations of the permissions/policy requirements that betterVRAMd will later evaluate.

The manifest is declarative: it does not define or execute the application's authorization decision. Action argument schemas and the final invocation/result contract should be designed to support later validation and execution without implementing those systems in this slice.

### Integration declarations

An Integration declaration must identify the capability/connection type it provides and expose the metadata needed for Tools to declare dependencies on it. Do not couple the Integration contract to MCP; MCP is a later native adapter into betterVRAMd's Integration/Tool model.

## 5. Validation requirements

Validation should cover, at minimum:

- Supported manifest/schema version.
- Required fields, field types, length and format constraints.
- Stable identifier syntax and uniqueness.
- Valid component types and type-specific structure.
- Valid dependency declaration shape and duplicate dependencies.
- Dependency reference consistency, including clear handling of local versus external references.
- Valid Tool action identifiers and declarations.
- Rejection of unknown or malformed security-sensitive declarations rather than permissive interpretation.
- Useful errors that identify the manifest field/component involved.
- Safe handling of malformed input and reasonable input-size/depth limits.

Validation must be deterministic and side-effect free. It must not import or execute plugin code, access credentials, connect to services, or modify the catalog.

## 6. Existing code, placeholders and compatibility

The existing plugin/Tools surfaces in the backend and WebUI are placeholders. They are not implemented product behavior, a finalized API contract, or an architectural constraint. In particular:

- `vramd/plugins/catalog.py` and its dormant permission configuration are placeholder/catalog scaffolding, not an implemented plugin runtime or authoritative permission model.
- `/v1/plugins` routes and related API shapes may be replaced when the real plugin lifecycle and API are designed in later slices.
- Tools / Plugins UI in `vramd/web/index.html` and `vramd/web/app.js` may be redesigned or rebuilt. Do not preserve placeholder layout, interaction patterns or assumptions merely for backward compatibility.
- Existing plugin catalog/API tests should be reviewed for what they actually protect. Keep tests for unrelated behavior and useful invariants; revise or replace tests that only lock in placeholder behavior when the real implementation arrives.

Slice 01 remains deliberately narrow: add the manifest contract and validator without prematurely implementing installation, runtime, permissions, integrations or UI. Its validator should remain a focused, side-effect-free contract layer. Later slices may replace placeholder backend/UI pieces as needed to implement the agreed architecture.

Likely initial module layout (adjust only if repository conventions suggest a better fit):

```text
vramd/plugins/
    __init__.py
    catalog.py
    manifest.py       # manifest data contract / parsing
    validation.py     # validation and structured errors
```

Avoid creating extra abstraction layers unless the actual implementation needs them.

## 7. Implementation checklist

### A. Contract design
- [x] Inspect existing package conventions and Python model/validation dependencies. (No schema-validation dependency is needed; use the standard library.)
- [x] Settle manifest file format and schema-version strategy. (UTF-8 JSON, root manifest_version: 1.)
- [x] Define plugin-level metadata fields. (plugin.id, name, version, optional description and publisher.)
- [x] Define the single-manifest component collection for Tools and Integrations. (Root components array.)
- [x] Define component identity and per-component dependency reference format. (Unique component id; dependency references use plugin_id + component_id.)
- [x] Define the minimum Tool/action declaration needed by the later permission and invocation layers. (Tools declare named actions and permission identifiers.)
- [x] Define the minimum Integration declaration without coupling it to MCP. (Integration declares an integration_type capability identifier.)
- [x] Record any deliberately deferred fields rather than guessing them. (See implementation notes below.)

### B. Implementation
- [x] Implement manifest parsing/data structures.
- [x] Implement strict manifest validation.
- [x] Implement structured, actionable validation errors.
- [x] Enforce sensible input size/depth and identifier constraints.
- [x] Export the intended public manifest/validation API.
- [ ] Confirm the manifest work does not cause unintended regressions to unrelated application behavior. Do not treat placeholder plugin/Tools API or UI behavior as a compatibility requirement.

### C. Focused tests
- [x] Valid plugin containing only Tools.
- [x] Valid plugin containing only Integrations.
- [x] Valid plugin containing both component types in one manifest.
- [x] Valid component-level dependency between Tool and Integration.
- [x] Valid independent component with no dependency.
- [x] Duplicate JSON object keys and component/action identifiers.
- [x] Missing required fields and incorrect field types.
- [x] Unsupported manifest version.
- [x] Malformed, duplicate, unresolved or invalid dependency references.
- [x] Invalid Tool action declarations and permission requirement declarations.
- [x] Unknown/malformed security-sensitive fields.
- [x] Oversized or excessively nested input.
- [x] Confirm validation does not execute code or mutate catalog state.
- [x] Re-run focused manifest tests after final contract-review refinements. (2026-12-14: manifest and catalog tests passed, 44 total.)

### D. Completion
- [x] Re-run focused manifest and catalog tests after final contract-review refinements. (2026-12-14: 44 passed in 0.19s.)
- [x] Review existing plugin catalog/API tests; retain only checks that protect useful current behavior or unrelated invariants. (The current API tests exercise placeholder routes and are not an acceptance gate for this isolated manifest layer.)
- [ ] Run relevant regression tests if shared application behavior changes. No shared application behavior was changed in this slice.
- [ ] Review public interfaces and deferred decisions.
- [ ] Update this checklist with completed work.
- [ ] Once Slice 01 is complete, tick the corresponding major item in the main P6 Master Task Checklist.

## 8. Implementation notes and guardrails

- Prefer existing project dependencies and conventions; do not add a schema library without a concrete need.
- Do not let placeholder plugin/Tools backend or WebUI structures dictate the final architecture. Rebuild them in the appropriate later slices when required.
- Keep parsing and validation independent of filesystem installation and runtime code.
- Treat manifest content as untrusted input.
- Do not let a plugin declare or expand its own effective permissions.
- Keep resource scope separate from action permissions.
- Preserve per-component dependencies; do not promote them to plugin-wide dependencies.
- Do not require every plugin to contain both component types.
- Do not make MCP a special plugin type or a requirement for an Integration.
- Keep this slice small. If a concern belongs to installation, process lifecycle, sandboxing, MCP, or chat execution, record it for the appropriate later work rather than implementing it here.

### Contract decisions and deliberately deferred fields

The first contract uses UTF-8 JSON with manifest_version: 1. Plugin identity is grouped under plugin; all component declarations are in the root components array. Component types are tool and integration. Dependencies are explicit references containing both plugin_id and component_id: references to the current plugin must resolve inside this manifest, while references to another plugin are preserved for later package-level resolution.

Every component requires a non-empty description and an explicit dependencies array (empty when independent). Tool actions declare stable IDs, names, descriptions and an explicit permissions array, which may be empty when no action permission is required. These identifiers are declarations only. Action argument schemas, result/error schemas, Integration configuration schemas, runtime selection of multiple Integration instances, and cross-plugin dependency resolution are deferred to later slices/design closure. Integration declarations use an implementation-neutral integration_type; MCP is not a manifest component type.

The parser rejects duplicate JSON object keys and non-standard JSON constants. Validation rejects unknown fields, enforces semantic-version syntax (including numeric leading-zero rules), requires action descriptions, caps the UTF-8 document at 256 KiB, limits nesting depth to 32, and does not execute code or access external resources.

## 9. Decisions confirmed for this slice

- One plugin has one manifest.
- That manifest describes all Tools and Integrations supplied by the plugin.
- A plugin may supply Tools, Integrations, or both.
- Components have independent identities and component-level dependencies.
- Dependencies may connect Tools and Integrations in either direction.
- betterVRAMd, not the plugin, remains responsible for authorization and enforcement.

## 10. Change log

- 2026-12-14: Created as the focused working plan for P6 Slice 01.
- 2026-12-14: Confirmed one manifest describes all Tools and Integrations supplied by a plugin.
- 2026-12-14: Implemented the initial JSON manifest parser, strict validator, public exports and focused test suite; test execution and compatibility checks remain.
- 2026-12-14: Clarified that existing plugin/Tools backend and WebUI surfaces are placeholders, not compatibility constraints; later slices may replace them. Slice 01 should preserve unrelated application behavior, not placeholder-specific behavior.
- 2026-12-14: User will run requested local tests and report results. Do not use Desktop Commander for routine testing; make implementation changes through GitHub unless the user asks otherwise.
- 2026-12-14: User reported `pytest -q tests/test_plugin_manifest.py tests/test_plugin_catalog.py`: 34 passed in 0.22s. This was before the final contract-review refinements, so a focused rerun is required.
- 2026-12-14: Contract review found that action descriptions were described as part of the manifest contract but were optional in validation, and the initial version regex accepted invalid SemVer forms. Validation now requires action descriptions and applies stricter SemVer rules; tests cover both.
- 2026-12-14: Final user-run validation after those refinements: `pytest -q tests/test_plugin_manifest.py tests/test_plugin_catalog.py` passed 44 tests in 0.19s. Slice 01 closed and its result reconciled into `P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`.
- 2026-12-14: Reviewed the existing plugin API tests. They exercise placeholder plugin-management routes, so they are not an acceptance gate for the isolated manifest foundation.
