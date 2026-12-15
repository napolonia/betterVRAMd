# P6 Implementation Slice 03 — Local Package Installation

**Status:** Proposed scope and contract for review; implementation not started  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_02_TEMP.md` (implementation and focused validation complete)  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> This slice begins the installation boundary established by the master design. It must remain separate from package inspection, catalog/UI work, plugin execution, and activation.

## 1. Purpose

Install a locally selected `.bvrplugin` package into betterVRAMd's managed plugin directory only after successful validation and explicit user confirmation.

The original package must remain untouched. Installed files must be placed under an application-controlled location and must never be executed or activated by this slice.

## 2. Scope

### In scope

- Define a managed plugin storage root, with an injectable root for tests.
- Revalidate the source package as part of installation; do not trust a stale inspection result or metadata supplied by the caller.
- Read and validate the package without extracting it first.
- Materialize the validated regular-file inventory under a staging directory inside the managed root.
- Enforce destination containment and reject unsafe pre-existing filesystem objects.
- Commit installation atomically so a failed operation does not leave a partially installed plugin.
- Preserve the original source package.
- Return a structured installation result identifying the plugin and installed location.
- Reject installation when the plugin is already present; updates/replacements are a later slice.

### Explicitly out of scope

- Plugin activation, enabling, process launch, import, or execution.
- Catalog registration or mutation, global settings, credentials, permissions, and sandbox grants.
- Update, downgrade, uninstall, rollback of an already committed installation, or retained-data choices.
- Toolbox UI, API routes, and chat integration.
- Online catalog/download/signature verification.
- Plugin runtime layout/entrypoint semantics.

## 3. Proposed installation model

1. Open the source package once and keep that same file handle for validation and materialization, avoiding a check-then-reopen gap.
2. Run the existing `inspect_package` checks against that handle.
3. Derive the destination directory name only from the validated manifest plugin ID. Never use an archive member path as a destination root.
4. Create a private, uniquely named staging directory inside the managed plugin root.
5. Materialize only the validated regular-file inventory. Resolve every destination from its normalized POSIX member path and independently verify that it remains beneath the staging root.
6. Create files exclusively, do not follow symlinks/reparse points, and apply restrictive permissions where supported. Do not preserve archive ownership, permissions, timestamps, or executable bits.
7. Verify written byte counts and CRC-32 values against the inspection inventory.
8. Commit by atomically renaming the completed staging directory to the final plugin-ID directory on the same filesystem.
9. If any step fails, remove only the staging directory created by this operation. Never remove or overwrite an existing plugin directory.
10. Return success only after the final directory is committed.

The installer does not execute files. Executable bits from ZIP metadata are not preserved.

## 4. Proposed storage layout

The production managed-root resolver and platform-specific location need agreement. The installer should accept an explicit managed root so tests do not depend on the user's real data directory.

Proposed package layout after installation:

```
<managed-plugin-root>/
  <plugin-id>/
    manifest.json
    <payload files...>
```

This first installer version rejects an existing `<plugin-id>` destination. Versioned side-by-side installations and update transactions are deferred.

## 5. Proposed public contract

Candidate API:

- `install_package(source, managed_root) -> PackageInstallationResult`
- `PackageInstallationError`: stable machine-readable error code, human-readable message, and optional plugin/member context.
- `PackageInstallationResult`: validated plugin ID, plugin version, installed directory, and the package inventory.

The managed root is explicit in the initial API. A production default path resolver can be added by the application-facing layer after the platform storage policy is agreed.

The installer should accept the same source forms as `inspect_package` (filesystem path or seekable binary stream), but it must own the source handle for the full validation-and-install transaction. Caller-owned stream ownership/position behavior must be explicitly specified before implementation.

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

1. Agree the installation contract, storage layout, and stream ownership rules.
2. Add immutable installation result/error types and exports.
3. Implement managed-root and staging-directory validation/creation.
4. Implement validation-plus-materialization from one open source handle.
5. Implement atomic commit and failure cleanup.
6. Add focused tests for successful install, source immutability, collisions, unsafe roots, traversal defense, write/CRC failures, rollback cleanup, and atomic visibility.
7. Run focused installer, package, manifest, and catalog tests.
8. Reconcile this slice with the master design.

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

## 9. Decisions required before implementation

1. **Installed layout:** confirm extraction of validated package files into `<managed-root>/<plugin-id>/` (proposed), rather than retaining the archive as the installed artifact.
2. **Managed-root location:** choose the cross-platform application data location. Proposed convention: `%LOCALAPPDATA%/betterVRAMd/plugins` on Windows and `$XDG_DATA_HOME/bettervramd/plugins` (or `~/.local/share/bettervramd/plugins`) on Linux.
3. **Caller streams:** choose whether `install_package` accepts caller-owned streams, or accepts only filesystem paths for this first installer. Path-only is simpler for a user-selected local package and makes source ownership unambiguous.
4. **Catalog boundary:** keep this slice filesystem-only (proposed), with catalog registration in a later slice, or include catalog registration in the same transaction. Filesystem-only is recommended because the current catalog is placeholder scaffolding and should not become an accidental architectural constraint.

## 10. Changelog

- 2026-12-15: Created after Slice 02 reconciliation. This document proposes the next narrow implementation slice; no installer code or behavior has been added.
