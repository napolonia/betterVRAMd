# betterVRAMd P6 Implementation Slice 09 — Safe Plugin Package Updates

**Status:** Complete; user-validated and reconciled  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_08_TEMP.md` (complete, user-validated, reconciled)  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> This slice adds a safe local package-update transaction for an already-installed plugin. It does not activate or execute plugin code.

## 1. Purpose

Implement the agreed update behavior: updating a plugin replaces its installed package while preserving the plugin's ordinary configuration and secure credentials automatically. Updates must not silently behave like uninstall-plus-reinstall, discard user data, or leave the registry pointing at a mismatched package.

## 2. Scope

### Included
- Accept a local `.bvrplugin` package for an already-registered plugin ID.
- Reinspect and validate the incoming package using the existing package inspector and installation safety rules.
- Require the incoming plugin ID to exactly match the registered target.
- Require a strictly newer semantic version than the currently registered version; reject equal or older versions.
- Serialize updates with the existing install/uninstall package-operation lock.
- Materialize the new package into a private staging directory under the managed root.
- Replace the old package through a same-filesystem quarantine/rename transaction.
- Update the registry version and installation metadata consistently with the committed package.
- Roll back to the prior package and registry state when the registry commit fails, without overwriting an unexpected replacement path.
- Preserve ordinary configuration and credentials by plugin ID. Do not read, rewrite, migrate, or delete either store.
- Add an API update route with bounded request-body handling consistent with the existing install endpoint.
- Add focused tests for validation, version policy, path safety, locking, commit/rollback, data preservation, and API behavior.

### Explicitly excluded
- Plugin-defined configuration schema validation or migration.
- Credential migration or replacement.
- Updating a running plugin; no plugin process lifecycle exists yet.
- Plugin activation, import, launch, or execution.
- Remote catalogs, downloads, signatures, provenance, or automatic update checks.
- Toolbox update UI.
- Hot reload or runtime handover.

## 3. Transaction contract

1. Validate the registered plugin and inspect the incoming package before modifying the installed package.
2. Confirm exact plugin ID match and a strictly newer semantic version.
3. Acquire the shared package-operation lock and re-read registry state under the lock.
4. Materialize the new package into a private staging directory under the managed root.
5. Inspect the current installed directory without following links; refuse unsafe trees.
6. Move the current package to a unique quarantine path, then move the staged package into the canonical plugin directory.
7. Commit the new registry version/metadata.
8. If registry persistence fails, restore the previous package only when the canonical destination and quarantine identities prove restoration is safe. If restoration cannot be proven safe, preserve the quarantine and report recovery required.
9. After the registry commit, remove the old quarantine. If cleanup fails, report update success with cleanup pending; do not roll back the committed new package.
10. Leave configuration and credentials untouched throughout every success and failure path.

**Decision:** Preserve the original `installed_at` value. Slice 09 does not add `updated_at` or change registry schema version 1. The API route is `PUT /v1/plugins/{plugin_id}/package`, with a `package_base64` JSON field and the existing 16 MiB decoded upload cap.

## 4. API contract

- Add an update operation for an installed plugin, scoped by plugin ID.
- Use the existing bounded package-upload approach and enforce the existing decoded-package size limit.
- Reject a package whose manifest ID differs from the URL target.
- Return the installed version and an explicit cleanup/recovery status without exposing filesystem internals beyond an approved recovery state.
- Preserve existing install, uninstall, list, lookup, and configuration routes.

The update endpoint uses `PUT /v1/plugins/{plugin_id}/package`, matching the existing plugin configuration PUT convention. The response includes the preserved `installed_at`, new version, status, and cleanup-pending state.

## 5. Failure and recovery behavior

- Invalid packages, ID mismatch, version-policy failure, busy lock, unsafe package trees, and staging failures leave the installed package and registry unchanged.
- Registry commit failure triggers guarded rollback to the old package.
- Failed rollback preserves recoverable quarantine data and reports recovery required; never delete the only known-good package.
- Old-package quarantine cleanup failure does not invalidate a committed update.
- Configuration and credentials remain unchanged even when update fails or requires recovery.
- No automatic retries or crash recovery are introduced.

## 6. Implementation checklist

1. [x] Confirm registry timestamp/metadata policy and API route convention.
2. [x] Implement update transaction using the shared package-operation lock.
3. [x] Add guarded rollback and post-commit quarantine cleanup.
4. [x] Add API endpoint and bounded package request handling.
5. [x] Add focused service and API tests.
6. [x] User runs focused validation.
7. [x] Reconcile the completed slice with the master design.

## 7. Acceptance criteria

- [x] Only an already-installed plugin with the exact matching ID can be updated.
- [x] Only a strictly newer semantic version is accepted.
- [x] Invalid or unsafe packages never alter the installed package or registry.
- [x] A successful update atomically installs the new package and records its version.
- [x] Registry failure restores the old package or preserves it in a reported recovery location.
- [x] Cleanup failure after commit is reported without rolling back the new version.
- [x] Configuration and credentials are preserved byte-for-byte / reference-for-reference and are never touched by the update operation.
- [x] Install, update, and uninstall serialize through the same lock.
- [x] No plugin code is imported, activated, launched, or executed.

## 8. Deferred decisions

- Registry timestamp semantics and whether schema version 1 needs a compatible additive field.
- Exact API method/path and response shape.
- Whether a later UI offers version comparison or confirmation details.
- Schema-driven configuration migration, if ever required.
- Running-process update coordination after plugin lifecycle exists.

## 9. Implementation and validation — 2026-12-15

Implemented on `vmm-sleep-wake` and user-validated.

- Added `PluginRegistry.update_installation`, which atomically changes only the package version and preserves `installed_at`, `install_dir`, and plugin identity.
- Added SemVer precedence comparison, including prerelease identifiers and build-metadata exclusion.
- Added a transactional update service using the shared `.bvrplugin-install.lock`, safe staging/materialization, same-root quarantine, guarded rollback, and post-commit cleanup-pending reporting.
- Update service has no configuration or credential-store dependency and never accesses either store.
- Added `PUT /v1/plugins/{plugin_id}/package` with strict `package_base64` payload validation, 16 MiB decoded package limit, and stable error/status mapping.
- Added **11 service tests** for successful replacement, SemVer ordering, ID mismatch, invalid packages, lock contention, materialization failure, rollback, recovery preservation, cleanup failure, and symlink safety.
- Added **3 focused API tests** for successful update, mismatch/older-version rejection, and unknown request fields.

User-run validation on 2026-12-15:

```text
50 passed in 0.24s
11 passed, 173 deselected in 6.14s
```

Commands run:

```bash
.venv/bin/python -m pytest tests/test_plugin_updates.py tests/test_plugin_installation.py tests/test_plugin_registry.py tests/test_plugin_uninstallation.py -q
.venv/bin/python -m pytest tests/test_api_server.py -k plugin_api -q
```

No plugin code execution, activation, or process lifecycle was introduced.

## 10. Changelog

- 2026-12-15: Planned as the next narrow plugin-foundation slice after Slice 08.
- 2026-12-15: Implemented the package update transaction, registry version update, and bounded API endpoint.
- 2026-12-15: User validation passed: 50 focused service tests and 11 focused plugin API tests; Slice 09 reconciled with the master design.
