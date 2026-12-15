# betterVRAMd P6 Implementation Slice 06 — Plugin Configuration Storage

**Status:** Complete and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** `docs/P6_IMPLEMENTATION_SLICE_05_TEMP.md` (complete and reconciled)  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> This slice adds persistence for ordinary, non-secret plugin configuration only. It does not add plugin execution, activation, credentials, or UI.

## 1. Purpose

Give each installed plugin a durable, isolated place for ordinary configuration values, separate from its immutable installed package, the application configuration, and any future credential store.

The storage boundary must be established before plugins can execute or receive credentials. Configuration data is user/application state, not trusted plugin code or authority.

## 2. Scope

### Included

- A per-plugin configuration store keyed by the validated installed plugin ID.
- Cross-platform default storage location under the user's application configuration directory.
- Strict bounded JSON persistence with duplicate-key and non-finite-number rejection.
- Atomic writes, safe directory/file checks, and private permissions where supported.
- Read, replace, and clear operations for one registered plugin.
- API endpoints for reading and updating ordinary plugin configuration.
- Clear separation between ordinary configuration and credentials.
- Tests for isolation, invalid input, path safety, atomic-write failure, missing/unregistered plugins, and API behavior.

### Explicitly excluded

- Credential storage or retrieval. Credentials must never be written to these configuration files.
- Native Windows/Linux secure-store integration. This is a separate slice.
- Plugin-defined configuration schemas, UI forms, defaults, migrations, or runtime validation.
- Plugin update/upgrade and version migration.
- Enable/disable, plugin process lifecycle, component execution, sandboxing, permissions, and Toolbox UI.
- Automatic deletion of configuration during package uninstall.

## 3. Storage contract

- Store ordinary configuration separately from the installed package and installed-plugin registry.
- Linux default root: `$XDG_CONFIG_HOME/bettervramd/plugin-config/`, falling back to `~/.config/bettervramd/plugin-config/`.
- Windows default root: `%APPDATA%/betterVRAMd/plugin-config/`, falling back to `~/AppData/Roaming/betterVRAMd/plugin-config/`.
- Each plugin has one file: `<config-root>/<plugin-id>/config.json`.
- Only validated plugin IDs may select a directory. No manifest-provided path is accepted.
- The file stores a JSON object of ordinary, non-secret settings. It does not store plugin metadata, installation state, permissions, runtime status, credentials, or secret references.
- Use explicit size and nesting limits. Reject duplicate JSON keys, NaN/Infinity, unsupported JSON values, and malformed top-level data.
- Writes use a private temporary file in the same directory, flush/fsync, and atomic replacement. Never follow symlink/reparse-point config directories or files.
- On POSIX, config directories are private (0700) and files are private (0600), where supported.
- A missing configuration file reads as an empty object. A corrupt or unsafe file is an explicit error; do not silently reset it.
- Configuration is preserved when a plugin package is uninstalled. This slice does not add a cleanup option or remove retained data.

## 4. API contract

Proposed minimal routes:

- `GET /v1/plugins/{plugin_id}/config`: return the plugin's ordinary configuration object.
- `PUT /v1/plugins/{plugin_id}/config`: replace the complete ordinary configuration object.

Both routes require the plugin to be registered as installed. They must not accept credential values or perform plugin-defined execution/validation.

The API must use bounded JSON request bodies and return clear errors for unknown plugins, invalid IDs, invalid JSON, oversized configuration, and unsafe/corrupt storage.

No PATCH/merge semantics in this slice. Full replacement avoids ambiguous partial-update behavior until a plugin configuration schema exists.

## 5. Credential boundary

Credentials are explicitly out of scope for this store.

- This store has no credential-specific field, operation, or secure-store fallback.
- The generic JSON object cannot reliably identify arbitrary secret material. Therefore the API contract requires callers to submit ordinary non-secret settings only. The store does not claim to detect or sanitize secrets embedded in arbitrary values.
- A future secure credential service will expose opaque secret references to ordinary configuration while keeping secret material in the native secure store.
- A future credential service will expose opaque secret references to ordinary configuration while keeping secret material in the native secure store.
- If a future secure store is unavailable, credential operations must fail closed rather than fall back to ordinary files.
- Credential retention/deletion on plugin uninstall remains a separate explicit user choice, as already agreed in the master design.

## 6. Registry and uninstall interaction

- Configuration is associated with plugin ID, not package directory or package version.
- Package installation does not create configuration unless a later UI/setup flow explicitly saves it.
- Package updates, when implemented, must preserve configuration by plugin ID.
- Uninstall continues to remove only the installed package and registry record. It leaves configuration untouched.
- Orphan configuration directories are not automatically deleted or adopted.
- This slice does not add a configuration deletion operation.

## 7. Security and failure behavior

- Configuration files are untrusted data and must never be imported, evaluated, or executed.
- Validate plugin registration before read/write/clear operations.
- Validate config root, per-plugin directory, and target file using lstat/no-follow semantics where available.
- Reject symlink/reparse points and non-regular files.
- Bound reads before parsing and bound serialized writes before touching the destination.
- A failed write must leave the previous configuration intact.
- Do not silently overwrite corrupt or unsafe existing configuration.
- No plugin code is imported, activated, launched, or executed.

## 8. Implementation checklist

1. [x] Confirm the storage/API contract and non-secret boundary.
2. [x] Implement the per-plugin configuration store and default paths.
3. [x] Add strict JSON validation, atomic writes, and path/permission protections.
4. [x] Add GET/PUT plugin configuration API routes.
5. [x] Add focused store and API tests.
6. [x] User runs focused validation.
7. [x] Reconcile the completed slice with the master design.

## 9. Acceptance criteria

- [x] Each registered plugin has isolated ordinary configuration.
- [x] One plugin cannot read or overwrite another plugin's configuration through the API.
- [x] Configuration is stored outside the installed package and registry.
- [x] Corrupt/unsafe files are reported, not silently reset.
- [x] Failed writes preserve the previous file.
- [x] No credential-specific fields, operations, or plaintext credential fallback are exposed. The generic JSON contract cannot reliably classify arbitrary values as secrets, so callers must not submit credential material.
- [x] Uninstall leaves configuration untouched.
- [x] No plugin code is imported, activated, launched, or executed.
- [x] Focused user-run tests pass.

## 10. Deferred decisions

- Declarative plugin configuration schemas and field types.
- Whether configuration schemas belong in a future manifest version or a separate plugin metadata contract.
- Default values, required fields, validation, and migration between plugin versions.
- Native credential-store implementation and opaque secret-reference lifecycle.
- User-facing retain/delete configuration and credential choices during uninstall.
- UI for editing plugin configuration.

## 11. Implementation notes

- Added `vramd/plugins/configuration.py` with `PluginConfigStore`, `PluginConfigError`, and `default_plugin_config_root()`.
- Configuration is stored at `<config-root>/<plugin-id>/config.json`; the plugin ID must be valid and currently registered.
- Missing configuration reads as an empty object without creating files. Writes create private directories and use a same-directory temporary file plus atomic replacement.
- JSON parsing rejects duplicate keys, NaN/Infinity, malformed/non-object values, excessive nesting, and files over 256 KiB. Existing corrupt/unsafe files cannot be overwritten by an ordinary PUT.
- The API now exposes `GET /v1/plugins/{plugin_id}/config` and `PUT /v1/plugins/{plugin_id}/config`. PUT replaces the complete object; an empty object clears ordinary settings.
- No credential fields, secure-store calls, plugin-defined schemas, plugin code execution, or configuration deletion during uninstall were added.
- Added `tests/test_plugin_configuration.py` and focused API coverage in `tests/test_api_server.py`.

## 12. Changelog

- 2026-12-15: Proposed as the next narrow persistence slice after package installation and uninstallation. Scope is limited to ordinary non-secret configuration storage; credentials and runtime remain separate.
- 2026-12-15: Implemented configuration storage and GET/PUT API routes with focused store/API tests.
- 2026-12-15: User validation passed: 16 configuration-store tests and 6 focused plugin API tests.
