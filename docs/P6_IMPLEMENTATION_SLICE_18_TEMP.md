# betterVRAMd P6 Implementation Slice 18: Integration Credential Binding and Resolution

**Status:** Complete and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 17, Integration Configuration Schema Versioning and Migration  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## 1. Goal

Connect plugin-scoped native credentials to persistent Integration instances without placing secret values in ordinary configuration, plugin manifests, or logs.

## 2. Contract

- An Integration instance may bind up to 64 named credential references.
- Binding names are stable lowercase identifiers. Values are opaque `bvr1_` references only.
- Credential references are scoped to the Integration component's owning plugin. A reference owned by another plugin cannot be bound or resolved.
- Secret values remain exclusively in the native `PluginCredentialStore`.
- Binding references are persisted alongside the Integration instance in `integrations.json`; legacy records without bindings remain readable.
- Updating ordinary Integration configuration and explicitly migrating its schema preserve existing credential bindings.
- Removing an Integration instance removes its bindings with the instance record. It does not delete the underlying plugin credential.
- Resolution is permitted only for an enabled Integration with a current, valid configuration schema state.
- Resolution returns a short-lived `ResolvedIntegrationCredentials` bundle. Its representation redacts values; callers access values by name through read-only memoryviews and should use it as a context manager.
- Closing the bundle overwrites its owned mutable buffers and releases the Integration usage lease. Active bundles therefore prevent normal Integration removal.
- A failed partial resolution overwrites already-copied buffers and releases the usage lease.
- Secure-store errors are converted to generic Integration configuration errors at this boundary.

## 3. Implementation

- `vramd/plugins/integration_config.py`: persist and validate per-instance credential bindings; bind/unbind references; resolve them through the native credential store; return a redacted, closeable runtime bundle that holds an active-use lease.
- `vramd/plugins/__init__.py`: export `ResolvedIntegrationCredentials`.
- `tests/test_plugin_integration_config.py`: cover persistence without secret values, ownership rejection, redacted resolution, buffer closure, preservation through ordinary config updates, usage leasing, and failure cleanup.

## 4. Explicitly excluded

- Sending resolved values into a plugin child process. The project still has no concrete sandbox-enforcing process launcher or private credential-delivery transport. Secrets must not be sent through ordinary JSON-RPC payloads, environment variables, command-line arguments, or logs.
- Credential entry/edit UI or API routes.
- Credential field declarations in Integration manifest schemas.
- Automatic credential deletion when an Integration binding or instance is removed.
- Cross-plugin credential sharing. References remain scoped to the owning plugin.
- Credential rotation workflows and per-chat credential overrides.

The runtime bundle is an application-side handoff primitive, not permission for plugin code to access secrets directly. A later slice must define a private, bounded delivery channel within the enforced sandbox boundary before plugin processes can receive credential material.

## 5. Focused validation

```bash
.venv/bin/python -m pytest tests/test_plugin_integration_config.py tests/test_plugin_credentials.py -q
```

## 6. Checklist

- [x] Persist opaque named credential references on Integration instances.
- [x] Preserve bindings through configuration replacement and schema migration.
- [x] Enforce plugin ownership when binding and resolving references.
- [x] Resolve secrets only from the native credential store.
- [x] Redact resolved values from object representations.
- [x] Overwrite owned mutable buffers and release the active-use lease on close.
- [x] Clean up partial resolution failures.
- [x] Add focused tests.
- [x] User-run focused validation.
- [x] Reconcile Slice 18 with the master design.

## 7. Changelog

- 2026-12-15: Implemented persistent Integration credential references and short-lived resolution bundles. User validation: `tests/test_plugin_integration_config.py tests/test_plugin_credentials.py` — **52 passed in 0.45s**. Actual child-process delivery remains blocked on the sandboxed private transport.
