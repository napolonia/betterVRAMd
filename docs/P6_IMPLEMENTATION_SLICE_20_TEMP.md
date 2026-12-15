# betterVRAMd P6 Implementation Slice 20: Sandbox Policy Model

**Status:** Complete and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 19, Private Credential Delivery Channel  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## 1. Goal

Turn the agreed sandbox defaults and per-plugin override model into an explicit, immutable application-owned policy object, resolve effective policy deterministically, and make the process host pass that policy to the trusted launcher. This slice does not claim to enforce the policy at the OS boundary.

## 2. Policy model

- `FilesystemGrant` binds one absolute path root to `denied`, `read_only`, or `read_write` access. Relative paths, parent traversal, duplicate or overlapping normalized roots, and invalid access values are rejected.
- `SandboxPolicy` is the complete effective policy for one plugin process:
  - filesystem grants;
  - network access;
  - process execution;
  - explicit environment-variable allowlist;
  - system-information access;
  - device/hardware access;
  - clipboard access;
  - desktop automation;
  - resource limits (memory, process count, open files, CPU time).
- Default policy denies network, process execution, environment variables, system information, device access, clipboard, and desktop automation. The package is read-only, plugin data and the plugin's private workspace are read/write. Application workspace access is not granted by default; a component needing it must receive an explicit separate grant.
- Resource limits are represented explicitly but remain unset until platform-specific limits and defaults are agreed and enforceable.
- `SandboxPolicyOverrides` uses `None` to inherit the current global value. Explicit false/empty values are preserved and can narrow or replace inherited access.
- `resolve_sandbox_policy` produces one complete immutable effective policy. Removing an override is represented by `None`, so it inherits future global-default changes.

## 3. Host integration

- `PluginProcessHost` accepts a resolved `SandboxPolicy`; absent configuration defaults to an all-denied policy.
- `SandboxedPluginLauncher.launch(plugin_id, policy)` now receives the exact effective policy and is contractually responsible for enforcing every grant and restriction before process creation.
- Invalid/unresolved policy objects are rejected before launch.
- No concrete launcher is introduced; the existing no-unsandboxed-fallback rule remains.

## 4. Security boundaries and exclusions

- This is a policy model and launcher contract, not OS enforcement.
- No plugin process is launched by this slice.
- No policy persistence/API/UI is added yet.
- No filesystem path is opened, canonicalized, or mounted by the policy model. A real launcher must resolve paths safely, reject symlink/reparse-point escapes, enforce read/write modes, and ensure the plugin cannot mutate its installed package.
- Network isolation, process creation denial, environment sanitization, system/device access restrictions, clipboard/desktop denial, and resource limits must all be enforced by OS controls. Merely receiving this policy object is not proof of enforcement.
- A production launcher must fail closed if the current OS/runtime cannot enforce any requested policy. It must not silently drop unsupported controls.
- Manifest v1 still has no runtime-entrypoint declaration. A launcher must not guess an executable or import an entrypoint from package contents. Runtime-entrypoint design and platform launch enforcement remain future work.
- Credentials remain inaccessible except through the separate trusted credential service/channel. A plugin never receives native credential-store access.

## 5. Implementation

- `vramd/plugins/sandbox_policy.py`: immutable policy, path grants, optional resource limits, per-plugin overrides, baseline defaults, deterministic resolver.
- `vramd/plugins/host.py`: passes effective policy into the sandbox launcher contract; defaults to a deny-all policy.
- `vramd/plugins/__init__.py`: exports policy types and resolver.
- `tests/test_plugin_sandbox_policy.py`: policy defaults, override inheritance/reset, path validation, type checks, and resource-limit validation.
- `tests/test_plugin_host.py`: policy injection and rejection of invalid policy values.

## 6. Focused validation

```bash
.venv/bin/python -m pytest tests/test_plugin_sandbox_policy.py tests/test_plugin_host.py -q
```

## 7. Checklist

- [x] Define immutable sandbox policy categories.
- [x] Define restrictive default policy and filesystem scopes.
- [x] Define global-default/per-plugin-override resolution semantics.
- [x] Pass resolved policy through the plugin host to the launcher contract.
- [x] Reject invalid policy objects before launch.
- [x] Add focused tests.
- [x] User-run focused validation: `.venv/bin/python -m pytest tests/test_plugin_sandbox_policy.py tests/test_plugin_host.py -q` — **39 passed in 0.25s**.
- [x] Reconcile policy model and launcher contract with the master design.
- [ ] Implement persistence for global defaults and per-plugin overrides.
- [ ] Implement actual OS enforcement and a production launcher in a later slice.

## 8. Changelog

- 2026-12-15: Added immutable sandbox policy model, restrictive defaults, override resolution, and host-to-launcher policy handoff. OS enforcement remains explicitly unavailable.
