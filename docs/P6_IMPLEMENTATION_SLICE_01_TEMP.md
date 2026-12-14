# P6 Implementation Slice 01 — Plugin Manifest Foundation (Temporary)

**Status:** Ready to implement  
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
- Preserve the existing catalog and API behavior during this slice.

## 3. Explicit boundaries

Not part of Slice 01:

- Installing, updating or removing plugin packages.
- Executing plugin code or starting plugin processes.
- Sandbox implementation or enforcement.
- Credential storage or Integration connections.
- MCP server connections or the MCP adapter.
- Tool invocation, approvals or conversation events.
- Toolbox UI redesign.
- Replacing the existing plugin catalog.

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

## 6. Existing code compatibility

Current foundation inspected on `vmm-sleep-wake`:

- `vramd/plugins/catalog.py`: existing metadata catalog and dormant permission configuration.
- `vramd/plugins/__init__.py`: plugin package exports.
- `/v1/plugins` API routes in `vramd/api/server.py`.
- Tools / Plugins UI in `vramd/web/index.html` and `vramd/web/app.js`.
- `tests/test_plugin_catalog.py`.
- Plugin API coverage in `tests/test_api_server.py`.

The current catalog is explicitly metadata-only and has no executable runtime. Keep it working. The new manifest validator should be a separate, focused contract layer rather than turning catalog entries into executable plugins or reinterpreting legacy permission grants.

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
- [ ] Inspect existing package conventions and Python model/validation dependencies.
- [ ] Settle manifest file format and schema-version strategy.
- [ ] Define plugin-level metadata fields.
- [ ] Define the single-manifest component collection for Tools and Integrations.
- [ ] Define component identity and per-component dependency reference format.
- [ ] Define the minimum Tool/action declaration needed by the later permission and invocation layers.
- [ ] Define the minimum Integration declaration without coupling it to MCP.
- [ ] Record any deliberately deferred fields rather than guessing them.

### B. Implementation
- [ ] Implement manifest parsing/data structures.
- [ ] Implement strict manifest validation.
- [ ] Implement structured, actionable validation errors.
- [ ] Enforce sensible input size/depth and identifier constraints.
- [ ] Export the intended public manifest/validation API.
- [ ] Keep catalog/API/UI behavior unchanged in this slice.

### C. Focused tests
- [ ] Valid plugin containing only Tools.
- [ ] Valid plugin containing only Integrations.
- [ ] Valid plugin containing both component types in one manifest.
- [ ] Valid component-level dependency between Tool and Integration.
- [ ] Valid independent component with no dependency.
- [ ] Duplicate plugin/component/action identifiers.
- [ ] Missing required fields and incorrect field types.
- [ ] Unsupported manifest version.
- [ ] Malformed, duplicate, unresolved or invalid dependency references.
- [ ] Invalid Tool action declarations and permission requirement declarations.
- [ ] Unknown/malformed security-sensitive fields.
- [ ] Oversized or excessively nested input.
- [ ] Confirm validation does not execute code or mutate catalog state.

### D. Completion
- [ ] Run focused manifest tests.
- [ ] Run existing plugin catalog tests.
- [ ] Run focused plugin API tests to confirm compatibility.
- [ ] Review public interfaces and deferred decisions.
- [ ] Update this checklist with completed work.
- [ ] Once Slice 01 is complete, tick the corresponding major item in the main P6 Master Task Checklist.

## 8. Implementation notes and guardrails

- Prefer existing project dependencies and conventions; do not add a schema library without a concrete need.
- Keep parsing and validation independent of filesystem installation and runtime code.
- Treat manifest content as untrusted input.
- Do not let a plugin declare or expand its own effective permissions.
- Keep resource scope separate from action permissions.
- Preserve per-component dependencies; do not promote them to plugin-wide dependencies.
- Do not require every plugin to contain both component types.
- Do not make MCP a special plugin type or a requirement for an Integration.
- Keep this slice small. If a concern belongs to installation, process lifecycle, sandboxing, MCP, or chat execution, record it for the appropriate later work rather than implementing it here.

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
