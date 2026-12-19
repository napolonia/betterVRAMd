# Toolbox Installation Manager — Implementation Slice 03: Resolver and Preview Plans (Temporary)

**Status:** Checkpoints A–D implemented and user-validated; Slice 03 acceptance criteria met.
**Branch:** \`vmm-sleep-wake\`
**Prerequisites:** Implementation Slice 01 (provider/requirement manifest contract) and Slice 02 (Installation Manager state store and operation journal), both user-validated.
**Accepted design:** \`TB_INSTALLATION_MANAGER_SLICE_01_SHARED_DEPENDENCY_DESIGN_TEMP.md\`, especially checkpoints 5 and 6.

## 1. Objective

Implement the first pure provider resolver and immutable preview-plan builder. It must calculate which installed provider installation can satisfy each declared requirement, identify conflicts and ambiguity, and explain the impact of removing a consumer or package.

This slice is planning only. It must not provision dependencies, download artifacts, create environments, start/stop processes, mutate package/provider state, or execute journal steps.

## 2. Scope

### Included

- Audit the current manifest validator, provider/requirement normalized shape, manager state store, package registry, and existing component readiness resolver before choosing integration points.
- Resolve exact provider IDs against installed provider installations and provider definitions supplied by the package inspection snapshot.
- Enforce provider kind, semantic-version range, scope, coexistence, and instance policy compatibility.
- Prefer a compatible existing Toolbox-managed installation when it satisfies the requirement and sharing policy.
- Use deterministic selection where the design defines a safe preference; report ambiguity rather than selecting arbitrarily.
- Detect missing providers, incompatible versions, singleton conflicts, unsupported provisioning strategies, and unsatisfied required dependencies.
- Produce immutable, serializable install-preview plans containing selected/reused providers, proposed resources/edges, source and integrity metadata, affected consumers, conflicts, warnings, and confirmation requirements.
- Produce uninstall-preview plans that distinguish released edges, providers/resources retained by other consumers, resources eligible for cleanup, user-retained resources, and removals blocked by active references or ownership constraints.
- Bind plans to the exact manager-state snapshot and package/provider input identities used to produce them. Revalidation/execution is deferred to a later transaction slice.
- Add focused pure-function tests. No state-store writes are expected in resolver/preview tests.

### Explicitly excluded

- Provider downloads, cache implementation, SHA-256 verification, wheel resolution/installation, runtime creation, and provisioning rollback.
- Package install/update/uninstall execution or cross-store transaction coordination.
- Integration instance creation/binding or Service instance lifecycle.
- Enablement/Auto-start aggregation, runtime leases, startup/shutdown, and readiness orchestration.
- Capability aliases or fuzzy provider matching. Provider identity matching is exact.
- Automatic provider upgrade/downgrade or opportunistic re-resolution of already committed consumer edges.
- UI/API endpoints and presentation changes.
- Migration of Web Search/SearXNG or removal of the existing package-carried wheel materializer.

## 3. Resolver contract

### Inputs

The resolver should receive explicit immutable snapshots rather than reaching into global services:

- Validated package/component declarations, including normalized \`provides\` and \`requires\`.
- A validated Installation Manager state snapshot.
- Any additional installed provider definitions/package metadata required to associate provider installations with their declared contract.
- Explicit operation context (for example, target consumer identity and requested operation).

The implementation audit must determine the smallest existing application-owned snapshot APIs needed. Do not duplicate package registry or manifest authorities inside the manager state store.

### Matching

A candidate is eligible only when all of the following hold:

1. Exact \`provider_id\` match.
2. Provider kind matches the requirement kind.
3. Provider version satisfies the validated semantic-version range.
4. Provider scope satisfies the requirement's allowed scope.
5. The provider installation is in a lifecycle/verification state eligible for reuse.
6. Coexistence and instance policy permit the requested sharing/selection.
7. The provider is not blocked by a conflicting singleton installation or an incompatible committed consumer constraint.

The resolver must not assume package version equals provider version.

### Selection and conflicts

- Prefer an already-installed compatible Toolbox-managed provider when it satisfies the declared scope and sharing policy.
- Do not silently replace, upgrade, or downgrade a provider used by other consumers.
- Side-by-side providers may coexist only where the provider's declared scope and isolation model permit it.
- A singleton provider conflict is an explicit conflict, not permission to overwrite the installed provider.
- If multiple eligible candidates remain and no accepted deterministic rule distinguishes them, return an ambiguity requiring user resolution.
- Optional requirements may be absent only when the declaration explicitly marks them optional. Required requirements with no candidate are unresolved.
- Preserve existing committed consumer edges. Do not re-resolve them simply because a different candidate is now available.
- Report unsupported provisioning strategies as unsupported plan actions. Do not invent a fallback strategy.

## 4. Install preview plan

The preview is a pure, deterministic result. It should include, at minimum:

- Plan format version and operation type.
- Requested package/component identity and version.
- Stable snapshot identity/digest and relevant existing provider/consumer identities.
- Each requirement and its resolution result.
- Selected provider installation or a proposed new provider installation.
- Whether a provider is reused or would need provisioning.
- Proposed consumer edges and resource identities, without publishing them.
- Exact source/artifact/hash/lock references available from the validated declaration.
- Affected consumers and any singleton/version conflict.
- Unsupported strategies, warnings, and unresolved/ambiguous requirements.
- User confirmations required by the accepted design.
- A deterministic plan digest using the same canonical JSON convention as the operation journal.

A plan with unresolved required dependencies or blocking conflicts is not executable. This slice does not execute plans.

## 5. Uninstall preview plan

The preview must calculate the consequences of releasing only the target consumer's own committed edges.

For each referenced provider/resource, report:

- Remaining consumer edges after the proposed removal.
- Whether the provider/resource remains shared.
- Whether explicit retention/user intent keeps it.
- Whether an active reference recorded in the supplied snapshot blocks immediate removal.
- Whether cleanup is eligible, blocked, or deferred.
- Whether provider provenance points to the package being removed while Toolbox-managed ownership permits the provider installation to remain.
- Package-owned files/configuration versus manager-owned provider resources as distinct outcomes.

Never cascade removal into other consumers. Never infer consent to delete persistent Service data, credentials, or configuration from package removal. If safe ownership transfer cannot be proven, report a blocking condition rather than assuming files can be retained.

## 6. Determinism and immutability

- Identical validated inputs must produce byte-for-byte equivalent canonical plan data and digest.
- Sort provider candidates, affected consumers, proposed edges, warnings, and conflicts by stable identity before serialization.
- Do not include timestamps, random IDs, filesystem traversal order, process state that was not supplied in the snapshot, or other volatile values in the deterministic plan body.
- Plan output must be JSON-safe, bounded, and secret-free.
- The planner must not mutate its inputs or the manager state store.
- The operation journal's existing canonical digest convention should be reused rather than creating a second serialization convention.

## 7. Implementation tasklist

### Checkpoint A — implementation audit

- [x] Inspect manifest v2 normalized provider/requirement shapes and version-range validation.
- [x] Inspect the new manager state record APIs and identify what provider definition metadata is available to resolution.
- [x] Inspect PluginRegistry/package inspection APIs and existing component readiness resolution.
- [x] Trace current package/component identities and how installed manifests can be obtained without duplicating authorities.
- [x] Record the chosen pure resolver inputs/outputs and required model gaps before coding.

### Checkpoint B — pure resolution

- [x] Implement exact provider-ID matching and kind/version/scope checks.
- [x] Implement installed-provider reuse eligibility and deterministic candidate reporting; ambiguous candidates are sorted and never arbitrarily selected.
- [x] Implement side-by-side versus singleton conflict handling.
- [x] Implement missing, incompatible, ambiguous, optional, and unsupported-strategy outcomes.
- [x] Preserve already committed consumer selections; do not opportunistically re-resolve them.

### Checkpoint C — install preview

- [x] Define a versioned JSON-safe plan/result model.
- [x] Include provider selection/reuse/provisioning intent, proposed edges/resources, affected consumers, source pins, warnings, and confirmations.
- [x] Bind the plan to a deterministic input snapshot identity and canonical digest.
- [x] Ensure blocked plans cannot be represented as executable.
- [x] Ensure planning is read-only and does not create journal records.

### Checkpoint D — uninstall preview

- [x] Calculate released edges for the requested consumer/package only.
- [x] Preserve providers/resources with remaining consumers or explicit retention.
- [x] Identify cleanup-eligible and cleanup-deferred resources.
- [x] Identify active-use/ownership constraints supplied by the snapshot.
- [x] Distinguish package-owned data from manager-owned provider resources.
- [x] Ensure no implicit cascade into unrelated consumers.

### Checkpoint E — tests and acceptance

- [x] Add focused resolver tests for matching, SemVer ranges, scope-contract validation, coexistence, deterministic candidate reporting, conflicts, committed-edge preservation, and immutability.
- [x] Add install-preview tests for missing/optional requirements, reuse, provisioning intent, source pins, plan digest, shared-provider deduplication, and immutability.
- [x] Add uninstall-preview tests for two consumers sharing a provider, retained resources, active-use blocks, and supplier-package removal.
- [x] Run only the focused resolver/preview tests plus directly affected manifest/state tests.
- [x] Record exact user-run test command/result and implementation commits below.

## 8. Implementation audit — checkpoint A (2026-12-19)

The current branch was inspected before selecting the resolver boundary.

### Existing authorities and reusable inputs

- \`parse_manifest\` / \`validate_manifest\` return normalized, validated v1/v2 manifests. V2 component declarations already expose normalized \`provides\` and \`requires\`; the version-range grammar is validated in \`validation.py\`, but there is no shared semantic-version comparison/resolution helper.
- \`discover_installed_plugins\` returns a deterministic, read-only snapshot. Each installed plugin includes its validated normalized manifest, package ID/version, and installed/broken status. This is the correct source for installed provider definitions; do not re-read manifests or create a second package metadata registry.
- The proposed package is supplied as a validated manifest/package-inspection result. It must not be added to installed discovery or persisted before preview.
- \`InstallationManagerStateStore.read_state()\` returns an independent validated snapshot containing provider installations, committed consumer edges, resources, user intent, and operation history. The resolver must consume the snapshot and never call mutation methods.
- \`resolve_components\` in \`components.py\` is a separate readiness resolver. Its \`ComponentRecord\` currently omits \`provides\` and \`requires\`, so do not route provider resolution through that catalog or expand it merely to carry provider metadata. The provider resolver should inspect the validated manifest snapshots directly.
- \`PluginRegistry\` remains the package index. It records package identity/version/install directory only; provider declarations remain in installed manifests.

### Gaps and boundaries discovered

1. **Semantic-version comparison:** the manifest validator checks the accepted comparator grammar and SemVer syntax, but does not evaluate ranges. Slice 03 needs a small pure comparator implementing the already-accepted SemVer contract. Do not broaden the grammar or add a new package-manager expression language.
2. **Application capabilities:** manifests can require \`application-capability\`, but the manager state store has no persisted application-capability installation record and consumer edges currently require a manager provider installation ID. No application capability registry/snapshot API was found in the inspected plugin modules. Slice 03 may accept an explicit application-capability snapshot as an input and report a match in preview; persistence/binding of such edges must remain outside this slice until its ownership representation is designed.
3. **Provider supplier provenance:** manager provider records persist provider identity, version, kind, source/artifact/hash, and lock reference, but not the supplying package/component identity. Installed manifests can identify possible definitions, but cannot always prove which package supplied an existing provider installation. For supplier-package removal, the preview must block or mark ownership as unknown when provenance cannot be uniquely established. Do not infer ownership from a matching provider ID alone.
4. **Active-use leases:** the manager state store intentionally does not persist live leases. Existing \`IntegrationUsageTracker\` is an instance-specific runtime authority, not a global provider lease store. Uninstall preview should accept an explicit read-only active-resource/lease snapshot from its caller; it must not invent or persist leases.
5. **Provider definitions versus installations:** provider definitions come from validated package manifests; provider installations come from manager state. Keep those as separate input collections and join them by exact provider ID/version. Never treat a manifest declaration alone as an installed provider.

### Chosen pure resolver boundary

Use explicit input snapshots:
- installed discovery result (validated manifests and package identities);
- proposed validated package manifest plus requested consumer identity;
- manager state snapshot;
- optional application-capability definitions and active-resource/lease references supplied by the caller.

Keep the resolver and preview builder independent of API/Manager wiring in this slice. This allows deterministic unit tests and avoids premature lifecycle integration. Any missing ownership/application-capability information must become a visible unresolved/blocked result, not a guessed binding.

**Audit complete.** The above constraints are now part of this slice's implementation contract. No production code was changed during the audit.

## 9. Implementation — checkpoint B (2026-12-19)

Added \`vramd/plugins/installation_manager_resolver.py\` and exported its public API from \`vramd/plugins/__init__.py\`.

### Public API

- \`compare_versions(left, right)\`: SemVer precedence comparison, including prerelease identifiers and ignoring build metadata.
- \`version_satisfies(version, version_range)\`: evaluates only the manifest's accepted one-to-four AND comparator clauses.
- \`resolve_provider_requirements(...)\`: pure resolution against explicit provider-definition records, a validated manager-state snapshot, a consumer identity, and optional application-capability records.

Provider-definition input records use:
\`\`\`python
{
    "plugin_id": "provider.package",
    "component_id": "provider_component",
    "status": "installed",  # or "proposed"
    "provides": [normalized_provider_declaration],
}
\`\`\`

Installed discovery records are adapted from their validated manifest component declarations by the caller. Proposed package declarations can be passed with \`status="proposed"\`; they can be identified as provisioning candidates but are never treated as already-installed providers.

### Resolution behavior

- Exact provider ID, kind, SemVer range, and allowed scope matching.
- Reuse requires an installed manager record with eligible verification status and an exact match to an installed manifest provider contract.
- Shared/dedicated instance policy and staged/committed/pending-removal consumer references are considered.
- Singleton conflicts block replacement; side-by-side candidates remain separate and multiple viable installations are reported as ambiguity.
- Explicit \`user-selected\` policy always asks for selection rather than auto-selecting.
- Existing committed consumer bindings are preserved when still compatible. If an existing binding is unavailable, incompatible, or points to a different provider ID, the resolver blocks instead of silently rebinding.
- Missing, optional-missing, incompatible-kind/version/scope, definition-conflict, unsupported-strategy, provisioning-required, selection-required, ambiguous, and application-capability-unbound outcomes are explicit.
- A matching application capability remains blocking because the current state schema cannot persist that relationship.
- Results and candidate IDs are sorted deterministically. Inputs are not mutated.
- No manager store writes, journal creation, package changes, downloads, provisioning, filesystem access, or process actions occur.

### Focused tests added

\`tests/test_plugin_installation_manager_resolver.py\` covers SemVer precedence/ranges, exact matching, installed/verification eligibility, proposed provider declarations, optional/missing/incompatible outcomes, singleton and side-by-side handling, ambiguity, explicit selection, dedicated-provider occupancy, pending-removal reservations, unsupported strategies, committed binding preservation, application-capability limitations, and input immutability.

**User validation (2026-12-19):**

\`\`\`bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_installation_manager_resolver.py \
  tests/test_plugin_installation_manager_state.py \
  tests/test_plugin_manifest.py
\`\`\`

Result: `173 passed in 1.31s`.

The resolver, manager state store, and manifest suites all passed. Checkpoint B is validated.

## 10. Implementation — checkpoint C (2026-12-19)

Added `vramd/plugins/installation_manager_plans.py` and exported its public API from `vramd/plugins/__init__.py`.

### Public API

- `build_install_preview_plan(...)`: builds an immutable JSON-safe install preview from explicit package/component identity, normalized requirements, installed/proposed provider definitions, a manager state snapshot, consumer identity, and an explicit package source pin.
- `canonical_json_digest(...)`: uses the same canonical JSON serialization convention as the operation journal (UTF-8, sorted keys, compact separators, non-ASCII preserved, non-finite numbers rejected).
- `InstallationPlanError`: reports invalid preview inputs and plan construction failures.

### Plan behavior

- Records the exact package/component target and a deterministic digest of all planning inputs, including manager state, provider definitions, requirements, source pin, and consumer identity.
- Reuses compatible installed provider installations by creating proposed staged consumer edges only.
- Turns a unique provider declaration proposed by the package being installed into a deterministic provisioning intent. It does not treat an installed provider definition without a reusable installation as permission to provision a replacement.
- Carries the package source pin and provider lock-file reference into the provider intent.
- Proposes a provider-isolated Python environment resource identity for Python runtime providers.
- Deduplicates provider/resource intents when multiple requirements share the same proposed provider, while retaining one distinct staged consumer edge per requirement.
- Reports optional missing requirements as warnings. Missing required providers, ambiguity, conflicts, unsupported strategies, and unbound application capabilities keep the plan non-executable.
- Lists explicit confirmations for provider provisioning. A planned provisioning action can be executable as a reviewed plan; it has not been executed.
- Uses deterministic IDs derived from stable input identities. No timestamps or random IDs enter the preview.
- Rejects secret-bearing input fields and oversized/non-JSON plan data.
- Does not write manager state, create operation journal entries, inspect package files, download artifacts, verify hashes, provision environments, or perform process actions.

### Focused tests added

`tests/test_plugin_installation_manager_plans.py` covers installed-provider reuse, proposed-provider provisioning and source pins, Python runtime resource identity, shared provider deduplication, required/optional missing dependencies, ambiguity, canonical digests, deterministic output, input immutability, target identity validation, invalid upstream source pins, and secret-bearing input rejection.

**User validation (2026-12-19):**

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_installation_manager_plans.py \
  tests/test_plugin_installation_manager_resolver.py \
  tests/test_plugin_installation_manager_state.py \
  tests/test_plugin_manifest.py
```

Result: `193 passed in 1.67s`.

The uninstall preview and all directly related resolver, state-store, and manifest tests passed. Checkpoint D is validated.

Result: `184 passed in 1.44s`.

The install preview, provider resolver, manager state store, and manifest suites all passed. Checkpoint C is validated.

## 11. Implementation — checkpoint D (2026-12-19)

Extended `vramd/plugins/installation_manager_plans.py` with `build_uninstall_preview_plan(...)` and exported it from `vramd/plugins/__init__.py`.

### Inputs and ownership boundary

The planner receives:
- The target package ID and optional component ID (omitted means the whole package).
- A validated manager-state snapshot.
- An explicit active-reference snapshot. Each reference identifies a live provider installation and/or managed resource; this is a read-only input, not a persisted lease store.
- Explicit provider-ownership records linking an installation to its supplying package/component and identifying whether its implementation is `manager-owned`, `package-owned`, or `unknown`.

The state schema does not currently persist the supplying package/component identity for a provider installation. The planner therefore does not infer supplier ownership from provider IDs or location tokens. If other consumers still reference a provider and ownership is absent/unknown, the plan is blocked. If the supplying package is the package being removed, shared use is allowed only when the implementation is explicitly proven manager-owned.

### Plan behavior

- Releases only committed edges belonging to the requested package/component. Staged and pending-removal edges remain unchanged and are surfaced as warnings.
- Preserves all remaining consumer edges and reports their identities per provider/resource. It never cascades removal into another consumer.
- Retains shared providers/resources while any remaining edge references them.
- Uses explicit active references to defer provider/resource cleanup while in use.
- Applies resource retention policy and explicit `retain_data` user intent. A `user_choice` resource without an intent record blocks cleanup; a positive retention choice preserves it.
- Identifies cleanup-eligible, retained, deferred, and blocked resources separately.
- Retains the provider ownership record while a retained/deferred resource still references it.
- Blocks supplier-package removal when other consumers need a provider whose package ownership or independent manager ownership cannot be proven.
- Separates package payload removal, existing Integration configuration-store lifecycle, and manager-owned provider resource decisions. Package removal does not implicitly delete credentials or persistent configuration/data.
- Binds the result to a deterministic input snapshot digest and canonical plan digest. The planner is read-only and performs no filesystem deletion, process actions, state writes, journal creation, or cleanup execution.

### Focused tests added

`tests/test_plugin_installation_manager_plans.py` now covers two consumers sharing a provider/resource, explicit retention, user-choice retention, active-use deferral, supplier-package ownership proof and blocking, staged/pending edge preservation, component-scoped removal, deterministic digest, and input immutability.

**User validation (2026-12-19):**

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_installation_manager_plans.py \
  tests/test_plugin_installation_manager_resolver.py \
  tests/test_plugin_installation_manager_state.py \
  tests/test_plugin_manifest.py
```

## 12. Acceptance criteria

Slice 03 is complete when:

1. Resolution is pure, deterministic, and uses exact provider identities.
2. All compatibility dimensions in this contract are enforced.
3. Conflicts and ambiguities are surfaced, never silently resolved by destructive replacement.
4. Install and uninstall previews are immutable, serializable, secret-free, and snapshot-bound.
5. Shared provider/resource retention and uninstall impact are correctly represented.
6. No provisioning, network, process, package mutation, or journal execution occurs.
7. Focused tests pass and the user validates the checkpoint.

## 13. Checkpoint record

Checkpoint A audit, Checkpoint B resolver, Checkpoint C install preview, and Checkpoint D uninstall preview are implemented and user-validated on 2026-12-19. Checkpoint B passed `173 passed in 1.31s`; Checkpoint C passed `184 passed in 1.44s`; Checkpoint D passed `193 passed in 1.67s`. Slice 03 meets its acceptance criteria.

