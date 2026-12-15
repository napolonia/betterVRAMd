# betterVRAMd P6 Implementation Slice 21: Plugin Runtime Entrypoint Contract

**Status:** Complete and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 20, Sandbox Policy Model  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## 1. Goal

Define exactly how an executable plugin declares its runtime entrypoint, verify that declaration against package contents, and resolve an application-controlled launch specification without executing plugin code.

## 2. Manifest contract

Manifest v1 accepts an optional top-level `runtime` object:

```json
{
  "runtime": {
    "kind": "python",
    "entrypoint": "src/main.py"
  }
}
```

- `kind` is currently exactly `python`.
- `entrypoint` is a package-relative POSIX path to a Python `.py` file.
- Path segments are restricted to ASCII letters, digits, underscore and hyphen; absolute paths, empty segments, dot/parent traversal, backslashes, alternate extensions, and unknown runtime fields are rejected.
- The runtime declaration cannot choose an interpreter, command-line arguments, working directory, environment, or OS capabilities.
- Runtime is optional so declarative-only plugins (for example, metadata-only Integration definitions) remain valid. A plugin without runtime cannot be started as a process.
- The manifest remains declarative metadata. Validation does not import or execute the entrypoint.

## 3. Package inspection

- Package inspection verifies the declared entrypoint exists as a regular file in the ZIP inventory.
- Missing and empty entrypoints are rejected with stable package error codes.
- Existing archive path validation rejects symlinks, non-regular entries, traversal, duplicate normalized paths, and file/directory conflicts.
- Inspection remains read-only and non-executing.

## 4. Runtime resolution

- `vramd/plugins/runtime.py` provides `resolve_plugin_launch_spec`.
- The application supplies an absolute trusted Python interpreter path. The package cannot choose the interpreter or add arguments.
- The installed package root must be an absolute real directory, not a symlink.
- Every entrypoint path component is checked with `lstat`; symlink components, non-directory parents, missing files, and non-regular final entries are rejected.
- The resolved command is the application interpreter with `-I -B` followed by the resolved script path. The working directory is the installed package root.
- The resolver returns immutable data only. It never creates a process, imports the plugin, or performs a handshake.

## 5. Security boundaries and exclusions

- A launch specification is not a sandbox and does not authorize process creation.
- The future production launcher must independently enforce the Slice 20 policy before process creation, including read-only package access and filesystem/network/process restrictions.
- The launcher must protect the checked installation tree against replacement between resolution and process start (for example, through trusted staging/ownership and OS-enforced read-only access). Path checks alone are not a defense against concurrent filesystem mutation.
- No interpreter auto-discovery, plugin-provided executable, arbitrary command, extra arguments, dynamic library loading configuration, or plugin-selected environment is supported.
- No actual process launch is added. No Windows/Linux sandbox backend is added.
- Additional runtimes (for example, Node) require a separately designed and reviewed runtime contract; unknown kinds are rejected.

## 6. Implementation

- `vramd/plugins/validation.py`: optional strict Python runtime declaration.
- `vramd/plugins/package.py`: package inventory cross-check and missing/empty entrypoint errors.
- `vramd/plugins/runtime.py`: immutable application-controlled launch specification and safe installed-path resolution.
- `vramd/plugins/__init__.py`: public exports.
- Tests: `tests/test_plugin_manifest.py`, `tests/test_plugin_package.py`, `tests/test_plugin_runtime.py`.

## 7. Focused validation

```bash
.venv/bin/python -m pytest tests/test_plugin_manifest.py tests/test_plugin_package.py tests/test_plugin_runtime.py -q
```

## 8. Checklist

- [x] Define an optional, strict Python runtime declaration.
- [x] Prevent package metadata from selecting interpreter, arguments, or environment.
- [x] Verify the entrypoint is present and non-empty during package inspection.
- [x] Resolve only safe regular files beneath the installed package root.
- [x] Add focused tests for manifest, package inventory, and path resolution.
- [x] User-run focused validation: `.venv/bin/python -m pytest tests/test_plugin_manifest.py tests/test_plugin_package.py tests/test_plugin_runtime.py -q` — **84 passed in 0.32s**.
- [x] Reconcile the runtime contract with the master design.
- [ ] Connect the launch specification to a real sandbox-enforcing OS launcher in a later slice.

## 9. Changelog

- 2026-12-15: Added optional Python runtime declaration, package inventory checks, and safe launch-spec resolution. No plugin code is executed.
