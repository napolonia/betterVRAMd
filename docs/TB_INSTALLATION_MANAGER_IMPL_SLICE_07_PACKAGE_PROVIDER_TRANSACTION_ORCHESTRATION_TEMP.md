# Installation Manager Implementation Slice 07: Package and Provider Transaction Orchestration (Temporary)

**Status:** Package install, shared-aware removal, and package update transaction paths are implemented and user-validated through the D.10b API checkpoint. The full API server module passes (225 tests), and the package update execution module passes (72 tests). End-to-end Web Search runtime verification remains open.
**Branch:** vmm-sleep-wake
**Previous slice:** Slice 06, Provider-Specific Integration Launch Wiring (accepted 2026-12-19).
**Primary objective:** Make a validated `.bvrplugin` install an application-owned transaction that stages package content and all required shared providers, then commits the package/provider graph with recoverable compensation.
**Related follow-up:** Shared-aware package install, update, and uninstall behavior must preserve provider installations still consumed elsewhere. Update orchestration is now included in this slice and has passed focused and full API verification.

## 1. Scope and guardrails

- Build on the existing manifest, package inspection/materialization, provider resolver, preview plans, state store/journal, artifact cache, provider environment staging/publication, and provider-backed Integration launch work.
- Do not replace or duplicate the existing PluginRegistry, package archive inspector, Integration configuration store, credential store, provider environment manager, or Managed Service host.
- Keep package-authored code non-executable during installation. Provider provisioning remains application-owned and strategy-specific.
- Preserve the existing package-carried wheel materializer and package-backed Integration launch path as the compatibility path. Do not silently migrate existing packages.
- Treat a provider as shared by its committed consumer edges, not by the package that originally declared it. Removing or updating one consumer must not remove a provider still required by another consumer.
- Do not delete shared files, resources, or persistent data merely because a supplying package is removed.
- Keep each implementation checkpoint small. User runs focused tests and reports results; do not assume test execution locally.
- Do not introduce unrelated timeout, security-hardening, UI, catalogue, signing, or distribution work.
- The journal must distinguish pre-commit compensation from post-commit pending activation/cleanup. Never roll back a graph after the durable commit marker has been written.

## 2. Checkpoint A — Existing implementation audit (complete)

### 2.1 Existing package install boundary

- `installation.py::install_package()` inspects and materializes a package into a private staging directory, materializes legacy package-carried runtime wheels for component runtimes, then renames the staging directory to its canonical package directory. It returns only after package payload publication.
- `transaction.py::install_and_register()` composes package publication with PluginRegistry registration. If registration fails, it removes only the newly published package after checking its directory identity. It has no InstallationManager state, provider resolution, provider staging, journal, or recovery integration.
- The current package install primitive does not expose a durable staged-package handle that a higher-level manager can coordinate with provider staging before publication. A deliberate staging/publication seam is required; do not bypass its archive/path/integrity validation.

### 2.2 Existing update and uninstall boundaries

- `updates.py::update_plugin_package()` validates a strictly newer matching package, materializes it (including the legacy runtime wheel path), quarantines the old package, publishes the new directory, updates PluginRegistry, then removes the quarantine. It restores the prior package if the registry update fails and reports cleanup-pending when old-package cleanup fails. It does not reconcile provider requirements or manager graph state.
- `uninstallation.py::uninstall_plugin()` quarantines the package, unregisters it, then removes the quarantine. It can separately apply the existing config/credential data policy. It does not consult manager consumer edges, shared provider ownership, active provider/resource references, or InstallationManager preview decisions.
- These existing functions are useful package-level primitives and regression contracts. The new manager must coordinate them deliberately rather than layering a second conflicting lock/quarantine/rollback implementation around them.

### 2.3 Existing manager planning and durable state

- `installation_manager_plans.py::build_install_preview_plan()` creates a deterministic, read-only plan for one target component consumer. It resolves that component's requirements, reuses compatible installed providers or proposes provider installations, resources, and staged consumer edges. Provider/resource/edge proposals are deduplicated within that one plan, not across a whole multi-component package install.
- The install preview currently takes one `component_id`, one consumer identity, and that component's requirements. A package can declare several components and each can have its own requirements. The transaction boundary must therefore decide how to aggregate per-component plans, deduplicate common proposed providers/resources across components, and produce one package-level commit without silently omitting component requirements.
- `build_uninstall_preview_plan()` is read-only and can target a package or one component. It releases only committed target edges, retains shared providers/resources, defers active-use cleanup, respects resource retention/user intent, and blocks removal when supplier ownership for remaining consumers cannot be proven. It consumes explicit active-reference and provider-ownership snapshots.
- `InstallationManagerStateStore` owns provider, consumer-edge, resource, user-intent, and operation-journal records. It uses strict versioned JSON, validation, atomic replacement, and an in-process lock.
- `create_operation()` persists a planned operation; `transition_operation()` persists phase/step/pending-work changes; `commit_operation()` atomically upserts new provider/resource/consumer records and writes the operation commit marker in the same manager-state file replacement.
- The current `commit_operation()` API supports additions/upserts but has no explicit atomic remove/update sets for releasing edges or deleting provider/resource records as part of a graph commit. `replace_state()` exists but should not be used as an unguarded read-modify-write substitute because it can overwrite concurrent state changes.
- `classify_recovery()` is a deterministic read-only classifier. It does not resume operations, compensate external side effects, restore package registry/filesystem state, or reconcile post-commit activation/cleanup.
- Journal steps have generic action/resource IDs, status, result, and compensation dictionaries. Operation snapshots are digest-validated. The executor contract must make step intent/result persistence and compensation idempotent and specific to the resource being changed.

### 2.4 Existing provider primitives

- Slice 04 supplies the strict Python wheel lockfile, exact artifact acquisition, SHA-256 verification, and verified content-addressed cache.
- Slice 05 supplies provider-isolated CPython environment staging, exact wheel-closure installation, atomic publication, and ownership-aware staged/published rollback.
- Slice 06 supplies read-only committed-provider resolution and explicit provider-backed Integration launch. Real WSL/Linux Bubblewrap acceptance passed: **1 passed, 16 deselected in 2.41s** (2026-12-19).
- Provider environment publication is a prepared resource side effect, not the manager-state graph commit. A published environment must remain unreferenced until the manager graph commit succeeds; pre-commit failure compensates only the exact environment created by that operation.
- Package registry and InstallationManager state are separate atomic stores. There is no cross-file atomic transaction. The journal must coordinate their ordered side effects, compensation, and restart recovery with one explicit logical graph commit point.

### 2.5 Audit conclusions

1. A real `.bvrplugin` install is not yet available through the Installation Manager. The existing `install_and_register()` path installs package payload plus registry record only; it does not provision shared providers or commit provider consumer edges.
2. The transaction needs a safe package staging/publication API so the package payload can be validated and staged alongside provider environments before any canonical package/registry/graph state is published.
3. The manager must create one immutable plan from one state snapshot, persist that plan and digest in the journal before side effects, and revalidate the state snapshot/target before applying it.
4. Multi-component package requirements need a package-level aggregate plan. Shared proposed providers/resources must be deduplicated across components while retaining one distinct consumer edge per component requirement.
5. The manager commit must atomically publish all new provider records, resources, consumer edges, and the commit marker. The package registry remains a separate store and requires journaled ordering/recovery.
6. Pre-commit failure compensates only operation-owned package/provider staging/publication and leaves the previous committed package/provider graph intact. A failure after graph commit is not a rollback; it becomes activation/cleanup-pending work.
7. Update and uninstall must consume the shared-aware preview decisions. Provider/resource deletion is permitted only after no committed consumers remain, no active lease/reference remains, retention permits cleanup, and ownership is proven. Package removal does not imply provider removal.
8. The implementation must preserve legacy package-carried runtime materialization until a separately accepted package migration changes the package contract and its Integration launch binding.

## 3. Checkpoints

### Checkpoint B — Transaction contract and package-level plan

- [x] Define the package-level transaction plan over every component's declared provider requirements using one immutable manager-state snapshot.
- [x] Deduplicate proposed provider installations and provider resources across components while preserving every distinct consumer edge.
- [x] Define deterministic operation IDs, plan digest/snapshot validation, package source identity, exact lockfile references, and the package target identity.
- [x] Define package staging, provider staging/publication, registry publication, graph commit, activation, cleanup, and compensation ordering.
- [x] Define the one logical graph commit point and exact pre-/post-commit failure semantics.
- [x] Define concurrency handling for manager-state changes between preview and apply. Do not overwrite a newer manager state snapshot.
- [x] Add focused pure-plan tests before adding side effects.


**Checkpoint B implementation notes (initial aggregate-plan increment):**

- Added `build_package_install_preview_plan()`. It builds a component plan for every package component against the same supplied manager-state snapshot and package source pin.
- Component inventory is normalized and sorted before planning. Duplicate/invalid component identities and malformed requirements collections are rejected.
- Proposed provider installations and provider resources are deduplicated across component plans by their deterministic identities. If component plans disagree about the same identity, planning fails instead of silently choosing one.
- Consumer edges remain distinct per component/requirement, including when multiple components reuse or propose the same shared provider.
- The aggregate plan carries per-component resolutions, warnings, confirmations, blockers, the input snapshot digest, and its own canonical plan digest. It is read-only and performs no filesystem, network, journal, or manager-state operations.
- Exported the aggregate builder through `vramd.plugins`.
- Added tests for shared installed-provider reuse, one proposed Python provider/resource shared by multiple components, a blocked component, invalid component inventories, deterministic ordering, and input snapshot immutability.

**Validation accepted (2026-12-19):** `.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_plans.py` → **28 passed in 0.25s** for the initial aggregate planner, followed by **31 passed in 0.28s** after adding the exact package source pin and `operation_id_for_plan()`. The operation ID is derived from the verified canonical plan digest. These are pure planning/identity increments; no package/provider side effects or journal execution are performed yet.


**Checkpoint B transaction ordering contract (design decision, 2026-12-19):**

1. Build the immutable package plan from one manager graph snapshot. The plan includes the exact package source pin, all component requirements/resolutions, proposed provider/resource records, consumer edges, and deterministic digest/operation ID.
2. Persist the complete plan snapshot as a `planned` journal operation before side effects. An identical active operation ID is a duplicate/recovery case, not permission to start a second execution.
3. Before applying, revalidate the package source against its pin, confirm the package target is still available, and compare the current manager graph snapshot with the plan's captured graph digest. A changed snapshot invalidates the plan; rebuild it rather than merging against newer state.
4. Persist the transition to `applying` before the first side effect. Stage package content through the existing archive inspection/materialization path and stage all required provider resources through their existing strategy-specific managers. Staging is private and not yet committed.
5. Publish operation-owned provider environments to their stable provider locations, but leave them unreferenced in the manager graph. Publish the package directory to its canonical location, but do not register it yet. Persist each intent and result in the journal so recovery can identify exactly which operation-owned paths exist.
6. **Logical commit point:** atomically publish provider/resource/consumer graph records and set the journal commit marker in one InstallationManager state-store replacement. The commit must compare the expected manager graph digest again while holding the state-store lock. A mismatch aborts before commit and triggers compensation; it must never overwrite concurrent graph changes.
7. After graph commit, publish the PluginRegistry entry, then perform component activation and any deferred cleanup. Registry publication is post-commit follow-up because it is a separate atomic store: if it fails or the process stops after graph commit, keep the committed graph and package/provider resources, mark `activation_pending`, and let recovery complete the registry/activation work. Never compensate committed graph state.
8. Pre-commit failure transitions to compensation. Remove only provider/package resources whose exact operation-owned identity was durably journaled, and undo any pre-commit registry mutation if the implementation later introduces one. Preserve all prior package/provider graph state. If compensation cannot finish, retain a recoverable `compensating`/terminal failure record with the outstanding work.
9. Post-commit registry, activation, or cleanup failures become `activation_pending` or `cleanup_pending`; successful follow-up transitions to `complete`. A failed post-commit step is never a reason to roll back the committed graph.

The manager graph digest is a digest of the canonical graph projection (`providers`, `consumers`, `resources`, and `user_intents`), not the full journal-bearing state file. It must be stored separately from the broader plan-input digest. The final compare belongs inside `commit_operation()` under the store lock, closing the preview/apply race at the graph commit boundary. The coordinator must also serialize operations targeting the same package ID and recheck the package target immediately before publication. This design does not introduce a cross-file atomicity claim: the manager graph commit is authoritative, and the registry is recoverable post-commit work.

### Checkpoint B.1 — Manager graph snapshot compare/commit seam

**Implementation status:** implemented and user-validated (64 passed, 2026-12-19).

- Added one canonical `manager_graph_snapshot_digest()` helper over the four graph collections: providers, consumers, resources, and user intents. Records are sorted by their stable collection identity before hashing. Journal operations are deliberately excluded, so writing intent/step progress does not invalidate a graph snapshot.
- Package install plans now carry `manager_graph_snapshot_digest` separately from the broader `input_snapshot_digest`.
- `InstallationManagerStateStore.commit_operation()` now requires the expected graph digest and compares it against the current graph while holding the store lock, before applying graph upserts or writing the commit marker.
- A mismatch raises `stale_graph_snapshot`; no graph or journal state is written. This prevents a stale preview from overwriting newer graph state.
- Updated direct commit tests to supply the expected digest. Added coverage for package-plan digest exposure, journal-only changes remaining valid, and stale graph rejection preserving newer state.

**Focused validation result (user-run):** 64 passed in 0.46s.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py
```

### Checkpoint C — Safe package staging seam

**Implementation status:** complete and user-validated (17 passed, 2026-12-19).

- Added `prepare_package_install()`, which retains the existing source-file checks, package inspection, archive inventory/integrity materialization, and legacy runtime-wheel materialization, but stops before canonical publication. It accepts the plan's optional `expected_sha256` pin and hashes the open source before and after staging, rejecting a mismatch or source mutation.
- It returns a `StagedPackageInstallation` handle with explicit `publish()`, `rollback()`, and `close()` operations. The existing per-managed-root install lock remains held for the handle lifetime, including after publication, so a coordinator can perform its graph/registry work before releasing the package transaction lock.
- Rollback is constrained by the exact directory identity captured for the staged directory. It removes only that staging directory or the exact directory published by this handle. If the canonical target changes, rollback refuses to remove it.
- Existing `install_package()` now composes prepare + publish + close, preserving its result and cleanup behavior. The new API is exported; existing callers do not need to change.
- Added tests for unpublished staging, publish followed by rollback, close-before-publish cleanup, a publication collision that preserves the pre-existing target, and exact source SHA-256 pin enforcement.
- Crash/restart cleanup is deliberately assigned to Checkpoint D, not implemented as an independent stale-directory sweeper. A crash can leave both a `.bvrplugin-staging-*` directory and the exclusive `.bvrplugin-install.lock`; filename/age-based deletion cannot prove that a directory belongs to a recoverable operation or that no live operation owns it. Journaled execution must persist the operation's staging intent and exact resource identity, and recovery may compensate only that operation-owned resource.

**Focused validation (user-run, passed 2026-12-19):** `.venv/bin/python -m pytest -q tests/test_plugin_installation.py tests/test_plugin_transaction.py` → **17 passed in 0.74s**.

The existing install/transaction regression suite remains green with the new staging handle. Checkpoint C's staging/publication API is accepted; restart cleanup is a Checkpoint D recovery responsibility.

### Checkpoint D — Journaled install execution

**Checkpoint D.1 implementation status:** immutable plan-to-journal creation seam implemented and user-validated (67 passed, 2026-12-19).

- Added `InstallationManagerStateStore.create_operation_from_plan(plan)`. It verifies the plan's canonical SHA-256 digest and size, requires supported operation type/version and an executable plan, derives the same deterministic `op_` identity from operation type plus plan digest, and persists the exact plan body as a `planned` operation through the existing atomic `create_operation()` path.
- The journal snapshot deliberately excludes only the outer `plan_digest` field; the digest is stored separately and revalidated by the journal schema. No package/provider staging, filesystem publication, registry mutation, or graph mutation occurs in this increment.
- Repeating the same plan is rejected by the existing duplicate-operation rule, making it a recovery/duplicate case rather than a second execution.
- Added tests for exact plan persistence, deterministic operation identity, blocked/modified plan rejection, and duplicate-plan rejection.
- Corrected the package-level public import for `build_package_install_preview_plan`; it was listed in `__all__` but absent from the import block.

**Focused validation result (user-run):** 67 passed in 0.52s.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py
```

- [x] Persist the exact immutable plan and operation intent before side effects.
- [ ] Stage package payload and all required provider resources; use the existing provider environment manager/cache for Python providers.
- [ ] Publish operation-owned provider environments and package payload only at the documented stage in the transaction.
- [ ] Atomically commit manager provider/resource/consumer graph records with the operation commit marker.
- [x] Implement separate, journaled, idempotent PluginRegistry publication after the manager graph commit. (D.2j)
- [ ] Implement restart recovery for every registry-publication ordering window.
- [ ] On pre-commit failure, compensate only resources proven to be created by this operation; preserve prior installed package/provider state.
- [ ] After graph commit, record activation/cleanup as pending rather than undoing committed graph state.
- [ ] Add failure-injection tests at every persisted step boundary.

**Checkpoint D.2a implementation status:** journal step intent/result primitives implemented and user-validated (70 passed, 2026-12-19).

- Added `record_operation_step_intent()`, which atomically appends a validated `intent` step only while its operation is applying and uncommitted. The intent records the action, resource identities, and compensation description before the caller performs the side effect.
- Added `record_operation_step_result()`, which atomically resolves an existing intent to `completed` or `failed` and stores its JSON result. It rejects missing intents, duplicate resolution, and writes outside the applying phase.
- Each method uses the existing state-store lock, validation, and atomic replacement path. No new journal schema fields or parallel persistence mechanism were introduced.
- Added focused tests for ordered persistence/reopen, failed and completed outcomes, duplicate/missing result rejection, and phase enforcement.
- This is the journal primitive only. The next D.2 increment will connect it to the existing package staging handle, persisting the exact operation-owned staging identity before/after materialization. No package staging or publication is invoked by these new state-store methods.

**Focused validation result (user-run):** 70 passed in 0.46s.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py
```

### Checkpoint E — Recovery and shared-aware removal/update decision

- [ ] Implement operation recovery from journal snapshots and step results, including safe pre-commit compensation and post-commit follow-up.
- [ ] Make recovery idempotent across repeated application starts and interrupted recovery.
- [ ] Connect package uninstall to the shared-aware preview: release only target consumer edges; retain providers/resources with other consumers; defer active-use cleanup; apply retention/user intent; require proven ownership before deletion.
- [ ] Determine whether update orchestration belongs in this slice or a separate follow-up. An update must preserve the previous package and its committed graph until the replacement transaction commits, and must not remove provider installations still consumed by other packages.
- [ ] Preserve the existing package-level update/uninstall behavior for manifest-v1/legacy packages that have no Installation Manager graph.

### Checkpoint F — Focused regression and user acceptance

- [ ] Cover new package install with no providers, reused provider, one new Python provider, multiple component requirements sharing a provider, and multiple distinct providers.
- [ ] Cover provider artifact/environment failure, package staging failure, registry failure, graph commit failure, rollback failure, process interruption, and restart recovery.
- [ ] Cover package/component uninstall with shared provider, supplier package removal, active references, retained data/config, and cleanup-pending outcomes.
- [ ] Preserve existing package install/update/uninstall and legacy runtime materialization tests unchanged.
- [ ] User runs the focused suite and confirms the results before this slice is accepted.


**Checkpoint B focused validation command (passed):**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_plans.py
```

## 4. Explicit exclusions

- Online package catalogue/download distribution, publisher signing/provenance, and third-party publisher identity.
- Web Search/SearXNG package migration; preserve its authored Tool/Integration/Service code and current runtime until a dedicated migration slice.
- Integration connection/MCP lifecycle or changes to Slice 02 subprocess work.
- UI redesign, new Manage/Settings screens, or CLI interaction.
- Provider cache eviction/reference counting and garbage collection.
- Windows provider environment/sandbox support.
- Changes to model inference, Worker/Scheduler, or Tool execution.


### Checkpoint D.2b implementation status

The existing package staging API now accepts an operation-derived staging directory
name and an `on_staging_created` callback. For operation-owned staging, the callback
is mandatory and runs immediately after exclusive directory creation and directory
identity capture, before package members or runtime wheels are materialized. The
callback is the point where the coordinator must durably record the exact relative
location and identity using the D.2a journal result primitive.

The operation staging name is constrained to
`.bvrplugin-staging-op_[20 lowercase hex characters]`, matching the stable manager
operation ID suffix. Existing callers retain random staging names and unchanged
behavior. A collision is rejected without touching the pre-existing directory.

This increment establishes the package-installer hook and its focused tests; it does
not yet wire the Installation Manager coordinator or recovery path. That integration
is the next D.2 increment.

**Focused validation result (user-run):** 86 passed in 0.50s.

### Checkpoint D.2c implementation status

The first Installation Manager execution seam now connects the persisted immutable
install plan to the existing package staging handle.

- The executor requires the exact plan to have already been persisted with
  `create_operation_from_plan()`. It verifies the journal snapshot/digest and
  deterministic operation identity rather than creating a second operation.
- Before entering `applying`, it compares the current manager graph digest with
  the plan's captured graph digest, verifies the package source against its
  SHA-256 pin, and checks that the canonical package target is absent.
- It persists separate intents for creation of the package staging directory
  and materialization of the package payload.
- It calls the existing `prepare_package_install()` API with the deterministic
  operation-owned staging name. The D.2b callback persists the relative staging
  location and exact directory identity before package members/runtime wheels
  are materialized.
- After materialization, the executor records the package identity and confirms
  the returned handle remains unpublished. The caller retains responsibility
  for the handle and package transaction lock.
- If materialization fails, unresolved step intents are resolved as failed. A
  successful cleanup marks the pre-commit operation failed; if rollback of a
  returned staging handle fails, the operation moves to compensating. If journal
  persistence itself fails, the applying record is left for recovery rather than
  guessed complete.
- The executor does not provision providers, publish the package directory,
  mutate PluginRegistry, commit manager graph records, or implement restart
  recovery. Those remain later Checkpoint D/E work.

**Focused validation result (user-run):** 89 passed in 0.57s. D.2c is validated.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py
```

### Checkpoint D.2d implementation status

This increment adds the two narrow access hooks needed to stage package-declared
Python providers through the existing managers:

- `StagedPackageInstallation.staging_dir` exposes the private package payload
  directory only while the handle is open and its original directory identity
  still matches. This lets the transaction read package-carried provider lockfiles
  without reaching into the handle's private attributes.
- `PythonProviderEnvironmentManager.stage()` accepts an optional
  `on_staging_created` callback. It runs immediately after the deterministic
  operation-owned environment directory is exclusively created and its filesystem
  identity is captured, before CPython environment creation begins.
- If the callback fails, the existing stage cleanup path removes only the newly
  created staging directory. Existing provider manager callers remain compatible.

This is staging groundwork only. It does not yet read provider lockfiles, acquire
wheels, provision Python environments through the journal, publish environments,
or commit provider graph records. Those actions belong to the next provider
orchestration increment.

**Focused validation result (user-run):** 35 passed in 0.95s. D.2d is validated.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_python_provider_environment.py tests/test_plugin_python_provider_wheel_installation.py tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation.py
```

### Checkpoint D.2e implementation status

Added a narrow package-relative Python provider lockfile reader on top of the
existing staged package handle.

- The reader accepts only the safe relative JSON path contract already enforced
  by manifest validation. Absolute paths, traversal, backslashes, and non-JSON
  references are rejected.
- It inspects each directory component and requires the final lockfile to be a
  regular non-symlink file. The file is opened with no-follow semantics and
  checked again through the opened descriptor.
- It enforces the existing Python lockfile byte limit and delegates content
  validation/normalization to `validate_python_lockfile()`. It does not duplicate
  the lockfile schema or perform network/cache/provider side effects.
- The API accepts the open `StagedPackageInstallation` handle, so callers cannot
  accidentally resolve package-relative lockfile references against an unrelated
  path without first obtaining the verified staging directory.

This increment only resolves and validates package-carried provider lockfiles.
The next increment will connect validated lockfiles to the existing artifact
cache, provider environment manager, and exact wheel-set installer, with journaled
provider staging identity. Provider publication and graph commit remain later
steps.

**Focused validation result (user-run, passed 2026-12-19):** 114 passed in 0.90s. D.2e is validated.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_python_provider_environment.py tests/test_plugin_python_provider_wheel_installation.py tests/test_plugin_installation.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py
```


### Checkpoint D.2f implementation status

Added `stage_python_provider_installation_operation()` to connect one planned
`python-runtime` / `python-wheel-set` provider to the existing package lockfile
reader, provider environment manager, artifact cache, and exact wheel-set installer.

- The executor verifies the exact journaled install plan is still applying and
  that the staged package identity matches the plan before provisioning.
- It resolves the lockfile from the provider's declared provisioning reference,
  falling back to the already-normalized provider source lock reference, then
  reads it only through the open staged package handle.
- It persists separate intents for provider staging-directory creation,
  environment creation, and wheel installation. The environment manager's
  staging callback records the relative path and exact directory identity before
  CPython environment creation begins.
- The existing `install_provider_wheel_set()` performs verified cache acquisition,
  wheel validation, destination preflight, and installation. Its result is
  persisted in the operation journal.
- On wheel-install failure, the executor verifies the current staging directory
  still has the exact identity captured in the journal before asking the existing
  environment manager to remove it. Rollback intent/result is journaled.
- The returned provider environment remains staged and unpublished. This step
  does not publish provider environments, publish the package, update PluginRegistry,
  or commit manager graph records.
- Non-Python strategies are explicitly rejected by this Python-specific executor
  before any provider staging side effect. They remain for their own strategy
  executors and are not silently treated as completed.

The executor stages one provider per call so the later package transaction
coordinator can control ordering and compensation across multiple providers.
A provider staging error leaves the package staging handle with its caller; the
caller remains responsible for package rollback and final operation disposition.
Restart recovery and cross-resource orchestration remain later Checkpoint D/E work.

**Focused validation result (user-run, passed 2026-12-19):** 117 passed in 2.66s. D.2f is validated.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_python_provider_environment.py tests/test_plugin_python_provider_wheel_installation.py tests/test_plugin_installation.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py
```


### Checkpoint D.2g implementation status

Added `publish_python_provider_installation_operation()` to publish one
previously staged Python provider environment through the existing atomic
provider-environment manager.

- The executor verifies the exact immutable install plan is still applying and
  that the staged provider proposal matches its planned provider identity,
  version, kind, strategy, and location.
- Before publication, it checks the staged directory against the exact
  filesystem identity persisted by D.2f. It also confirms the canonical provider
  target is absent.
- It journals a provider-publication intent before calling the existing
  `PythonProviderEnvironmentManager.publish()`. That manager retains its
  ownership-marker creation and atomic no-replace rename behavior.
- After publication, the executor verifies that the published directory retains
  the exact staged filesystem identity, then records its manager-relative
  location, identity, and lock digest in the journal.
- The result is an unreferenced published provider resource. This increment does
  not publish the package directory, update PluginRegistry, commit provider or
  consumer graph records, or activate the provider.
- If publication fails while the exact staging directory remains in place and
  the target is confirmed absent, the publication intent is marked failed. If
  the rename may have happened or the target cannot be inspected, the intent is
  deliberately left unresolved for later recovery. The executor does not guess
  ownership or delete either path.
- Shared provider environments are never replaced: an existing target blocks
  publication before the manager is called.

The new API is exported through `vramd.plugins`. Focused tests cover successful
publication and journal identity, the absence of a graph commit, refusal to
replace an existing shared environment, and a pre-rename failure that leaves
the staged environment intact. Validation: **120 passed in 1.17s** (user-run focused pytest group listed above).

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_python_provider_environment.py tests/test_plugin_python_provider_wheel_installation.py tests/test_plugin_installation.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py
```


### Checkpoint D.2h implementation status

Added `publish_package_install_operation()` to publish the already-staged package
directory through the existing `StagedPackageInstallation.publish()` contract.

- The executor verifies the exact immutable install operation is still applying,
  the staged package identity matches the plan, and both package staging and
  payload-materialization journal steps completed.
- It compares the live staging directory identity and relative location with
  both durable journal results before publication.
- It refuses an existing canonical package target before writing a publication
  intent. The existing package handle retains its install lock throughout the
  publication and follow-up transaction steps.
- It journals the publication intent before the atomic rename, then verifies the
  canonical directory retains the exact staged filesystem identity and records
  the package ID, version, canonical relative location, and identity.
- The returned `PublishedPackageInstallation` retains the published package
  handle. The caller can continue the transaction while holding the package
  lock, or compensate this exact publication with the handle's identity-aware
  rollback.
- A failure is marked failed only when the exact original staging directory
  remains and the canonical target is definitely absent. If the rename may have
  happened, the intent remains unresolved for recovery rather than guessing or
  deleting either path.
- This increment does not update PluginRegistry, commit provider/consumer graph
  records, activate components, or release the package lock.

The API is exported through `vramd.plugins`. Focused tests cover successful
journaled publication without registry/graph mutation, preservation of an
existing target, a pre-rename failure, and an ambiguous failure after rename.
The first user-run validation exposed that plugin IDs (which may contain dots)
are not valid operation-journal `resource_id` values. Package publication does
not need a resource ID because its package identity and canonical location are
already recorded in the step result and compensation metadata. The invalid
`resource_ids` argument was removed; rerun the focused group to validate this
correction.

Validation: **124 passed in 1.04s** (user-run focused pytest group after the journal resource-ID correction).

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_python_provider_environment.py tests/test_plugin_python_provider_wheel_installation.py tests/test_plugin_installation.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py
```


### Checkpoint D.2i implementation status

Added `commit_package_install_graph_operation()` as the package install's logical graph commit boundary.

- It requires the exact immutable install plan and an applying, uncommitted journal operation.
- It verifies the package publication handle, live directory identity, and completed package-publication journal result.
- It verifies every proposed Python wheel-set provider has exactly one published handle, and checks its live directory identity and completed publication journal result.
- It builds installed provider records, managed Python-environment resource records, and committed consumer edges. Reused providers must already exist in the current graph and match the edge's provider identity.
- It rejects unsupported provider strategies, missing resources, duplicate graph identities, and stale graph snapshots before attempting the commit.
- The state store's `commit_operation()` now accepts an optional completed commit-step record. The graph records, completed `manager_graph_commit` journal step, operation phase, and durable commit marker are written in one atomic state replacement.
- PluginRegistry publication and component activation remain separate post-commit work. This increment does not close the published package handle.

Focused tests cover a package install with no providers, stale graph rejection without a commit marker, and a package plus newly published Python provider/resource/consumer graph.

**Initial focused validation (user-run):** 126 passed, 1 failed. The failing provider-graph test exposed an incomplete fake environment fixture: it created the staging root but omitted the `bin` and `lib/python3.14/site-packages` directories that the real provider publisher requires. The fixture now creates that minimal expected layout; production environment-manager behavior is unchanged. The next rerun exposed a second missing part of the fake: the real staging method also creates the validated provider target-parent tree before publication. The fixture now mirrors that setup by creating `environment_path_for(location_id).parent`. Production environment-manager behavior remains unchanged. Rerun the focused group to validate the complete fixture correction.

**Focused validation result (user-run, passed):** 127 passed in 1.23s. D.2i is validated.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py tests/test_plugin_python_provider_environment.py tests/test_plugin_python_provider_wheel_installation.py tests/test_plugin_installation.py
```



### Checkpoint D.2j implementation status

Added `publish_package_install_registry_operation()` as the first post-commit
follow-up step.

- It requires the exact immutable install plan, the durable manager graph commit
  marker, the completed package-publication journal step, and the live package
  directory identity to agree before touching PluginRegistry.
- It records a post-commit journal intent before registering the package. The
  state store now permits journal step intent/results while an operation is in
  a committed follow-up phase, without weakening the pre-commit phase checks.
- It treats an already-present matching registry entry as the idempotent
  completion case. A conflicting version is rejected rather than overwritten.
- If registry publication fails, the operation transitions to
  `activation_pending` with a durable pending-work reference. The committed
  graph and published package/provider resources are retained; this step never
  compensates or rolls back the graph.
- If the registry write succeeds but recording its journal result is interrupted,
  a retry inspects the registry and completes the existing journal intent instead
  of registering a second entry.
- Component activation and restart recovery remain later work. A successful
  registry publication does not mark the overall operation complete.

Focused tests cover publication after commit, retry after the registry write but
before the journal result, failure preserving the committed graph and recording
pending work, and rejection before graph commit.

**Focused validation result (user-run, passed):** 131 passed in 2.93s. D.2j is validated.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py tests/test_plugin_python_provider_environment.py tests/test_plugin_python_provider_wheel_installation.py tests/test_plugin_installation.py
```

D.2j is complete. D.2k is the next planned increment.


### Checkpoint D.2k implementation status

Added `recover_package_install_registry_operation()` to resume registry
publication after a process restart without requiring the in-memory
`PublishedPackageInstallation` handle.

- The package publication journal now records the managed package root for new
  operations. Recovery also supports earlier journal entries by accepting an
  explicit managed root or falling back to the configured default plugin root.
- Recovery loads the committed operation by ID, verifies its immutable plan
  digest, commit marker, package publication step, graph commit step, and exact
  package directory identity before touching PluginRegistry.
- It reconstructs only the durable package facts needed by the existing
  idempotent registry publisher. It does not reconstruct or fabricate a package
  lock/rollback handle.
- A replaced, linked, missing, or otherwise identity-mismatched package
  directory is rejected. The committed graph is retained.
- Tests cover recovery using a reopened state store with no package handle and
  rejection of a replaced package directory before registry mutation.

**Focused validation result (user-run, passed):** 133 passed in 1.78s. D.2k is validated.

**Focused validation command:**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py tests/test_plugin_python_provider_environment.py tests/test_plugin_python_provider_wheel_installation.py tests/test_plugin_installation.py
```

D.2k is complete. Before D.2l, reconcile the next increment against the remaining
slice scope and current execution/recovery APIs.


### Checkpoint D.2l implementation status

Added `recover_pending_package_install_registry_operations()` as the journal-driven
recovery pass for the registry-publication follow-up.

- It reads the existing Installation Manager journal and selects only committed
  install operations whose registry-publication step is not already completed.
- It excludes planned, applying, compensating, terminal, non-install, and
  already-published operations. Candidate operation IDs are processed in stable
  sorted order.
- Each candidate is delegated to the existing
  `recover_package_install_registry_operation()` path. The pass does not
  duplicate plan, package-path, or directory-identity validation.
- Completed registry publication is skipped on subsequent startup passes.
  Component activation, pre-commit compensation, and shared-aware update or
  uninstall remain separate work.

A focused test verifies journal selection, registry publication, and that a
second pass does not repeat completed work.

**Focused validation:** 134 passed in 2.06s (user-run).

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_plans.py tests/test_plugin_python_provider_environment.py tests/test_plugin_python_provider_wheel_installation.py tests/test_plugin_installation.py
```

D.2l implementation is validated (134 passed in 2.06s, user-run).


### Checkpoint D.2m implementation status

Extended the existing operation journal so compensation itself can be durably
recorded after an operation enters the `compensating` phase.

- `record_operation_step_intent()` now accepts new compensation-step intents
  while the operation is pre-commit and in `compensating`.
- `record_operation_step_result()` now persists the outcome of those
  compensation steps in the same phase.
- The commit-marker guard remains strict: compensation-phase journal writes are
  allowed only while `commit_marker` is false. Committed follow-up phases retain
  their existing behavior.
- Added a reopened-store regression test that records a completed forward step,
  transitions to `compensating`, records a compensation intent and result, and
  verifies both survive reopening the state store.
- This is the journal seam only. It does not yet execute filesystem/provider
  compensation or claim restart recovery is complete.

**Focused validation result (user-run, passed):** 71 passed in 1.10s. D.2m is validated.

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_execution.py
```


### Checkpoint D.2n implementation status

Added `compensate_package_install_publication_operation()` to resume the
pre-commit compensation of an operation-owned published package directory from
the durable journal.

- Compensation accepts only an uncommitted install operation in
  `applying` or `compensating`; the commit-marker guard is strict.
- The package staging identity now also records its absolute managed root, so
  recovery can locate the canonical target even when publication was renamed
  successfully but its publication result was not yet journaled.
- Recovery verifies the managed root is a real directory and the package target
  has the exact journaled directory identity before removing it. A replaced,
  linked, or mismatched target is preserved and rejected.
- A missing target is an idempotent compensation success, covering interruption
  after deletion but before the compensation result was persisted.
- Compensation intent and its `compensated` result are journaled in the
  `compensating` phase. The state store now accepts that terminal step result.
- Tests cover reopened-store compensation, an ambiguous rename with only the
  staging identity available, idempotent retry, and refusal to remove a replaced
  directory.
- This increment compensates package publication only. It does not yet remove
  package staging directories or recover stale package-install locks, compensate
  provider environments, or complete whole-operation recovery.

**Focused validation result (user-run, passed):** 74 passed in 1.48s. D.2n is validated.

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py
```


### Checkpoint D.2o implementation status

Added `compensate_package_install_staging_operation()` to remove a package
staging directory after restart using only its durable journal identity.

- The operation must remain an uncommitted install in `applying` or
  `compensating`; committed operations are rejected.
- The staging step must have a completed identity result and journaled managed
  root. An unresolved staging intent is deliberately not treated as proof of
  directory ownership.
- The journaled staging location must be one relative path component. Recovery
  verifies the managed root and exact directory identity before deletion.
- A missing staging directory is an idempotent success, including when the
  package publication rename already moved that directory to its canonical
  target. This function never removes the canonical package target.
- Compensation intent and result are persisted in the existing
  `compensating` phase. Tests cover reopened-store cleanup, the post-rename
  no-op, replacement refusal, and unresolved-identity refusal.
- Stale package-install lock recovery remains explicitly out of scope. A lock
  left by process death has no persisted ownership proof yet and must not be
  unlinked based on its filename alone.

The initial D.2o test run exposed two fixture errors: those tests called
`StagedPackageInstallation.close()`, which correctly performs graceful cleanup
of unpublished staging. The tests now simulate abrupt process exit by
abandoning the handle without invoking its cleanup path, while closing the
process-local descriptor and leaving the lock file as a crash would. This
changes the test setup only; the compensation implementation is unchanged.

**Focused validation result (user-run, passed):** 78 passed in 2.48s. D.2o is validated.

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py
```

### Checkpoint D.2p implementation status

Added `compensate_python_provider_staging_operation()` for restart-safe
cleanup of one uncommitted Python provider staging environment.

- The provider staging journal result now records the absolute environment
  manager root alongside the relative staging location and directory identity.
- Recovery requires an uncommitted install operation in `applying` or
  `compensating`, and verifies that the provider installation is uniquely
  present in the immutable operation plan.
- The journaled path must be exactly
  `.staging/{operation_id}--{provider_installation_id}`. The manager root and
  staging root must be real directories, and the staging target must retain
  its exact journaled directory identity before deletion.
- Missing staging directories are treated as idempotent compensation success.
  Replaced, linked, or mismatched directories are preserved and rejected.
- Compensation intent and result are persisted in the existing journal.
  Published provider environments are deliberately not handled by this step.
- Tests cover recovery from a reopened state store, retry after the directory
  has already disappeared, and refusal to delete a replacement directory.

**Focused validation result (user-run, passed):** 81 passed in 2.83s. D.2p is validated.

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py
```

### Checkpoint D.2q implementation status

Added `compensate_python_provider_publication_operation()` for restart-safe
removal of one published but uncommitted Python provider environment.

- Recovery requires the exact uncommitted install operation and a uniquely
  planned Python runtime provider.
- It requires completed staging and publication journal results, including the
  manager root, published relative location, directory identity, and lock
  digest. An ambiguous publication intent without a completed result is
  deliberately preserved for a later recovery step.
- The manager root and provider root are checked as real directories. The
  published target must retain the exact journaled directory identity.
- Removal delegates to the existing `rollback_published()` path, which checks
  the environment ownership marker against the reconstructed operation,
  provider, version, location, and lock digest before deletion.
- Missing targets are idempotent success. Replaced or linked targets are
  rejected. Committed operations cannot be compensated.
- Tests cover reopened-journal removal, retry after prior removal, replacement
  refusal, and the commit-marker guard.

**Focused validation result (user-run, passed):** 85 passed in 1.80s. D.2q is validated.

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py
```

### Checkpoint D.2r implementation status

Added `recover_precommit_package_install_operation()` to coordinate the
existing journal-backed compensation primitives for one interrupted,
uncommitted package install.

- Recovery accepts only an applying or compensating install with a false commit
  marker. It transitions an applying operation to `compensating` before
  performing cleanup.
- It preflights provider staging/publication intents before deleting anything.
  An unresolved provider publication intent is treated as ambiguous because a
  rename may have completed without its result being persisted. Recovery stops
  without removing any operation resources in that case.
- For resources with durable identities, recovery compensates the published
  package, then completed provider publications in reverse plan order, then
  provider staging directories and package staging.
- Each resource cleanup delegates to its existing identity-checked,
  journaled, idempotent compensation function. No duplicate deletion logic is
  introduced.
- Only after all step intents are resolved does recovery mark the operation
  failed. It never runs for a committed operation.
- Tests cover restart recovery of a published package, final journal state,
  and refusal to begin cleanup when provider publication is ambiguous.

**Focused validation result (user-run, passed):** 87 passed in 2.42s. D.2r is validated.

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py
```

### Checkpoint D.2s implementation status

Added `recover_installation_manager_operations()` as the single dispatcher for
the currently implemented install-recovery paths.

- It reads the journal once to select uncommitted `applying` and
  `compensating` installs, processes operation IDs in stable sorted order,
  and delegates each to `recover_precommit_package_install_operation()`.
- It then delegates committed registry follow-up to
  `recover_pending_package_install_registry_operations()`. A committed graph
  is never sent through pre-commit compensation.
- Planned operations remain untouched because no side effects have started.
  Terminal operations are also left untouched.
- The result reports compensated operation IDs and recovered registry entries.
- This is not yet a claim that the full post-commit lifecycle is complete:
  component activation and deferred cleanup still need explicit journaled
  follow-up handlers and recovery.

Tests cover pre-commit compensation and repeated dispatcher invocation, plus
committed registry publication without compensation.

**Focused validation result (user-run, passed):** 89 passed in 1.44s. D.2s is validated.

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py
```

### Checkpoint D.2t implementation status

Added `execute_package_install_operation()` as the first end-to-end coordinator
over the journaled package install primitives.

- Supports plans with no new provider installations, including consumer edges
  that reuse providers already present in the committed manager graph.
- Rejects plans proposing new providers with
  `provider_orchestration_required`; it does not silently omit provider work.
- Runs package staging, package publication, atomic manager graph commit, then
  PluginRegistry publication in that order.
- Before the graph commit, failures invoke the existing identity-checked
  pre-commit recovery path. After the commit marker, failures never trigger
  compensation; registry publication remains recoverable follow-up.
- Always closes the package staging handle to release its install lock. A
  published package is left intact by normal close; pre-commit recovery owns
  removal when compensation is required.
- The API `/v1/plugins/install` route is intentionally unchanged and still
  uses the legacy installer. This coordinator is not wired into the live route
  until provider-aware execution is complete.

The activation audit found no generic component activator to call here.
Tool availability is persisted separately from plugin process lifecycle;
Tool process startup is owned by `PluginRuntimeService` and the existing
Auto-start preference path. Integration and Service lifecycle are separate
application-owned paths. Do not treat registry publication as component
activation or start newly installed plugin code by default.

Tests cover successful package-only transaction completion and pre-commit
graph-commit failure compensation.

**Focused validation pending (user-run).**

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py
```

### Checkpoint D.2u implementation status

Extended `execute_package_install_operation()` to coordinate newly proposed
Python runtime providers as part of the same journaled package transaction.

Execution order is now:

1. Stage and verify the package payload.
2. Stage each planned Python `python-wheel-set` provider from its package-relative
   lockfile, recording staging identity and wheel-installation result.
3. Publish the package directory.
4. Publish each provider environment.
5. Atomically commit provider, resource, and consumer graph records with the
   operation commit marker.
6. Publish the PluginRegistry entry as post-commit work.

The coordinator accepts an optional artifact cache and passes it to the existing
verified wheel-set installer. Unsupported provider kinds or provisioning
strategies are rejected before package staging begins.

Any failure before the graph commit invokes the existing identity-checked
recovery dispatcher, which compensates published and staged providers before
the package payload. Once the graph commit marker exists, no compensation is
attempted; registry publication remains recoverable follow-up. The API install
route remains on the legacy path pending the coordinator's validation and
subsequent integration work.

Added a focused end-to-end regression test for a package that provisions a new
Python runtime provider.

**Focused validation result (user-run, passed):** 92 passed in 1.75s. D.2u is validated.


```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py
```

### Checkpoint D.2v — live install-route integration audit

The D.2u coordinator is now user-validated. The existing HTTP route still
calls `install_and_register()`, while the coordinator requires a deterministic
preview plan and a durable manager-state snapshot.

The route currently supplies only the uploaded archive, plugin root, and
PluginRegistry. A safe route adapter must therefore establish, before replacing
the legacy call:

- how the validated package manifest becomes the aggregate component/provider
  plan, including all package components and their requirements;
- how installed provider definitions are discovered from registered packages;
- how the Installation Manager graph is initialized or reconciled with
  pre-existing installed packages/providers, rather than treating an empty
  journal as the complete installed state;
- how the Python provider environment root and artifact cache are configured
  consistently with the existing application data directories;
- how API errors from planning, staging, recovery, and post-commit registry
  publication map to existing HTTP responses.

The package inspector and pure resolver already provide the underlying
contracts. The remaining work is to connect them without changing Tool,
Integration, or Service activation behavior. The legacy endpoint remains
unchanged during this audit.

**Next implementation increment:** add a focused API-side planning adapter
with tests for manifest aggregation and installed-provider snapshot assembly.
Do not switch the HTTP route until this adapter and recovery startup behavior
are validated.

### Checkpoint D.2v implementation status

Added `build_inspected_package_install_plan()` in
`vramd/plugins/installation_manager_api.py` as a narrow adapter between
validated package manifests and the existing pure aggregate planner.

- Converts every candidate package component into an aggregate plan entry,
  preserving each component's requirements.
- Collects provider declarations from already-installed manifests and marks
  candidate-package declarations as proposed.
- Excludes discovered installations whose status is not `installed`.
- Pins the candidate package payload by filename and SHA-256 digest.
- Requires the caller to supply the authoritative manager-state snapshot.
  It does not infer, synthesize, or migrate provider graph records.
- Does not inspect archives itself, write state, install packages, or activate
  components.

Regression coverage checks multi-component aggregation, reuse of an installed
provider, exclusion of a broken discovered package, and candidate provider
provisioning.

The live route remains unchanged. The next required piece is an explicit
reconciliation/bootstrap policy for pre-existing registry installations and
their provider graph, followed by API wiring and startup recovery.

**Focused validation result (user-run, passed):** 126 passed in 3.07s. D.2v is validated.


```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_plans.py tests/test_plugin_installation_manager_execution.py tests/test_plugin_installation_manager_state.py
```

### Checkpoint D.2w — legacy provider-graph bootstrap audit

Added `audit_registered_provider_graph()` to the API planning adapters.

This is a read-only readiness audit, not an automatic migration:

- Inspects only registered manifests already classified as `installed`.
- Compares each declared provider with manager records by provider identity,
  version, kind, scope, installed lifecycle state, and eligible verification
  status.
- Checks each non-application-capability requirement for exactly one matching
  committed consumer edge.
- Reports missing or ambiguous provider records and consumer bindings.
- Ignores broken installations and application capabilities, because the
  latter do not have a persisted consumer-edge representation in this slice.
- Returns `ready` only when all represented declarations and requirements
  have exactly one corresponding manager record.
- Never writes state or invents installation IDs, ownership, verification,
  resources, or historical dependency bindings.

The audit deliberately does not attempt to adopt legacy packages. Their
manifest metadata cannot establish the durable installation and relationship
facts needed by the manager graph. Those cases are surfaced as
`migration_required` and must be reconciled through a separately designed
migration path before the new install route can safely rely on the graph.

Regression coverage checks an empty legacy graph, an exact verified provider
and committed edge, and exclusion of broken packages and external
application-capability requirements.

**Focused validation result (user-run, passed):** 129 passed in 1.82s. D.2w is validated.


```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_plans.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_execution.py
```

### Checkpoint D.2x — optional dependency handling in legacy graph audit

The graph audit now preserves the manifest's optional-dependency semantics.

- An optional non-application requirement with no committed consumer edge does
  not block readiness. This matches the resolver's `optional_missing` behavior.
- If an optional requirement does have committed bindings, exactly one is
  still required. Multiple bindings remain ambiguous and block readiness.
- Required dependencies continue to require exactly one committed edge.
- Application capabilities remain outside this persisted-edge audit.

Added regressions for an unbound optional requirement and ambiguous multiple
bindings for an optional requirement.

**Focused validation result (user-run, passed):** 131 passed in 3.32s. D.2x is validated.


```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_plans.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_execution.py
```

### Checkpoint D.2y — simplified legacy graph bootstrap

The previous migration policy was too elaborate for the current goal. The
practical path is to adopt what the installed package manifests already tell
us, then let the existing resolver establish dependency bindings.

Added `bootstrap_registered_provider_graph()`:

- Reuses an existing matching installed manager provider when one already
  exists; otherwise adopts the Integration or Service declaration using a
  stable ID derived from package, component, provider, and version.
- Uses the installed package as the provider payload location.
- Skips application-capability requirements and leaves Python runtime
  providers for their existing environment provisioning path.
- Creates committed consumer edges when the existing resolver finds exactly
  one compatible installed provider.
- Leaves optional missing dependencies alone and reports unresolved required
  dependencies.
- Is idempotent and writes the resulting provider and consumer collections in
  one state replacement.
- Does not activate components or change the legacy install route.

The bootstrap deliberately favors getting the common installed-package graph
into the manager over reconstructing every historical detail. Any remaining
unresolved dependency can be handled directly rather than blocking the whole
migration design.

**Focused validation result (user-run, passed):** 134 passed in 3.32s. D.2z is validated.

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_plans.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_execution.py
```

### Checkpoint D.3 — bootstrap registered provider graph at API startup

The API now creates its `InstallationManagerStateStore` alongside the existing
plugin registry. Before opening the HTTP listener or starting queue workers,
API startup discovers registered plugins and passes only successfully
installed manifests to `bootstrap_registered_provider_graph()`.

- Existing package providers and uniquely resolvable consumer bindings are
  adopted into manager state on startup.
- Repeated API starts are safe because the bootstrap is idempotent.
- Unresolved requirements are logged, but do not prevent the API from
  starting; this keeps a legacy package with an unavailable dependency from
  blocking the application.
- Discovery or manager-state errors still fail startup rather than silently
  running with an unusable manager graph.
- The existing `/v1/plugins/install` route is unchanged. This checkpoint only
  makes existing installations visible to the manager.

**Focused validation pending (user-run).**

```bash
.venv/bin/python -m pytest -q tests/test_api_entrypoint.py tests/test_plugin_installation_manager_plans.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_execution.py
```

**Focused validation result (user-run, passed):** 136 passed in 5.59s. D.3 is validated.

### Checkpoint D.4 — route package installation through the transaction coordinator

The existing `POST /v1/plugins/install` request still accepts the same
`package_base64` payload, but installation now uses the Installation Manager:

1. Decode and save the uploaded `.bvrplugin` as before.
2. Inspect its manifest and calculate the package SHA-256.
3. Discover currently installed packages and read the manager graph.
4. Build and persist the aggregate package install plan.
5. Execute the journaled package transaction, including package publication,
   graph commit, and registry publication.
6. Return the existing plugin ID, version, installed timestamp, and status
   response.

The legacy `install_and_register()` path is no longer used by the install
endpoint. Package update and uninstall routes are unchanged.

At the D.4 checkpoint, the coordinator supported package installs with reused
providers and new Python wheel-set providers. D.5 extends this with package-
payload Integration providers. Newly proposed managed-Service providers
remain unsupported and are rejected before package staging.

The manager state file is placed beside the active plugin registry, keeping
custom registry locations and their manager graph together.

**Focused validation result (user-run, passed):** 345 passed in 113.03s (2026-12-19). D.4 is validated. The first run exposed an API response-shape regression: the route extracted the `PluginRegistryEntry` from the coordinator result, then incorrectly accessed it through a second `.registry_entry` attribute. The response now reads `plugin_id`, `plugin_version`, and `installed_at` directly from that entry (commit `d15269a`).

```bash
.venv/bin/python -m pytest -q tests/test_api_server.py tests/test_plugin_installation_manager_plans.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_execution.py
```


### Checkpoint D.5 — journal package-payload Integration providers

The install coordinator now supports newly proposed Integration providers using
the existing `package-payload` strategy.

- The planner records the provider's managed location as
  `packages/{plugin_id}`, matching the package directory that owns its
  implementation.
- The coordinator continues to stage and atomically publish the package through
  the existing package installer. It does not copy Integration code into a
  second provider directory.
- After package publication, a journaled verification step binds each proposed
  Integration provider to the exact published package directory identity and
  supplier component ID.
- The graph commit accepts this verified package-backed provider alongside
  existing Python wheel-set provider handles. Package-backed Integrations
  create no separate managed resource.
- If graph commit fails before the durable commit marker, normal package
  compensation removes the operation-owned package directory. There is no
  second provider payload to clean up.
- Recovery resolves an interrupted, side-effect-free provider-verification
  intent as failed before compensating the owning package directory.
- Package-authored code is not imported or executed during installation.
- Newly proposed managed-Service providers remain rejected before package
  staging. Their resource preparation and readiness contract is not yet
  implemented by this transaction coordinator.

**Focused validation pending (user-run).**

```bash
.venv/bin/python -m pytest -q tests/test_api_server.py tests/test_plugin_installation_manager_plans.py tests/test_plugin_installation_manager_state.py tests/test_plugin_installation_manager_execution.py
```


### Checkpoint D.6 — managed-Service provider publication and component-scoped runtime ownership

The package transaction now accepts the manifest's `service` provider with
`managed-service` provisioning. It verifies the provider against the exact
published package directory, commits its Service-instance resource and
consumer edges with the package operation, and keeps Service data/config
locations under application-managed storage. Service data defaults to retain.

The application owns shared Service processes through
`ManagedServiceRuntime`. One process is started per provider installation,
shared across consumers, and stopped after the last consumer releases it and
all active-use leases have ended. Startup failure rolls back providers started
by that request.

Runtime references are now component-scoped. The API exposes explicit
start/stop/lease methods for an Integration component's committed Service
dependencies. This is intentionally not connected to `PluginRuntimeService`:
that service owns Tool plugin processes, while Integration activation has its
own lifecycle. The returned endpoint map is the input for the Integration
runtime to inject when that activation path is connected. API shutdown and
startup rollback also stop all managed Service processes; a Tool runtime stop
does not implicitly release Integration-owned Service references.

Focused validation pending (user-run):

```bash
.venv/bin/python -m pytest -q \
  tests/test_api_server.py \
  tests/test_plugin_managed_service.py \
  tests/test_plugin_managed_service_runtime.py \
  tests/test_plugin_runtime_service.py \
  tests/test_plugin_installation_manager_plans.py \
  tests/test_plugin_installation_manager_execution.py \
  tests/test_plugin_installation_manager_state.py
```



### Checkpoint D.6a — archive-backed managed-Service provider installation

The existing managed-Service package-payload strategy remains unchanged. A
separate `managed-service-archive` strategy now has an Installation Manager
source manager and journaled transaction steps:

- Stage the archive under the manager-owned Service source root.
- Verify the declared SHA-256 before extraction and persist the staging
  directory identity in the operation journal.
- Publish the extracted source tree atomically under the provider's managed
  Service location, with an ownership marker containing the provider identity,
  pinned revision, and archive digest.
- Commit the Service provider and its existing Service-instance resource with
  the package graph.
- Pre-commit recovery compensates only the exact journaled staging/publication
  directories. Ambiguous publication intents remain unresolved rather than
  deleting a possibly published directory.

The source root is separate from the package payload and from Service
configuration/data storage. Runtime consumption of this source is a later
Web Search integration step; this checkpoint only provisions and commits it.

Focused validation pending (user-run):

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_service_archive_download.py \
  tests/test_plugin_installation_manager_state.py \
  tests/test_plugin_installation_manager_plans.py \
  tests/test_plugin_installation_manager_execution.py
```

### Checkpoint D.7 — shared-aware package removal transaction

Package DELETE now builds an immutable removal preview from the current provider
graph, active Service leases, and installed provider declarations. It refuses
removal when a package-owned provider payload is still required by another
consumer, when supplier ownership is unknown for a shared provider, when a supplier's
provider is in active use, or while an Integration from the target package
holds an active Service lease. Manager-owned shared providers are kept.

The removal operation is journaled before filesystem changes. The package is
moved to its existing same-root quarantine; the manager graph then atomically
releases the package's consumer edges, removes only providers/resources that
are no longer referenced, and records the graph commit marker before registry
removal. If graph commit fails, the package is restored. If registry or
quarantine cleanup fails after graph commit, the quarantine identity/path and
data policy remain in the journal for API-startup recovery.

Retained Service data is detached from a removed package-owned provider in the
same graph commit. The provider record is removed while retained data/config
locations remain as manager resources with no provider binding. Shared
manager-owned providers and their resources remain attached.

API startup now completes committed removal follow-up: registry removal,
quarantine cleanup, and explicit config/credential deletion. Successful
operations reach `complete`; incomplete post-commit cleanup stays
`cleanup_pending` and is retried on the next API start.

Focused validation pending (user-run):

```bash
.venv/bin/python -m pytest -q \
  tests/test_api_server.py \
  tests/test_plugin_uninstallation.py \
  tests/test_plugin_installation_manager_plans.py \
  tests/test_plugin_installation_manager_state.py \
  tests/test_plugin_installation_manager_execution.py \
  tests/test_plugin_managed_service_runtime.py
```



### Checkpoint D.8 — atomic shared-aware update graph commit

The state store now has a dedicated `commit_update_operation()` boundary for a
journaled `update` operation. It compares the expected manager graph digest
while holding the state-store lock, removes the old consumer edges, applies the
replacement provider/resource/consumer records, and writes the commit marker in
the same state-file replacement.

Provider and resource removals are validated against the resulting graph, not
the pre-update graph. A provider still referenced by another package's consumer
edge or managed resource therefore cannot be removed as part of this update.
Retained resources can be detached from a provider being removed, and dangling
consumer, resource, provider, or user-intent references reject the whole commit.
A stale graph snapshot leaves the graph and operation journal unchanged.

This is the atomic graph primitive only. Package staging/publication, provider
provisioning, active Integration/Service shutdown, registry follow-up, and
restart recovery for a complete package update are not yet wired through it.

Focused validation pending (user-run):

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_state.py
```


### Checkpoint D.9 — immutable shared-aware package update preview

Added `build_package_update_preview_plan()` to combine a complete package
removal preview with a replacement package install preview. The replacement
preview is built against the graph with the target package's old consumer edges
excluded, allowing compatible shared providers to be resolved and reused.

The combined plan pins the replacement package source, retains the original
manager graph snapshot digest for compare-before-commit, and records the old
consumer edges, provider installations, resources, and user-intent records to
release or detach alongside the replacement graph proposals. Both component
previews must be executable, target the same package, and have non-conflicting
replacement identities.

This is a deterministic planning increment only. The API update route still
uses the legacy package replacement function; transaction execution, provider
publication, active component shutdown, registry follow-up, and restart
recovery remain open.

Focused validation pending (user-run):

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_plans.py
```


### Checkpoint D.10a — package update transaction coordinator

Added `execute_package_update_operation()` to coordinate the complete package
replacement against the Installation Manager journal and provider graph.

- Validates that the supplied immutable plan is an executable update and that
  every proposed provider uses a supported provisioning strategy.
- Stages the replacement package and required Python/managed-Service archive
  providers, and reconciles generated files for retained Service providers.
- Publishes the replacement package and provider resources, then commits the
  shared-aware manager graph through the update commit boundary.
- Publishes the PluginRegistry entry and completes predecessor cleanup as
  post-commit follow-up. Pre-commit failures use the existing journaled
  compensation path; a committed graph is never rolled back.
- Closes the staged package handle on every exit path.

Added an end-to-end coordinator regression covering replacement publication,
registry update, and the journaled commit/finalization steps.

**Focused validation result (user-run, passed):** 72 passed in 1.79s.

```bash
.venv/bin/python -m pytest -q tests/test_plugin_installation_manager_execution.py
```

### Checkpoint D.10b — route package updates through Installation Manager

The existing `PUT /v1/plugins/{plugin_id}` route now uses the shared-aware
Installation Manager update plan and transaction coordinator instead of the
legacy `update_plugin_package()` path.

The route preserves the existing request contract and runtime/integration
mutation guards. It validates the uploaded package identity and strictly newer
version, builds the removal preview from the current provider graph and active
Service references, builds the combined update plan, journals the operation,
and executes the package/provider transaction. Existing response fields and
error categories are retained.

**Focused API validation result (user-run, passed):** 4 passed, 221 deselected
in 6.33s.

**Full API validation result (user-run, passed):** 225 passed in 120.74s.

```bash
.venv/bin/python -m pytest -q tests/test_api_server.py \\
  -k "plugin_api_updates_installed_package_and_preserves_install_timestamp or plugin_api_update_rejects_mismatched_and_non_newer_packages or plugin_api_update_rejects_unknown_request_fields or plugin_package_mutations_are_blocked_while_runtime_is_active"

.venv/bin/python -m pytest -q tests/test_api_server.py
```

D.10a and D.10b supersede the earlier D.8 and D.9 notes that described the
update graph primitive and preview as not yet connected to a live transaction
route. The update path is now transaction-backed and validated at the API
module boundary. Web Search runtime integration remains a separate open
verification item; it is not claimed as part of this update-route validation.
