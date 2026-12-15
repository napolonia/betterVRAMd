# betterVRAMd P6 Implementation Slice 08 — Explicit Retained-Data Choices

**Status:** Complete and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_07_TEMP.md` (implemented, user-validated, reconciled)  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> This slice connects the existing package-uninstall flow with the ordinary configuration store and secure credential service. Uninstall must never silently discard user data. The user must explicitly choose whether plugin configuration and credentials are retained or deleted.

## 1. Purpose

Implement the agreed uninstall data-retention choice for a plugin's ordinary configuration and secure credentials. Preserve the existing safe package-uninstall transaction and make data cleanup a deliberate, observable follow-up to successful package removal.

This is a lifecycle/data-management slice only. It does not execute, activate, or launch plugin code.

## 2. Scope

### Included

- Extend the uninstall service/API contract to accept an explicit data policy:
  - `retain`: preserve ordinary configuration and secure credentials.
  - `delete`: after package and registry removal commits, delete that plugin's ordinary configuration and all credentials owned by that plugin.
- Preserve backward safety: callers that omit the policy must retain data, never delete it.
- Add a credential-service operation to delete all credentials scoped to one plugin, without returning secret values or exposing credential enumeration over HTTP.
- Implement native backend enumeration/deletion using application-owned namespace and plugin identity:
  - Windows Credential Manager generic credentials.
  - Linux Secret Service attributes.
- Ensure plugin-scoped cleanup cannot affect another plugin's credentials.
- Delete the plugin's ordinary configuration directory only after uninstall has committed.
- Report package-removal success separately from retained-data cleanup status. Cleanup failures must be explicit and recoverable; they must not recreate the plugin registry entry or falsely report that all data was deleted.
- Keep uninstall's existing quarantine, locking, path-safety, and rollback guarantees.
- Add fake-backend tests for plugin credential cleanup and lifecycle/API tests for both policies and cleanup failures.

### Explicitly excluded

- Credential entry/replacement UI or HTTP routes.
- Any HTTP route that retrieves, lists, or returns secret values.
- Automatic credential deletion without an explicit `delete` policy.
- Plugin execution, activation, process isolation, or sandboxing.
- Plugin updates/upgrades or configuration schema migrations.
- Orphan credential discovery across all plugins or global secure-store cleanup.
- Automatic retries/background cleanup jobs. A later slice may add a user-visible retry mechanism if needed.

## 3. Uninstall policy contract

- The policy applies only to data owned by the exact plugin ID being uninstalled.
- `retain` preserves configuration and credentials unchanged. This is the safe default for omitted policy values and older callers.
- `delete` is an explicit user decision. The API must reject unknown policy values rather than guessing.
- Package and registry removal retain their current transactional behavior.
- Data deletion begins only after the package has been removed from the registry successfully. If package removal fails or rolls back, configuration and credentials remain untouched.
- If cleanup partially fails after package removal, the plugin remains uninstalled. The result must distinguish:
  - package removed;
  - configuration cleanup complete/pending/failed;
  - credential cleanup complete/pending/failed.
- Never claim deletion succeeded when a backend operation failed or could not be verified.
- A cleanup failure must not trigger automatic deletion of the remaining data or an unsafe rollback of package removal.
- Reinstalling the same plugin ID after a retain choice may make retained data addressable again, subject to normal plugin registration and credential-reference ownership checks.

## 4. Credential service extension

- Add a trusted in-process `delete_plugin_credentials(plugin_id)` operation.
- Validate that the plugin is currently registered before initiating the uninstall transaction's post-commit cleanup, or use a narrowly scoped internal cleanup capability tied to the just-completed uninstall transaction. Do not weaken normal per-operation registration checks for ordinary callers.
- Backend deletion must match both the application namespace and exact plugin ID.
- Windows must enumerate only application-owned generic credentials whose target identity has the exact plugin scope.
- Linux must search only items with exact application namespace and plugin ID attributes.
- Delete only matched items. Do not enumerate or expose credential contents to the caller.
- A missing credential is an idempotent success; locked/unavailable stores and backend failures are sanitized cleanup failures.
- Do not add a plaintext index, cache, or fallback store.

## 5. API contract

- Extend `DELETE /v1/plugins/{plugin_id}` with an optional bounded JSON body containing `data_policy`.
- Accepted values: `retain` and `delete`.
- An omitted body or omitted `data_policy` means `retain`.
- The response must report package removal and each data-cleanup outcome separately.
- No secret values, credential references, native backend identifiers, or raw backend errors may appear in the response.
- Existing callers that send no body remain safe and compatible.

## 6. Failure and recovery behavior

- If validation, package inspection, quarantine, or registry commit fails, no user data is deleted.
- If package removal commits and configuration cleanup fails, report cleanup pending/failed while leaving the plugin uninstalled.
- If credential cleanup fails because the store is locked or unavailable, report credential cleanup pending/failed and preserve whatever remains.
- Cleanup must be idempotent so the user or a later recovery workflow can safely retry it.
- Do not automatically retry in this slice.
- Preserve sanitized errors and never include secret material or secret-bearing exception chains.

## 7. Implementation checklist

1. [x] Inspected and preserved the existing quarantine, locking, registry commit, and rollback transaction.
2. [x] Extended the credential backend contract with internal plugin-scoped deletion after uninstall commit.
3. [x] Implemented scoped deletion in Windows Credential Manager and Linux Secret Service adapters.
4. [x] Extended uninstall with explicit retain/delete policy and independent post-commit cleanup outcomes.
5. [x] Extended DELETE API with an optional JSON body; omitted policy remains retain and unknown values are rejected.
6. [x] Added fake-backend, configuration, uninstall-service, and API tests for retention, scoped cleanup, idempotency, and cleanup failures.
7. [ ] User runs focused validation.
8. [ ] Reconcile the completed slice with the master design.

## 8. Acceptance criteria

- [x] Uninstall without a policy retains configuration and credentials.
- [x] Explicit `retain` preserves both stores.
- [x] Explicit `delete` removes only the target plugin's configuration and credentials after package/registry removal commits.
- [x] A failed or rolled-back package uninstall never deletes user data.
- [x] One plugin's cleanup cannot delete another plugin's credentials or configuration.
- [x] Credential cleanup never returns secret values or native identifiers.
- [x] Locked/unavailable stores and partial cleanup failures are reported accurately.
- [x] Cleanup is idempotent.
- [x] Existing uninstall safety/rollback guarantees remain intact.
- [x] No plugin code is imported, activated, launched, or executed.

## 9. Deferred decisions

- User-facing confirmation wording and Toolbox uninstall dialog.
- Explicit retry UI or background cleanup/recovery workflow.
- Retention choices for plugin updates or replacement.
- Credential migration, backup, export, and sharing.
- Orphan credential discovery and global secure-store maintenance.

## 10. Changelog

- 2026-12-15: Created after Slice 07 reconciliation. Implements the already-agreed retain/delete choice for plugin configuration and credentials during uninstall, with retention as the safe compatibility default and deletion only after package/registry removal commits.


## 11. Implementation progress — 2026-12-15

Implemented and user-validated on `vmm-sleep-wake`:

- Native backends now support exact plugin-scoped credential deletion. Windows enumerates the application's plugin target prefix and re-checks generic credential type and exact prefix before deletion. Linux searches by application namespace and plugin ID and re-checks attributes before deleting.
- Credential and ordinary-configuration cleanup entry points are private post-uninstall methods. They deliberately bypass the now-removed registry entry only for the uninstall transaction; ordinary credential/configuration operations still require a registered plugin.
- Configuration deletion validates the private root and target directory, rejects symlinks/reparse points and special entries, and is idempotent.
- Uninstall defaults to `retain`; `delete` runs only after registry removal commits. Configuration and credential cleanup outcomes are reported independently. Package removal is not rolled back if data cleanup fails.
- `DELETE /v1/plugins/{plugin_id}` accepts an optional JSON body (maximum 1 KiB) with `data_policy`. Empty/omitted body retains data. The response exposes no secret values, references, native identifiers, or raw backend errors. `cleanup_pending` also reflects failed/pending data cleanup.
- Added focused tests for native-backend contract fakes, config deletion safety, uninstall lifecycle and cleanup failures, API policy validation, and protection of user data when the registry commit rolls back.

User-run validation on 2026-12-15:
- `.venv/bin/python -m pytest tests/test_plugin_credentials.py tests/test_plugin_configuration.py tests/test_plugin_uninstallation.py -q` — **52 passed in 0.27s**.
- `.venv/bin/python -m pytest tests/test_api_server.py -k plugin_api -q` — **8 passed, 173 deselected in 8.30s**.
- The initial symlink-safety test setup failed because its parent config root was not created. The test now creates that root before installing the symlink; the corrected focused suite passed.

Native Windows Credential Manager and Linux Secret Service integration still require validation on hosts with those services available.


## 12. Reconciliation — 2026-12-15

Slice 08 is complete and reconciled with the master design. The uninstall flow now defaults to retaining ordinary configuration and credentials, while explicit `data_policy="delete"` performs plugin-scoped cleanup only after package/registry removal commits. Cleanup results are reported independently and idempotently; partial failure leaves the plugin uninstalled and reports the affected cleanup state. The API accepts a bounded optional body and rejects unknown policy fields/values. User validation passed **52 focused credential/configuration/uninstallation tests** and **8 focused plugin API tests**. Native secure-store integration on Windows and Linux remains host-dependent and is not claimed as validated by the fake-backend tests.
