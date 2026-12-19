# Installation Manager Implementation Slice 01 — Provider and Requirement Manifest Contract

**Status:** Ready for implementation.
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

## 3. Contract decisions to finalize in this slice

The implementation must settle and document the exact v2 contract before changing validation code:

1. **Provider identity:** globally namespaced stable `provider_id`, independent of package/component IDs.
2. **Provider version:** semantic version for the provider contract, distinct from package version.
3. **Provider kind:** finite enum aligned with the manager's first-version domain (component implementation, Python runtime package set, native artifact, managed Service, or application capability only where the latter is represented by a provider declaration).
4. **Coexistence:** explicit side-by-side or singleton behavior, with scope rules.
5. **Scope:** finite supported values; initial executable targets are provider-isolated Python runtime and Service-instance. Existing package payload and application capability are recognized sources/bindings, not arbitrary writable shared directories.
6. **Instance policy:** for Integration/Service providers, define single/multiple instance cardinality and whether consumer sharing is permitted or must be explicitly bound.
7. **Requirement identity:** stable ID unique within its declaring component.
8. **Requirement matching:** exact provider ID, expected kind, supported semantic-version range, allowed scope, and selection policy. No capability aliases or heuristic provider substitution.
9. **Optionality:** required by default; optional only when the consumer explicitly supports degraded operation.
10. **Provisioning reference:** finite application-recognized strategy identifier and declarative data reference only. No shell commands, scripts, arbitrary executable names, credentials, user endpoints, or secrets.

The contract must avoid accepting fields that the current implementation cannot validate meaningfully. If a proposed field has no enforceable first-version semantics, defer it rather than adding speculative schema surface.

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

- [ ] The v2 provider/requirement schema is exact, documented, and validated strictly.
- [ ] V1 manifests continue to validate with unchanged dependency semantics.
- [ ] Provider IDs, requirement IDs, provider versions, and version ranges have deterministic validation.
- [ ] Unsupported kinds, scopes, coexistence/instance/selection values, unknown fields, duplicates, and malformed combinations fail clearly.
- [ ] Validation remains side-effect-free: no filesystem mutation, network access, package imports, or code execution.
- [ ] Package builder and archive inspection accept valid v1 packages as before and correctly validate v2 packages.
- [ ] Focused tests pass; no changes were made to Slice 02, runtime provisioning, or Web Search.

## 7. Checkpoint record

Implementation has not started. Add dated checkpoints here as the contract and validator are completed. Keep this slice focused; provider resolution and persistence belong to later slices.
