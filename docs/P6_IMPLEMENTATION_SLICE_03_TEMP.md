# P6 Implementation Slice 03 — Local Package Installation

**Status:** Contract agreed; implementation in progress  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_02_TEMP.md` (implementation and focused validation complete)  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> This slice begins the installation boundary established by the master design. It remains separate from package inspection, catalog/UI work, plugin execution, and activation.

## 1. Purpose

Install a locally selected `.bvrplugin` package into betterVRAMd's managed plugin directory only after successful validation and explicit user confirmation.

The original package remains untouched. Installed files are placed under an application-controlled location and are never executed or activated by this slice.

## 2. Agreed scope

### In scope

- Define a managed plugin storage root, with an injectable root for tests.
- Revalidate the source package during installation; never trust a stale inspection result or caller-supplied metadata.
- Accept a filesystem path as the source for this first installer API. The installer opens it once and retains that handle for validation and materialization.
- Materialize the validated regular-file inventory under a staging directory inside the managed root.
- Enforce destination containment and reject unsafe pre-existing filesystem objects.
- Commit installation atomically so a failed operation does not leave a partially installed plugin.
- Preserve the original source package.
- Return a structured installation result identifying the plugin and installed location.
- Reject installation when the plugin is already present; updates/replacements are deferred.
- Keep this slice filesystem-only. Catalog registration is a later slice.

### Explicitly out of scope

- Plugin activation, enabling, process launch, import, or execution.
- Catalog registration or mutation, global settings, credentials, permissions, and sandbox grants.
- Update, downgrade, uninstall, rollback of an already committed installation, or retained-data choices.
- Toolbox UI, API routes, and chat integration.
- Online catalog/download/signature verification.
- Plugin runtime layout/entrypoint semantics.

## 3. Agreed installation model

1. Open the source package once in binary read-only mode and retain the same handle for validation and materialization. The public installer accepts a filesystem path, not a caller-owned stream.
2. Run the existing `inspect_package` checks against that same handle.
3. Derive the destination directory name only from the validated manifest plugin ID. Never use an archive member path as a destination root.
4. Create a private, uniquely named staging directory inside the managed root.
5. Materialize only the validated regular-file inventory. Resolve every destination from its normalized POSIX member path and independently verify that it remains beneath the staging root.
6. Create files exclusively, do not follow symlinks/reparse points, and apply restrictive permissions where supported. Do not preserve archive ownership, permissions, timestamps, or executable bits.
7. Verify written byte counts and CRC-32 values against the inspection inventory.
8. Commit by atomically renaming the completed staging directory to the final plugin-ID directory on the same filesystem, without replacing an existing destination.
9. If any step fails, remove only the staging directory created by this operation. Never remove or overwrite an existing plugin directory.
10. Return success only after the final directory is committed.

The installer does not execute files. Executable bits from ZIP metadata are not preserved.

## 4. Agreed storage layout

Installed files are materialized as:

```
<managed-plugin-root>/
  <plugin-id>/
    manifest.json
    <payload files...>
```

The production root follows application-data conventions:
- Windows: `%LOCALAPPDATA%/betterVRAMd/plugins`.
- Linux: `$XDG_DATA_HOME/bettervramd/plugins`, falling back to `~/.local/share/bettervramd/plugins`.

The implementation accepts an explicit managed root for tests and callers. This slice rejects an existing `<plugin-id>` destination. Versioned side-by-side installations and update transactions are deferred.

## 5. Agreed public contract

- `install_package(source_path, managed_root) -> PackageInstallationResult`
- `PackageInstallationError`: stable machine-readable error code, human-readable message, and optional plugin/member context.
- `PackageInstallationResult`: validated plugin ID, plugin version, installed directory, and the package inventory.

The managed root is explicit in the initial API. A production default path resolver is a separate helper; it must not make tests depend on the user's real data directory.

## 6. Security and failure requirements

- Never extract using `ZipFile.extract()` or `extractall()`.
- Do not trust archive names, file modes, ownership, or other metadata as filesystem instructions.
- Reuse Slice 02 path normalization and inspection checks; independently enforce safe destination handling.
- Reject a managed root that is a symlink or non-directory. Do not silently follow a symlinked plugin destination or staging path.
- Create staging under the managed root so final rename stays on the same filesystem.
- Do not overwrite an existing plugin directory, including a symlink or other filesystem object at that path.
- Use exclusive file creation and bounded copying.
- Ensure cleanup cannot escape the staging directory and cannot delete pre-existing user data.
- Preserve the source package byte-for-byte.
- A crash before commit may leave an orphan staging directory; startup cleanup policy is not part of this slice unless implementation demonstrates it is required for correctness. Staging names must be unmistakable and never treated as installed plugins.
- Cross-platform symlink/reparse-point handling and atomic rename behavior must be explicitly tested on supported platforms.

## 7. Implementation steps

1. [x] Agree installation contract, storage layout, and source ownership rules.
2. [x] Add immutable installation result/error types and exports.
3. [x] Implement managed-root and staging-directory validation/creation.
4. [ ] Implement validation-plus-materialization from one open source handle.
5. [ ] Implement atomic commit and failure cleanup.
6. [ ] Add focused tests for successful install, source immutability, collisions, unsafe roots, traversal defense, write/CRC failures, rollback cleanup, and atomic visibility.
7. [ ] Run focused installer, package, manifest, and catalog tests.
8. [ ] Reconcile this slice with the master design.

## 8. Acceptance criteria

- A valid package installs into the managed root under its validated plugin ID.
- The installed tree contains the manifest and all regular payload files with the expected bytes.
- The source archive remains unchanged.
- Invalid packages never produce an installed plugin directory.
- Existing destinations are never overwritten.
- Failed installs leave no partially installed final directory and clean up only their own staging directory.
- No archive-controlled path can escape the staging root.
- No package code is imported, executed, or activated.
- Results and errors are deterministic and structured.

## 9. Changelog

- 2026-12-15: Created after Slice 02 reconciliation.
- 2026-12-15: Agreed extracted-directory installation, platform application-data root conventions, path-only source input held open across validation/copy, and filesystem-only scope with no catalog mutation.
- 2026-12-15: Added immutable `PackageInstallationError` and `PackageInstallationResult` contracts in `vramd/plugins/installation.py`; exported both from `vramd.plugins`.
- 2026-12-15: Added `default_plugin_root()` for Windows LocalAppData and Linux XDG data locations, plus private managed-root validation and staging-directory creation helpers. Exported the root resolver.
