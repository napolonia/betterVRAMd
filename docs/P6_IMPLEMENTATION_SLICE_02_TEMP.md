# P6 Implementation Slice 02 — Plugin Package Container and Inspection

**Status:** Planning baseline; implementation not started  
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

**Limits:** choose conservative constants appropriate for the first implementation and centralise them so they can be tuned. Tests must cover each boundary. Do not silently truncate or skip suspicious members.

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

Exact public names and result structure may be adjusted to fit repository conventions during implementation.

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

## 8. Completion checklist

- [ ] Confirm package format and extension.
- [ ] Confirm archive member/path policy and resource limits.
- [ ] Implement safe package inspection without extraction.
- [ ] Reuse Slice 01 manifest parser and validator.
- [ ] Add focused package-inspection tests.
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
