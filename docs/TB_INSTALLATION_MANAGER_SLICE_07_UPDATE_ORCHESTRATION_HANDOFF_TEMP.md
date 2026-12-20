# Installation Manager Slice 07: Update Transaction Orchestration Handoff

**Status:** Active handoff. No implementation changes are included in this document.
**Target branch:** `vmm-sleep-wake` only. Do not create or switch branches.
**Parent task:** [Package and Provider Transaction Orchestration](TB_INSTALLATION_MANAGER_IMPL_SLICE_07_PACKAGE_PROVIDER_TRANSACTION_ORCHESTRATION_TEMP.md)
**Current starting commit:** `5c47a8e5d36b3419cffa056097a8a7b1dfeb73f9` (2026-12-20).
**Immediate objective:** Resume Slice 07 at the implemented shared-aware update preview (D.9), verify its outstanding tests, then implement the complete journaled package-update path without regressing the accepted install, uninstall, or Web Search flows.

## 1. Working rules

- Work directly on `vmm-sleep-wake`. Never create another branch.
- Use Git. Desktop Commander is not needed.
- The user runs tests locally and reports the output. Do not claim tests passed without that output.
- Keep changes narrow and checkpointed. Inspect the actual callers and tests before changing an existing path.
- Preserve working package installation, package removal, provider provisioning, Managed Service ownership, Integration leases, and Web Search behavior.
- Do not add unrelated security hardening, limits, timeouts, UI, catalogue, signing, or distribution work.
- Do not add test timeouts.
- Do not reset, clean, or overwrite the user's local working tree. At handoff time, local-only state included `M config/default.toml` and `?? packages/web-search/resolved-runtime.txt`; verify before any local operation and leave those files untouched.
- Keep package-authored code non-executable during install/update. Preserve the package-carried wheel materializer as a compatibility path.
- The manager graph commit is authoritative. Never roll back graph state after its durable commit marker is written.
- Use journaled operation ownership and exact directory identities for recovery/compensation. Do not use filename age or broad stale-stage deletion.

## 2. Accepted baseline and current state

### Recently verified by the user

- Integration/package lifecycle focused run: **281 passed** across:
  - `tests/test_api_server.py`
  - `tests/test_plugin_installation_manager_execution.py`
  - `tests/test_installation_manager_bootstrap.py`
- The latest API behavior maps an uninstalled package start to `404 plugin_not_installed`, a non-executable package to `409 plugin_not_executable`, and other component startup failures to `503 plugin_start_failed`.
- Slice 06 package-install recovery is wired into API startup before provider graph bootstrap and committed-removal recovery.

### Slice 07 implementation already present

See the parent Slice 07 document for the detailed design and checkpoint history. The current documented state includes:

- Checkpoint A audit and Checkpoint B aggregate package install planning.
- B.1 manager graph digest and lock-held compare-before-commit for installs.
- C safe staged package handle with publish/rollback/close and source digest revalidation.
- D.1 immutable plan-to-journal operation creation.
- D.2 provider graph bootstrap, D.3 API-startup bootstrap, D.4 install route through the transaction coordinator.
- D.5 package-payload Integration providers.
- D.6 managed-Service provider publication and component-scoped runtime ownership.
- D.6a archive-backed managed-Service provider installation.
- D.7 shared-aware package removal transaction and startup recovery.
- D.8 atomic shared-aware update graph-commit primitive, implemented but its focused test command is still recorded as pending.
- D.9 immutable shared-aware package update preview, implemented but its focused test command is still recorded as pending.

D.9 combines the package removal preview with the replacement package install preview. It excludes the target package's old consumer edges while resolving replacement requirements, pins the replacement source, retains the original graph snapshot digest, and records the old edges/providers/resources/user-intents to release or detach. It is planning only: the API update route still uses the legacy package replacement path.

## 3. First action: establish the real baseline

Run these focused tests first, without changing code:

```bash
.venv/bin/python -m pytest -q \
  tests/test_plugin_installation_manager_state.py \
  tests/test_plugin_installation_manager_plans.py
```

This verifies D.8's atomic update commit primitive and D.9's combined update preview. Report the exact result before proceeding.

If either fails:
1. Inspect the failing assertion and the relevant implementation.
2. Determine whether the test is stale or the implementation is wrong; do not assume either.
3. Make the smallest correction consistent with the existing graph and journal contracts.
4. Rerun the same focused command.

## 4. Checkpoint E: audit the existing package-update path

After the D.8/D.9 tests pass, trace the real update flow before implementation. At minimum inspect:

- `vramd/api/server.py`: package update route and API lifecycle/recovery wiring.
- `vramd/plugins/updates.py`: current package replacement and rollback behavior.
- `vramd/plugins/installation_manager_plans.py`: D.9 update preview and its plan records.
- `vramd/plugins/installation_manager_state.py`: update operation creation, graph snapshot checks, and `commit_update_operation()`.
- `vramd/plugins/installation_manager_execution.py`: install/removal execution and recovery patterns to reuse.
- Provider-specific staging/publication managers for Python environments and managed-Service archives.
- Integration and Managed Service lifecycle/lease methods used by update and removal.
- Existing update/API/manager tests.

Record the actual call sequence and identify the smallest seam for replacing the legacy update route. Do not rewrite `updates.py` or introduce a second package quarantine/lock mechanism without proving the existing primitive cannot be reused.

### Audit questions

1. Does update currently stop the target package's active Integration components and release their Service references before package mutation?
2. Can replacement package payload and every newly required provider be staged and verified while the old package remains usable?
3. How are compatible shared providers reused, and how are old provider edges/resources released only at graph commit?
4. Which package/provider directory identities and source digests are durably journaled before publication?
5. What happens if failure occurs before graph commit, immediately after graph commit, during registry publication, or during quarantine cleanup?
6. Can API startup recover every post-commit follow-up idempotently without rolling back the committed graph?
7. Are configuration, credentials, and explicitly retained component data preserved across update?

## 5. Checkpoint F: journaled shared-aware package update

Implement the narrowest complete update transaction using the existing D.9 plan and D.8 graph-commit primitive.

Required ordering and invariants:

1. Inspect the replacement archive and calculate/pin its exact SHA-256.
2. Build the immutable update preview from one manager graph snapshot, excluding only the target package's old consumer edges for replacement resolution.
3. Persist the complete plan and operation identity in the journal before side effects.
4. Revalidate the source pin, package target, and graph snapshot before applying.
5. Stop the target package's Integration components and release their component-scoped Managed Service references using existing lifecycle methods. Respect active-use leases; do not force-stop active use.
6. Stage the replacement package and all proposed provider resources privately. Reuse compatible shared providers rather than duplicate them.
7. Publish operation-owned provider resources and replacement package payload using the existing safe publication handles. Keep the prior package available until the new package is ready to reach the logical commit point.
8. Atomically replace old consumer edges/provider/resource records with the replacement graph and write the durable commit marker through `commit_update_operation()`, comparing the expected graph digest under the state-store lock.
9. Treat registry replacement and old-package quarantine cleanup as post-commit follow-up. Persist enough identity/path/data-policy information to resume them after restart.
10. Before commit, compensate only exact operation-owned staged/published resources and restore the old package unchanged. After commit, never roll back the graph; mark follow-up as activation/cleanup pending and recover it on API startup.
11. Preserve existing configuration, credentials, and explicitly retained component data according to current policy. Do not silently delete user data.

### Required focused coverage

- Compatible shared-provider reuse during update.
- New provider staging/publication and replacement graph commit.
- Old provider retained when another consumer still references it.
- Old provider/resource removed only when no consumer/reference remains and ownership/retention rules permit it.
- Package version/source validation and stale graph rejection.
- Failure at each pre-commit stage restores the prior working package and graph.
- Failure after graph commit leaves the new graph authoritative and is recoverable on API restart.
- Registry publication and quarantine cleanup are idempotent.
- Integration shutdown and active Service leases prevent unsafe mutation.
- Configuration/credentials and retained data survive update.

Keep tests deterministic and use existing fixtures/helpers where appropriate. Do not add live Web Search network calls to ordinary automated tests.

## 6. Checkpoint G: end-to-end lifecycle regression and acceptance

Once update orchestration is implemented, run progressively:

1. State/planning tests:
   `tests/test_plugin_installation_manager_state.py`,
   `tests/test_plugin_installation_manager_plans.py`.
2. Execution/recovery tests:
   `tests/test_plugin_installation_manager_execution.py`,
   `tests/test_plugin_installation_manager_state.py`.
3. Package lifecycle/API tests:
   `tests/test_api_server.py`,
   `tests/test_plugin_updates.py`,
   `tests/test_plugin_uninstallation.py`,
   `tests/test_plugin_installation.py`.
4. Provider and Service regressions:
   `tests/test_plugin_python_provider_environment.py`,
   `tests/test_plugin_python_provider_publication.py`,
   `tests/test_plugin_service_archive_download.py`,
   `tests/test_plugin_managed_service.py`,
   `tests/test_plugin_managed_service_runtime.py`,
   `tests/test_plugin_integration_connections.py`.
5. Re-run the accepted Web Search/Tool dispatch regression set where the changes touch activation or connection lifecycle.

Use the actual focused test inventory discovered during the audit; adjust this list if filenames differ. Do not run a broad full-project suite merely for ceremony.

User acceptance should include a real installed-package update/uninstall lifecycle check where practical, confirming that the Web Search Integration still starts, invokes, and stops after update, and that shared-provider retention and cleanup match the preview decisions.

## 7. Documentation reconciliation and completion

When implementation and user validation are complete:

- Update the parent Slice 07 status/checkpoint records with exact user-run results.
- Reconcile permanent Toolbox Architecture/Implementation docs with delivered transaction behavior.
- Update `docs/TOOLBOX_NEXT_TASKS_TEMP.md` to remove only work actually completed and accepted.
- Retire temporary checkpoint documents only after their useful decisions and evidence are reconciled.
- Do not mark the entire Toolbox backlog complete while other first-milestone items remain open.

## 8. Out of scope

- New branches or branch strategy changes.
- General package catalogue, online distribution, signing, publisher identity, or provenance infrastructure.
- Arbitrary package install hooks or package-authored code execution.
- New sandbox/process-supervisor architecture.
- UI redesign or unrelated policy/security hardening.
- Broad refactors of the already-working Integration, MCP, Web Search, PluginRegistry, or Managed Service paths.
