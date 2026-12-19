# Installation Manager Implementation Slice 01 — Provider and Requirement Manifest Contract

**Status:** Completed and user-validated.
**Parent design:** [Accepted shared dependency design](TB_INSTALLATION_MANAGER_SLICE_01_SHARED_DEPENDENCY_DESIGN_TEMP.md)
**Permanent architecture:** [Toolbox Architecture, Section 17](TOOLBOX/TOOLBOX_ARCHITECTURE.md)
**Branch:** `vmm-sleep-wake`

## 1. Objective

Introduce the declarative provider/requirement contract needed to describe cross-package shared dependencies. Extend strict manifest validation while preserving manifest-v1 behavior for existing packages and fixtures.

This is a contract and validation slice only. It establishes what a package may declare, not how dependencies are installed or resolved.

## 2. Scope

### In scope

- Define the next manifest schema version and its exact JSON shape for component-level `provides` and `requires`.
- Define finite provider kinds, supported scopes, coexistence values, instance policies, and selection modes.
- Define stable provider IDs and requirement IDs, provider semantic versions, and the supported semantic-version range grammar.
- Define validation rules for duplicate IDs, malformed versions/ranges, unknown fields/enum values, invalid kind/scope combinations, and inconsistent declarations.
- Preserve existing component fields and manifest-v1 exact `plugin_id`/`component_id` dependencies.
- Define deterministic parsing behavior and useful field/component-specific validation errors.
- Add focused fixtures and tests for valid and invalid v1/v2 manifests.
- Document the compatibility boundary: v1 packages continue to validate; v2 provider declarations are descriptive metadata only at this stage.

### Out of scope

- Provider candidate discovery, graph resolution, version conflict decisions at runtime, or dependency planning.
- Provider state store, consumer-edge persistence, operation journal, or recovery.
- Network access, upstream downloads, SHA verification, download cache, wheel installation, or runtime provisioning.
- Changes to package archive limits, package builder behavior, or current wheel materialization.
- Changes to IntegrationConfigStore, credentials, Integration leases, ManagedServiceHost, package Start/Stop, or Auto-start.
- Web Search/SearXNG manifest migration or package rebuild.
- Any edit to Integration Connections Slice 02.

## 3. Finalized manifest-v2 contract

Manifest version 2 is the first version that may carry provider metadata. Manifest version 1 remains fully supported with its existing shape and exact component-dependency semantics. V2 metadata is declarative only: this slice validates and preserves it but does not resolve providers or activate/provision anything.

### 3.1 Component-level shape

A component may omit both arrays; the normalized v2 result supplies empty arrays. Provider IDs are globally unique across all components in one manifest. Requirement IDs and required provider IDs are unique within each declaring component. Requirements may refer to providers in other packages or to application-registered capabilities; this validator does not require the provider to be installed or declared in the same archive.

Example:

\`\`\`json
{
  "manifest_version": 2,
  "plugin": {
    "id": "sample.search",
    "name": "Sample Search",
    "version": "1.0.0"
  },
  "components": [
    {
      "id": "search",
      "type": "tool",
      "name": "Search",
      "description": "Search the web",
      "dependencies": [],
      "actions": [
        {
          "id": "query",
          "name": "Search",
          "description": "Run a search",
          "permissions": ["network.search"]
        }
      ],
      "provides": [],
      "requires": [
        {
          "id": "search-engine",
          "provider": "org.example.search.engine",
          "version": ">=1.0.0 <2.0.0",
          "kind": "service",
          "scopes": ["service-instance"],
          "selection": "reuse-compatible",
          "optional": false
        }
      ]
    },
    {
      "id": "engine",
      "type": "service",
      "name": "Search engine",
      "description": "Managed local search service",
      "dependencies": [],
      "provides": [
        {
          "id": "org.example.search.engine",
          "version": "1.2.0",
          "kind": "service",
          "coexistence": "side-by-side",
          "scope": "service-instance",
          "instances": {
            "cardinality": "multiple",
            "sharing": "shared"
          },
          "provisioning": {
            "strategy": "managed-service"
          }
        }
      ],
      "requires": []
    }
  ]
}
\`\`\`

### 3.2 Provider declaration

Each entry in \`provides\` has exactly these fields:

- \`id\`: lowercase reverse-domain identifier, at most 160 characters, with at least two dot-separated segments.
- \`version\`: exact semantic version using the existing package SemVer grammar.
- \`kind\`: one of \`integration\`, \`service\`, or \`python-runtime\`.
- \`coexistence\`: \`singleton\` or \`side-by-side\`.
- \`scope\`: \`package\`, \`service-instance\`, or \`provider-isolated\`.
- \`instances\`: required for Integration and Service providers, and forbidden for Python runtime providers. Exact shape: \`{"cardinality":"single|multiple","sharing":"shared|dedicated"}\`.
- \`provisioning\`: an exact strategy object:
  - Integration: \`{"strategy":"package-payload"}\`, declared by an Integration component with \`scope:"package"\`.
  - Service: \`{"strategy":"managed-service"}\`, declared by a Service component with \`scope:"service-instance"\`.
  - Python runtime: \`{"strategy":"python-wheel-set","lockfile":"relative/path.json"}\`, declared by an Integration or Service component with \`scope:"provider-isolated"\`. The lock-file path is package-relative, uses forward slashes and safe path segments, and ends in \`.json\`.

No package may declare an application capability as a provider. Those providers are registered by betterVRAMd itself. Provider strategy inputs beyond the Python lock-file reference are not accepted in v2.

### 3.3 Requirement declaration

Each entry in \`requires\` has exactly these fields:

- \`id\`: lowercase stable identifier, unique within the component.
- \`provider\`: exact lowercase reverse-domain provider ID.
- \`version\`: one to four space-separated SemVer comparator clauses. Supported operators are \`=\`, \`>\`, \`>=\`, \`<\`, and \`<=\`; clauses are combined with logical AND. Examples: \`=1.2.3\`, \`>=1.2.0 <2.0.0\`. Wildcards, caret/tilde ranges, OR expressions, commas, and duplicate comparator operators are not supported.
- \`kind\`: \`integration\`, \`service\`, \`python-runtime\`, or \`application-capability\`.
- \`scopes\`: a non-empty, duplicate-free array drawn from \`package\`, \`service-instance\`, \`provider-isolated\`, and \`application\`. The requirement must include the scope associated with its kind: Integration/package, Service/service-instance, Python runtime/provider-isolated, application capability/application.
- \`selection\`: \`reuse-compatible\`, \`dedicated\`, or \`user-selected\`. Application capabilities must use \`reuse-compatible\`.
- \`optional\`: optional boolean, defaulting to \`false\`.

The validator checks range syntax, not whether the range is satisfiable or whether an installed provider meets it. Runtime semantic-version comparison and candidate resolution belong to the resolver slice.

### 3.4 Validation and normalization

- V1 continues to reject \`provides\`/\`requires\` as unknown fields and returns its existing normalized shape.
- V2 accepts only the fields above, rejects unknown keys and unsupported enum/strategy values, and returns normalized \`provides\`/\`requires\` arrays on every component.
- Provider IDs are unique across the manifest. Requirement IDs and provider requirement targets are unique within a component.
- Provider kind, component type, scope, instance policy, and provisioning strategy combinations are checked as one contract.
- Application capabilities may be required but cannot be declared by package content.
- Malformed non-string enum values must produce ordinary \`ManifestValidationError\` issues, never raw \`TypeError\`.
- Validation remains side-effect-free and performs no file access, network access, package imports, provider lookup, or execution.

## 4. Compatibility and migration rules

- Manifest v1 remains supported without rewriting installed packages.
- V1 exact component dependencies keep their current meaning and continue through the existing readiness resolver.
- V2 `provides`/`requires` declarations do not cause provider resolution or provisioning in this slice.
- Do not silently translate a v1 component reference into a provider requirement.
- Unknown manifest versions fail with the existing clear unsupported-version behavior.
- Package builder, archive inspection, install/update/uninstall, and current package fixtures must retain their existing behavior for v1.
- New v2 fixtures must prove strict rejection of unknown or malformed provider metadata.
- No automatic manifest migration or Web Search package changes.

## 5. Implementation approach

1. Inspect the current manifest model, parser, validator, package fixtures, and package-builder validation path. Reuse existing validation conventions rather than introducing a parallel schema engine.
2. Write the finalized v2 field contract and semantic-version range grammar in this slice before coding.
3. Add typed internal representations only where they improve validation and future resolver handoff; avoid introducing provider runtime classes prematurely.
4. Extend validation with explicit version dispatch: preserve the v1 validator behavior and apply the new provider contract only to v2.
5. Add focused tests for v1 compatibility, valid v2 declarations, cross-package identity syntax, version/range parsing, duplicates, unknown values, invalid kind/scope/instance combinations, and malformed structures.
6. Run targeted manifest/package-builder tests. Do not run broad unrelated suites as part of this slice unless a focused regression requires them.
7. Record exact changed files, test commands/results, and any deferred contract fields in the completion checkpoint.

## 6. Acceptance criteria

- [x] The v2 provider/requirement schema is exact, documented, and validated strictly.
- [x] V1 manifests continue to validate with unchanged dependency semantics.
- [x] Provider IDs, requirement IDs, provider versions, and version ranges have deterministic validation.
- [x] Unsupported kinds, scopes, coexistence/instance/selection values, unknown fields, duplicates, and malformed combinations fail clearly.
- [x] Validation remains side-effect-free: no filesystem mutation, network access, package imports, or code execution.
- [x] Package builder and archive inspection accept valid v1 packages as before and correctly validate v2 declarations, including required lock-file member presence.
- [x] Focused tests pass; no changes were made to Slice 02, runtime provisioning, or Web Search.

## 7. Checkpoint record

### 2026-12-19 — Implementation checkpoint 1: manifest v2 contract and validation

Implemented:

- Added manifest version 2 while retaining manifest-v1 validation and its original normalized component shape.
- Added strict component-level `provides` and `requires` metadata validation.
- Added globally unique reverse-domain provider IDs, per-component requirement IDs, provider versions, and deterministic AND-only SemVer comparator ranges.
- Added finite provider kinds/scopes, coexistence, Integration/Service instance policies, provisioning strategy matching, and safe package-relative Python lock-file references.
- Added application-capability requirements for betterVRAMd-registered capabilities. Package manifests cannot declare application capabilities as providers.
- Added package inspection checks that referenced Python provider lock files exist as regular package members and are non-empty.
- Added focused tests in `tests/test_plugin_manifest.py`, `tests/test_plugin_package.py`, and `tests/test_plugin_package_builder.py`.

Commits:

- Validator and v2 contract: `ac5be7f`
- Malformed enum hardening: `5ae156c`, `d5a8a12`, `1b287ef`
- Application capability requirements: `b40824d`, `67cce0b`, `916132f`, `e92f260`, `8011a47`
- Manifest validation tests: `1c2c2ab`
- Package inspection lock-file validation: `a62dcd5`
- Package tests: `65d9bc7`, `29caabe`
- Package builder v2 requirement test: `d977c1c`
- Finalized schema contract documentation: `08be859`

**User validation completed on 2026-12-19:**

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_manifest.py \
  tests/test_plugin_package.py \
  tests/test_plugin_package_builder.py \
  tests/test_plugin_components.py
```

Result: **167 passed in 2.11s**.

The initial run exposed one stale test that still expected manifest version 2 to be rejected. The validator correctly supports v2; the test was updated to reject unsupported values (`0`, `3`, `-1`, `True`, and `"2"`) instead. Test-only fix: `b5766f3` (`test: update unsupported manifest version cases`).

No provider resolution, state persistence, downloads, runtime provisioning, or Web Search migration was implemented. Slice 02 remains untouched.
