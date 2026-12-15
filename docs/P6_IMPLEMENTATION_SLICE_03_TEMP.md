# P6 Implementation Slice 03 — Local Package Installation

**Status:** Complete; focused validation passed; reconciled with master design  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_02_TEMP.md` (implementation and focused validation complete)  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> This slice implements the filesystem installation boundary only. It remains separate from catalog/UI work, plugin execution, and activation.

## 1. Purpose

Install a locally selected `.bvrplugin` package into betterVRAMd's managed plugin directory after the caller has obtained user approval. The installer itself performs no UI confirmation.

The original package remains untouched. Installed files are placed under an application-controlled location and are never executed or activated by this slice.

## 2. Agreed scope

- Revalidate the source package during installation; never trust stale inspection results or caller-supplied metadata.
- Accept a filesystem path as the source. Open it once and retain that handle for validation and materialization.
- Materialize the validated regular-file inventory under a staging directory inside the managed root.
- Enforce destination containment and reject unsafe pre-existing filesystem objects.
- Commit installation by same-volume directory rename.
- Preserve the original source package.
- Reject an existing plugin ID; updates/replacements are deferred.
- Keep this slice filesystem-only. Catalog registration is a later slice.

Out of scope: activation, process launch, import/execution, catalog mutation, credentials, permissions, sandbox grants, update/uninstall, UI/API routes, online distribution, signing, and runtime entrypoint semantics.

## 3. Installation model

1. Open the source package once in binary read-only mode. The public installer accepts a filesystem path, not a caller-owned stream.
2. Run `inspect_package` against that same open handle.
3. Derive the destination directory name only from the validated manifest plugin ID.
4. Create a private, uniquely named staging directory inside the managed root.
5. Materialize only the inspected regular-file inventory. Resolve every destination from its normalized POSIX member path and verify containment beneath staging.
6. Create files exclusively, reject links/reparse points in destination paths, and apply restrictive permissions where supported. Do not preserve archive ownership, permissions, timestamps, or executable bits.
7. Verify written byte counts and CRC-32 values against the inspection inventory.
8. Serialize cooperating installer transactions with an exclusive lock in the private managed root, then rename the completed staging directory to the final plugin-ID directory on the same filesystem.
9. If any step fails, remove only the staging directory created by this operation. Never remove an existing plugin directory or another process's lock.
10. Return success only after commit.

The installer does not execute files. It does not use `ZipFile.extract()` or `extractall()`.

## 4. Storage layout

```
<managed-plugin-root>/
  <plugin-id>/
    manifest.json
    <payload files...>
```

Production root:
- Windows: `%LOCALAPPDATA%/betterVRAMd/plugins`.
- Linux: `$XDG_DATA_HOME/bettervramd/plugins`, falling back to `~/.local/share/bettervramd/plugins`.

The API accepts an explicit managed root for tests and callers. `default_plugin_root()` provides the platform default.

## 5. Public API

- `install_package(source_path, managed_root) -> PackageInstallationResult`
- `PackageInstallationError`: stable machine-readable `code`, human-readable message, and optional plugin/member context.
- `PackageInstallationResult`: validated plugin ID, version, committed directory, and package inventory.
- `default_plugin_root() -> Path`: platform application-data location.

These names are exported from `vramd.plugins`. Catalog registration is deliberately not performed.

## 6. Security notes

- The source path must be a regular non-linked file. It is opened once and the same descriptor-backed stream is used for inspection and copying.
- Inspection validates the complete archive and manifest before a staging directory is created.
- Inventory paths are normalized by Slice 02 and independently checked for containment before writing.
- Parent directories are created and checked as real directories. Files use exclusive creation and no-follow flags where supported.
- A per-managed-root exclusive lock serializes cooperating installers. The managed root is restricted to the current user on POSIX.
- Staging is created inside the managed root; failed transactions clean only their own staging directory.
- A crash before commit may leave an orphan staging directory. Startup cleanup remains deferred; staging names are distinct from installed plugin IDs.
- Cross-platform behavior still requires user-run validation on the supported Windows/WSL and Linux environments.

## 7. Implementation and validation steps

1. [x] Agree installation contract, storage layout, and source ownership rules.
2. [x] Add immutable installation result/error types and exports.
3. [x] Implement managed-root and staging-directory validation/creation.
4. [x] Implement validation-plus-materialization from one open source handle.
5. [x] Implement commit serialization, same-volume rename, and failure cleanup.
6. [x] Add focused tests for successful install, source immutability, collisions, unsafe roots, invalid packages, rollback cleanup, lock preservation, and default-root resolution.
7. [ ] Run focused installer, package, manifest, and catalog tests.
8. [ ] Reconcile this slice with the master design.

## 8. Acceptance criteria

- [x] A valid package installs under its validated plugin ID with all payload bytes intact.
- [x] The source archive remains unchanged.
- [x] Invalid packages never produce an installed plugin directory.
- [x] Existing destinations are not overwritten.
- [x] Failed installs clean their own staging directory and lock only.
- [x] No package code is imported, executed, or activated.
- [x] User-run focused test suites pass (75 passed in 0.49s).
- [ ] Cross-platform validation is reviewed.

## 9. Changelog

- 2026-12-15: Created after Slice 02 reconciliation.
- 2026-12-15: Agreed extracted-directory installation, platform application-data root conventions, path-only source input held open across validation/copy, and filesystem-only scope with no catalog mutation.
- 2026-12-15: Added immutable `PackageInstallationError` and `PackageInstallationResult` contracts.
- 2026-12-15: Added `default_plugin_root()`, managed-root validation, private staging creation, one-handle inspection/materialization, bounded copying with CRC verification, exclusive file creation, per-root installer lock, atomic same-volume rename, and failure cleanup. Added `tests/test_plugin_installation.py`.
- 2026-12-15: User-run validation passed: `tests/test_plugin_installation.py`, `tests/test_plugin_package.py`, `tests/test_plugin_manifest.py`, and `tests/test_plugin_catalog.py` — 75 passed in 0.49s.
- 2026-12-15: Reconciled Slice 03 with `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`. Cross-platform validation outside the user's current environment remains pending.
