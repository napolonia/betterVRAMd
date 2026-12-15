# P6 Implementation Slice 04 — Installed Plugin Registry and Transactional Installation

**Status:** Complete and validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_03_TEMP.md` (complete and reconciled)  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> This is the working plan for Slice 04. Slice 03's filesystem installer is complete. This slice adds the installed-plugin registry and makes installation plus registration one application-level transaction. It does not implement plugin execution or activation.

## 1. Purpose

Replace the existing declarative placeholder catalog with a registry of actual installed packages, and provide one application-level installation operation that:

1. validates and installs the selected package;
2. registers the committed installation;
3. reports success only when both operations succeed.

If registration fails, the operation must roll back the installation it created. The original package remains untouched.

## 2. Agreed direction

- A user performs one install operation. They should not have to install a directory and then separately register it.
- Installation and registration are one logical transaction.
- If registration fails, the newly installed directory is rolled back. Existing installations and unrelated files must never be removed.
- The package manifest remains the source of truth for plugin identity, version, and component declarations.
- Registry records represent application-managed installation state, not a second editable copy of manifest metadata.
- Installed plugins are not automatically enabled, activated, imported, launched, or executed.
- Package installation remains local-only. Online catalogs and package signing are deferred.

## 3. Proposed registry model

### 3.1 Responsibilities

The registry answers: which plugins does betterVRAMd recognize as installed, and where are their managed installations?

It must not become an authorization database or runtime state manager.

For each registered plugin, persist only installation metadata that cannot safely be inferred from the managed installation directory:

- plugin ID;
- installed package version;
- managed relative installation directory (normally the validated plugin ID);
- installation timestamp;
- registry record/schema version as needed.

Read the installed `manifest.json` through the existing manifest/package validation layer to obtain the current display name, description, publisher, and component declarations. Do not duplicate those fields in the registry as independently editable values.

The registry must not persist plugin-provided permission grants, credentials, runtime status, process identifiers, or component readiness in this slice.

### 3.2 Source of truth and consistency

- The validated installed manifest is authoritative for plugin metadata.
- The registry is authoritative for whether an installation is registered/managed.
- A registry entry whose directory or manifest is missing/invalid is reported as broken/unavailable; listing must not silently delete or repair it.
- An installed directory with no registry entry is an orphan/unregistered installation. It must not be executed or automatically adopted.
- Registry paths are relative to the managed root and must be validated against traversal, absolute paths, links/reparse points, and containment before access.
- Registry listing is deterministic.

### 3.3 Storage

**Accepted storage contract:** keep the registry as an application-owned JSON file in the user's configuration directory, separate from plugin payloads and the managed plugin data directory.

- Linux: `$XDG_CONFIG_HOME/bettervramd/installed_plugins.json`, falling back to `~/.config/bettervramd/installed_plugins.json`.
- Windows: `%APPDATA%/betterVRAMd/installed_plugins.json`, falling back to `~/AppData/Roaming/betterVRAMd/installed_plugins.json`.
- The current placeholder catalog uses `plugins.json`; the new registry uses `installed_plugins.json` so the old descriptor file is never mistaken for installation records.
- No automatic migration or import of placeholder catalog entries. The old file is ignored and may be removed manually later.
- Registry JSON schema version starts at `1`, independently of the plugin manifest version.

**Registry schema:** a top-level object with integer `schema_version: 1` and a `plugins` array. Each record stores only `plugin_id`, `plugin_version`, `install_dir` (a validated relative directory name), and `installed_at` (UTC ISO-8601 timestamp). The directory name must equal the validated plugin ID for this slice. Records are unique by plugin ID and sorted deterministically when written.

## 4. Transactional install-and-register operation

The application-facing operation must own the complete workflow:

1. Obtain user approval in the caller/UI before invoking the operation.
2. Open and inspect the source package using Slice 02 validation.
3. Derive plugin ID/version only from the validated manifest.
4. Reject an already installed or registered plugin ID.
5. Materialize the package using Slice 03's safe staging and commit behavior.
6. Add the registry record using an atomic registry write.
7. Return success only after the registry commit succeeds.

### Registration failure and rollback

- If registration fails after the package directory was committed, remove only the installation directory created by this transaction.
- Verify that the target still identifies as the exact directory created by this transaction before cleanup; do not follow links or remove a replacement path.
- Never remove a pre-existing plugin directory or registry record.
- Preserve the original registration/write error as the primary failure; report rollback failure distinctly and retain enough context for recovery.
- Do not claim transactionality across arbitrary power loss. A process or machine crash can occur between filesystem commit and registry commit.

### Crash recovery

Because the package directory and registry file may be on different filesystems, there is no single portable atomic commit spanning both.

The implementation must therefore make interrupted states detectable:
- installed directory without registry record: orphan installation;
- registry record without valid installation: broken registry entry.

This slice should expose those states through registry inspection. Automatic deletion, adoption, or repair is deferred until an explicit recovery policy is designed.

## 5. Existing placeholder catalog

Current `vramd/plugins/catalog.py` stores manually supplied plugin descriptors and dormant permission grants. It is not an installed-package registry and must not be treated as authoritative runtime state.

- Review current catalog API/tests and replace or reshape them around installed package discovery.
- Do not carry forward `requested_permissions`, `granted_permissions`, or `execution_available` as meaningful authorization/runtime state.
- The current plugin API/UI placeholders are not compatibility constraints.
- Keep unrelated application behavior intact; revise tests that only enforce placeholder catalog behavior.
- Do not implement permission approval, sandboxing, execution, or Toolbox UI here.

## 6. Public API shape (proposed)

A small registry contract should provide:
- list installed plugins with validated manifest metadata and installation status;
- look up one installed plugin by ID;
- register a committed installation;
- remove a registry record only as part of a later uninstall/recovery design (not required unless needed for rollback).

The application-level install operation should combine Slice 03 installation and registry registration. Keep lower-level filesystem materialization private to the application workflow where practical, so callers cannot accidentally report a successful user install without registration.

Stable structured errors should distinguish at least:
- package/manifest invalid;
- plugin already installed/registered;
- managed installation unavailable or unsafe;
- registry unavailable/corrupt;
- registration failed;
- rollback failed;
- registered installation missing/invalid.

Exact names and codes will be finalized with implementation.

## 7. Security and data-integrity requirements

- Continue to treat package contents and registry data as untrusted.
- Revalidate installed manifests when listing/looking up records; do not trust registry-copied metadata.
- Enforce strict registry JSON parsing, duplicate-key rejection, size/depth limits, schema validation, and atomic writes.
- Secure registry file and parent directory permissions where supported.
- Reject symlink/reparse-point registry files, managed roots, installation directories, and manifest paths.
- Do not import or execute plugin payloads.
- Do not let manifest permission declarations grant authority.
- Preserve Slice 03's source immutability, staged writes, CRC verification, collision handling, and cleanup guarantees.

## 8. Implementation and validation steps

1. [x] Confirm registry responsibilities, data model, storage location, and crash-recovery boundary.
2. [x] Review and replace the placeholder `PluginCatalog` API with installed-plugin discovery and transactional installation.
3. [x] Implement strict, atomic installed-registry persistence. Focused user validation: 14 passed.
4. [x] Implement validated discovery/list/lookup of registered installations and report orphan/broken states. Focused user validation: 11 passed.
5. [x] Implement one application-level install-and-register operation with rollback on registration failure. Focused user validation: 29 passed across transaction, discovery, and registry tests.
6. [x] Replace placeholder catalog tests with focused registry, transaction, and installed-plugin API tests.
7. [x] Run focused installer, package, manifest, registry, and relevant API tests. User validation: 94 core tests passed; 3 plugin API tests passed.
8. [x] Reconcile Slice 04 with the master design.

### API migration implementation

The server now uses `PluginRegistry`, `discover_installed_plugins()`, and `install_and_register()`. The previous descriptor catalog is no longer imported or exported, and `vramd/plugins/catalog.py` plus its catalog-only test file have been removed.

Current API surface:

- `GET /v1/plugins`: returns registered installations with validated manifest metadata and status, plus orphan-directory summaries.
- `GET /v1/plugins/{plugin_id}`: returns one registered installation, including broken status when applicable.
- `POST /v1/plugins/install`: accepts a JSON `package_base64` upload, enforces a 16 MiB decoded package limit, writes a private temporary upload, and invokes the transactional install-and-register operation. The temporary upload is removed after the operation.
- Placeholder descriptor creation, enable/permission updates, and plugin deletion routes are no longer supported.
- Listing and installation never import, activate, launch, or execute plugin code.

The upload currently uses Base64 JSON rather than multipart or raw binary. This keeps the API change small and fits the existing bounded JSON request-body path. A more efficient transport can be considered separately if needed.

The existing Tools / Plugins WebUI is still the earlier catalog placeholder and calls the removed descriptor/permission endpoints. It is intentionally not adapted in this slice because Toolbox UI redesign is deferred; the page must be remade before it is treated as a usable installed-plugin manager. The API itself no longer supports those old actions.

Focused API tests were added to `tests/test_api_server.py` for install/register/list/lookup, duplicate and invalid package handling, and rejection of the old placeholder mutation routes. The old `tests/test_plugin_catalog.py` was removed because it tested descriptor/permission semantics that no longer exist. User validation: **3 passed, 173 deselected in 14.62s** (`tests/test_api_server.py -k plugin_api`).

## 9. Acceptance criteria

- [x] A single application-level operation installs and registers a valid package.
- [x] The operation reports success only after both installation and registry persistence succeed.
- [x] A registration failure rolls back only the installation created by that operation.
- [x] Existing plugin installations and registry records are never overwritten.
- [x] Registry metadata is derived from validated installed manifests, not duplicated editable declarations.
- [x] Missing/invalid registered installations and orphan directories are reported without silent mutation.
- [x] Registry data is strictly validated and written atomically.
- [x] No plugin code is imported, launched, activated, or executed.
- [x] Focused user-run tests pass.

## 10. Deferred work

- Plugin enable/disable and component availability.
- Update, uninstall, configuration/credential retention, and recovery/adoption flows.
- Runtime process isolation, sandboxing, lifecycle, and component discovery/dependency resolution.
- Integration/MCP connections and Tool invocation.
- Permission approvals and credential storage.
- Toolbox UI and API integration beyond the minimum needed to expose this slice's application service.
- Online catalog/distribution, signing/provenance, and manifest-declared payload hashes.

## 11. Changelog

- 2026-12-15: Added `install_and_register()` in `vramd/plugins/transaction.py`. It validates package identity before installation, rejects already-registered IDs, installs through the existing safe installer, verifies the committed directory identity, and rolls back only that directory if registry registration fails. It also checks for source identity/version changes between preflight inspection and installation. Focused tests added in `tests/test_plugin_transaction.py`; user validation: 29 passed in 0.45s across `tests/test_plugin_transaction.py`, `tests/test_plugin_discovery.py`, and `tests/test_plugin_registry.py`.
- 2026-12-15: Added read-only discovery in `vramd/plugins/discovery.py`. Registered directories and manifests are checked without following links; manifest identity/version are matched against registry records; missing or invalid installations are reported as broken; unregistered directories are reported as orphans. Staging and installer-lock entries are excluded. Added focused tests in `tests/test_plugin_discovery.py`. User validation: 11 passed in 0.17s (`tests/test_plugin_discovery.py`).\n- 2026-12-15: Added `vramd/plugins/registry.py` with schema-v1 registry records, strict JSON parsing (duplicate keys and non-finite constants rejected), bounded reads, safe registry file checks, atomic writes, private POSIX permissions, deterministic ordering, and register/lookup/list/unregister primitives. Added focused persistence tests in `tests/test_plugin_registry.py`.

- 2026-12-15: User reported `14 passed in 0.58s` for `tests/test_plugin_registry.py`. Registry persistence is validated.\n- 2026-12-15: Created after Slice 03 validation and reconciliation. User agreed that installation and registration should be one user-facing operation, with rollback if registration fails.
- 2026-12-15: Finalized registry storage and schema. The registry uses `installed_plugins.json` in the platform configuration directory, with no migration from the placeholder `plugins.json` catalog.


### Slice 04 validation update

- 2026-12-15: User validated transactional install, discovery, and registry together: **29 passed in 0.45s**. The registry persistence, discovery, and install-and-register checkpoints are validated.

- 2026-12-15: Replaced the placeholder plugin API with installed-package listing/lookup and transactional package installation. Removed the obsolete `PluginCatalog` implementation, exports, and tests. Added API coverage for package installation, listing, lookup, duplicate/invalid uploads, and rejection of placeholder create/enable/delete operations. User validation: 3 passed, 173 deselected in 14.62s.

- 2026-12-15: Post-streaming-interruption audit confirmed no duplicate API test definitions or duplicate catalog-removal changes. The implementation and documentation were checked against the branch tree.

- 2026-12-15: User validated the final Slice 04 test runs: **3 passed, 173 deselected in 14.62s** for the focused API tests, and **94 passed in 1.12s** across manifest, package, installation, registry, discovery, and transaction tests. Slice 04 is complete and reconciled with the master design.
