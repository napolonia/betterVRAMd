# P6 Implementation Slice 02 — Plugin Package Container and Inspection

**Status:** In progress — Steps 1–7 complete; focused package-inspection tests added, user-run validation pending  
**Branch:** `vmm-sleep-wake`  
**Created:** 2026-12-14  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_01_TEMP.md` (complete)

> This is the working implementation plan for Slice 02. It builds on the completed manifest v1 contract. Decisions marked **Proposed** are implementation defaults for this slice and must be revisited if repository constraints or security review contradict them.

## 1. Purpose

Define and implement a platform-neutral local plugin package container and a safe inspection/validation layer. A package must be inspectable before the user approves installation. This slice does not install, execute, import, or activate plugin code.

## 2. Inputs and dependencies

- Slice 01 manifest parser/validator in `vramd/plugins/manifest.py` and `vramd/plugins/validation.py`.
- Agreed P6 direction: initial plugin sources are local files; the original package remains untouched; after validation and user confirmation, a copy is placed in betterVRAMd's managed plugin directory.
- Plugin packages may contain Tools, Integrations, or both, and manifest component dependencies remain component-scoped.
- Current catalog/API/UI are placeholder scaffolding and must not constrain the package architecture.

## 3. Proposed package format

### 3.1 Container

- **Proposed:** use a ZIP-based, platform-neutral package with the extension `.bvrplugin`.
- Treat the extension as a file association/convention only. The content must be validated as a ZIP archive; never trust the filename or extension.
- The package is a data container. No package hooks, setup scripts, install-time commands, or executable entrypoints are run during inspection or installation.
- The package contains exactly one manifest at the archive root, named `manifest.json`, whose content follows the Slice 01 manifest v1 contract.
- All other files are plugin payload files addressed by relative archive paths.

### 3.2 Package contents

- The manifest is the authoritative declaration of plugin identity, version, components, actions, permissions and dependencies.
- Payload files are implementation resources. Slice 02 does not define the runtime entrypoint protocol or permit executing payloads.
- Empty directories need not be preserved.
- The package may contain only one root manifest. Nested files named `manifest.json` are ordinary payload unless later design requires otherwise.
- No signature or online-catalog metadata is required for the initial local-only workflow. Package authenticity/signing can be designed later; local origin does not imply trust.

## 4. Safe inspection requirements

The package inspector must:

- Open archives read-only and never modify the source package.
- Reject invalid ZIP data, encrypted entries, unsupported compression methods, corrupt members, and archives with duplicate member names.
- Reject absolute paths, drive-qualified paths, UNC paths, backslashes if they create platform-dependent interpretation, NUL/control characters, empty/dot/dot-dot path segments, and paths that escape the package root.
- Reject symbolic links and other non-regular filesystem entry types represented in ZIP metadata.
- Detect duplicate paths after normalisation and case-folding so packages behave consistently across Windows and Linux.
- Require exactly one root `manifest.json`; parse it through the Slice 01 parser/validator.
- Enforce explicit limits for archive file count, per-file uncompressed size, total uncompressed size, manifest size, and compression ratio to reduce archive-bomb/resource-exhaustion risk.
- Stream or bounded-read member data; do not extract the archive to a temporary directory merely to inspect it.
- Validate CRC/data integrity for every member before reporting the package as valid.
- Return a structured inspection result containing the validated manifest and a deterministic inventory (relative path, uncompressed size, and any safe metadata needed by later installation). Do not expose archive-controlled paths as trusted filesystem paths.
- Never import or execute package contents.

**Initial limits (centralized in `vramd/plugins/package.py`):** 256 archive entries (including explicit directories), 64 MiB compressed archive size, 16 MiB per regular file, 64 MiB total uncompressed data, the Slice 01 manifest limit (256 KiB), compression ratio no greater than 100:1, 1,024 characters per normalized path, and 255 characters per path segment. Only ZIP_STORED and ZIP_DEFLATED are supported initially. These are conservative first-release defaults, not user-configurable settings; tests must cover each boundary. A non-empty member with zero compressed size is invalid. Do not silently truncate or skip suspicious members.

**Path policy:** ZIP paths must use `/` separators and be relative. Reject backslashes, leading `/` (including UNC-style paths), empty, `.` or `..` segments, control characters, Windows-invalid characters, drive/ADS syntax, reserved Windows device names, segments ending in dot/space, and overlong paths/segments. Normalize accepted names to Unicode NFC before inventory and duplicate detection. Duplicate detection must compare normalized paths using Unicode `casefold()` so case- and normalization-equivalent names are rejected. Explicit directory entries may have one trailing `/`; regular files may not. Empty directories are not included in the returned file inventory.

## 5. Installation boundary (explicitly out of scope)

Slice 02 does not:

- Copy or extract files into the managed plugin directory.
- Create or update catalog records.
- Enable plugins or components.
- Request or store credentials.
- Apply sandbox overrides or permission grants.
- Launch plugin processes or execute package code.
- Implement updates, uninstall, retained-data choices, or rollback.

The inspector's output should be suitable for a later installer to consume, but the installer must independently enforce safe destination handling and atomic installation.

## 6. Proposed module/API shape

Keep the implementation small and independent of the current placeholder catalog:

- New package-inspection module under `vramd/plugins/` (candidate: `package.py`).
- A focused exception/result contract for invalid packages, separate from manifest validation errors while retaining the underlying manifest issue details.
- A public inspection function accepting a filesystem path or a seekable binary stream, with a clear ownership rule for stream lifetime.
- Reuse `parse_manifest`; do not duplicate manifest validation logic.
- Do not add a third-party dependency unless the standard library cannot safely satisfy the required archive checks.

### 6.1 Step 1 contract (agreed)

The first implementation step defines the following public contract before archive parsing is added:

- `PackageInspectionError`: a package-level exception with a stable machine-readable `code`, human-readable message, optional offending `member`, and optional underlying manifest issues. Manifest validation remains owned by `ManifestValidationError`; the package layer wraps it without flattening away its issues.
- `PackageFile`: an immutable inventory entry containing a normalized archive-relative POSIX path, uncompressed byte size, and CRC-32 value. It is descriptive metadata, never a trusted destination path.
- `PackageInspectionResult`: an immutable result containing the validated manifest dictionary and a deterministic tuple of `PackageFile` entries sorted by normalized path. The manifest is the normalized copy returned by `parse_manifest`.
- Public function: `inspect_package(source)`, where source is a filesystem path (`str`/`PathLike`) or a seekable, readable binary stream.
- A path is opened read-only and closed by the function. A caller-provided stream remains open; inspection starts at offset zero and restores the stream's original position before returning or raising. Non-seekable or non-binary streams are rejected with a stable package error.
- The package module exports these public names from `vramd.plugins`. The contract types are implemented; archive parsing and filesystem extraction remain out of scope.

Exact internal helpers and error-code enumeration will be settled alongside the first parser implementation, without changing the public result shape unless a concrete safety issue requires it.

## 6.2 Step 1 completion

- ZIP-based `.bvrplugin` format confirmed by the user on 2026-12-14.
- Public inspection API and immutable result/inventory contract documented.
- No Python implementation or tests added in this step.

## 6.3 Step 2 completion

- Added `vramd/plugins/package.py` with `PackageInspectionError`, `PackageFile`, and `PackageInspectionResult`.
- Exported the three public contract types from `vramd.plugins`.
- Error instances retain a stable code, optional member name, and structured manifest issues.
- Inventory entries and inspection result use frozen, slotted dataclasses.
- No ZIP parsing, source handling, extraction, or execution was added.
- Tests were not added in this contract-only step.

## 6.4 Step 3 completion

- Added the private `_open_package_source` context manager in `vramd/plugins/package.py`.
- Filesystem paths are opened in binary read-only mode and closed by the helper.
- Caller-provided streams must be readable, seekable, and binary; the helper seeks to offset zero and restores the original position.
- Caller-provided streams remain open. Errors from the consumer are not reclassified as source-open errors.
- No ZIP parsing, extraction, manifest reading, or public `inspect_package` function has been added yet.
- No tests were added in this small input-handling step; it is ready for focused tests alongside the public inspection function.

## 6.5 Step 4 completion

- Centralized initial archive limits in `vramd/plugins/package.py`: 256 entries (including directory entries), 16 MiB per file, 64 MiB total uncompressed data, 256 KiB manifest (reusing `MAX_MANIFEST_BYTES` from Slice 01), and a maximum 100:1 compression ratio.
- Limited initial compression support to ZIP_STORED and ZIP_DEFLATED.
- Defined portable member-path limits: 1,024 characters overall and 255 characters per segment.
- Added the pure `_normalize_member_path` helper. It rejects absolute/backslash paths, control characters, empty/dot/dot-dot segments, Windows-invalid characters and reserved device names, trailing dot/space, and overlong names. It normalizes accepted names to Unicode NFC. Directory entries may have one trailing slash; regular files may not.
- Duplicate detection is to use the normalized path's Unicode `casefold()` form during archive inspection.
- No ZIP archive is opened or parsed in this step. No tests were added or run.
## 6.6 Step 5 completion

- Added `_validate_zip_directory(stream)` to open ZIP archives in read-only mode and inspect central-directory metadata without reading member payloads or extracting files.
- Rejects invalid ZIP archives, archives over the compressed-size limit, excessive entry counts, encrypted entries, unsupported compression methods, invalid sizes, symlinks/special file types, and inconsistent directory metadata.
- Applies normalized portable path validation and case-folded duplicate detection across both files and explicit directories.
- Enforces per-file, total uncompressed, manifest-size, and compression-ratio limits from central-directory metadata.
- Requires exactly one regular file named `manifest.json` at the archive root.
- Rejects file/directory prefix conflicts that cannot be represented consistently on common filesystems.
- Added a separate 64 MiB compressed archive-size limit.
- This step does not read or CRC-check payload data, parse the manifest, construct the final inventory, or expose a public `inspect_package` function. Those belong to the next step.
- No tests were added or run in this implementation step.
## 6.7 Step 6 completion

- Added `_read_and_validate_members()` to read every regular archive member in bounded 64 KiB chunks without extracting it.
- Every regular member is read to EOF. Python's ZIP reader verifies the member CRC; read/decompression/CRC failures are wrapped as `PackageInspectionError` with the offending member.
- Actual expanded byte counts are checked against the central-directory declarations.
- The root `manifest.json` bytes are retained only within the manifest size limit and passed to the existing Slice 01 `parse_manifest()` function.
- Manifest validation failures are wrapped as `PackageInspectionError(code='manifest_invalid')` while retaining the original structured `ManifestIssue` values.
- Added public `inspect_package(source)`, which combines source handling, central-directory checks, payload/CRC validation, manifest validation, and deterministic inventory construction.
- Inventory includes regular files only and is sorted by normalized path. Each entry retains normalized path, uncompressed size and CRC-32.
- Exported `inspect_package` from `vramd.plugins`.
- Inspection remains read-only and non-extracting. It does not import, execute, install, or activate package contents.
- No focused tests were added or run in this implementation step; test coverage is the next step.
## 7. Test plan

- Valid minimal package and valid package with nested payload files.
- Manifest missing, malformed, invalid, oversized, or not at archive root.
- Duplicate root manifest and duplicate archive member names.
- Invalid ZIP, encrypted entries, unsupported compression, corrupt CRC/member data.
- Absolute, traversal, drive, UNC, backslash, NUL/control, and platform-ambiguous paths.
- Symlink and non-regular entries.
- Duplicate normalised/case-folded paths.
- File-count, per-file, total-size, manifest-size, and compression-ratio limits, including exact boundary cases.
- Source package remains byte-for-byte unchanged after inspection.
- Inspection does not extract files or execute/import payloads.
- Deterministic inventory ordering and stable structured errors.
- Existing Slice 01 manifest and catalog tests remain green.

## 7.1 Step 7 implementation

- Added `tests/test_plugin_package.py` with focused coverage for valid path/stream inspection, deterministic inventory, stream ownership and position restoration, invalid ZIP data, missing/root-only manifest rules, structured manifest errors, unsafe and normalized duplicate paths, file/directory conflicts, oversized members/manifests, CRC corruption, and source immutability.
- Tests are committed but have not yet been run in the user's local environment. The oversized-member test patches central-directory metadata so the limit can be checked without constructing a large payload.
- This step adds tests only; no production implementation changes were made.

## 8. Completion checklist

- [x] Confirm ZIP-based package format and `.bvrplugin` extension.
- [x] Define inspection result/error contract and public API shape.
- [x] Confirm archive member/path policy and resource limits.
- [x] Implement safe package inspection without extraction.
- [x] Reuse Slice 01 manifest parser and validator.
- [x] Add focused package-inspection tests.
- [ ] Run package, manifest and catalog test suites.
- [ ] Review the result against the master P6 design and reconcile completed work.

## 9. Deferred decisions

- Package signing, trust provenance, and signature verification.
- Online catalog/distribution and download integrity metadata.
- Runtime entrypoint/protocol and process launch contract.
- Managed-directory layout and atomic installation transaction.
- Update compatibility and migration behavior.
- Whether package payload files require a manifest-declared inventory/hash list.
- Whether a future package version needs compression/encryption alternatives.

## 10. Changelog

- 2026-12-14: Created after Slice 01 passed final user-run validation (44 tests). Proposed ZIP-based `.bvrplugin` container and non-extracting safe inspection as the next narrow implementation slice. No package installation or execution is included.
- 2026-12-14: User confirmed ZIP-based `.bvrplugin`. Step 1 completed as a documentation-only contract definition for `inspect_package`, immutable result/inventory types, and structured package errors. Parser implementation is deferred to the next step.
- 2026-12-14: Step 2 implemented the package error/result/inventory data structures in `vramd/plugins/package.py` and exported them from the package. ZIP parsing remains deferred.
- 2026-12-14: Step 3 added read-only path opening and caller-owned binary stream validation/position preservation via a private context manager. ZIP parsing remains deferred.
- 2026-12-14: Step 4 centralized initial ZIP safety limits and compression policy, and added pure portable path normalization/validation. Archive parsing remains deferred.
- 2026-12-14: Step 5 added read-only ZIP central-directory inspection and metadata safety checks. Member payload reads, CRC validation and manifest parsing remain deferred.
- 2026-12-15: Step 6 implemented bounded member reads, CRC/data-integrity verification, Slice 01 manifest parsing, deterministic inventory creation, and the public `inspect_package` API. Focused tests remained pending.\n- 2026-12-15: Step 7 added `tests/test_plugin_package.py` covering valid inspection, source ownership, malformed archives/manifests, unsafe paths, duplicates, size limits, CRC corruption, and source immutability. User-run test validation remains pending.
