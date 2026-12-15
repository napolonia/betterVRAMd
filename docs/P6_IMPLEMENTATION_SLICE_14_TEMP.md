# betterVRAMd P6 Implementation Slice 14: Persistent Integration Configuration

**Status:** Complete; user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 13, Integration Instances and Selection  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> Scope boundary: this slice persists Integration instance metadata, non-secret configuration, global Tool-to-Integration defaults, and per-chat selection overrides. It does not create external connections, expose configuration through the API/UI, interpret plugin-defined configuration schemas, or execute plugin code.

## 1. Purpose

Make the Slice 13 Integration instance and selection model durable across application restarts. Keep global defaults independent from per-chat overrides, and ensure normal configuration files never become a credential store.

## 2. Included

- Application-owned `integrations.json`, separate from plugin packages and per-plugin ordinary configuration.
- Schema version 1, bounded to 1 MiB and 256 instances.
- Strict JSON parsing: duplicate object keys and non-standard numeric constants are rejected.
- Atomic writes, fsync, private POSIX directory/file permissions, and symlink/special-file rejection.
- Stable Integration instance identity remains `(plugin_id, component_id, instance_id)`.
- Multiple instances of one Integration component, with Integration type, enabled state, and JSON-compatible non-secret configuration.
- Instance writes and reads are checked against the current enabled, dependency-ready component catalog.
- Global Tool-to-Integration instance selection.
- Chat-specific selection overrides, keyed by chat ID and Tool/Integration component pair.
- Chat overrides take precedence during resolution and clearing an override reveals the global default again.
- Removing an instance also removes global/chat selections that refer to it.
- Removal is coordinated atomically with the Slice 13 usage tracker so a new operation cannot acquire a lease between the in-use check and the removal transaction. Removed references are retired until the same instance identity is explicitly re-created.
- Secret-like configuration keys are rejected. Credential references may be stored, but secret values remain exclusively in the native `PluginCredentialStore`.

## 3. Excluded

- Plugin-defined configuration schemas, defaults, validation rules, UI forms, and migrations.
- Field-level configuration inheritance/merge. This slice persists global instance configuration and chat-specific instance selection; per-chat configuration-value overlays remain separate future work.
- Credential UI, secure-store reference lifecycle, and delivery of credentials to Integrations.
- API endpoints and Toolbox UI.
- Integration connection startup, health, pooling, reconnect, shutdown, or MCP/HTTP adapters.
- Tool invocation, approvals, sandbox enforcement, and plugin process launch.

## 4. Persistence contract

The store is application-owned and contains three collections:

- `instances`: component/instance identity, Integration type, enabled flag, and non-secret JSON configuration.
- `global_selections`: one optional default instance for a Tool's exact declared Integration dependency.
- `chat_overrides`: optional per-chat selection for the same Tool/Integration pair.

All stored selections are validated against the instance inventory and component dependency graph when written/resolved. An invalid or disabled selected instance fails closed. Removing an instance prunes selections referencing it; subsequent resolution falls back to the remaining global/automatic rules, not to a guessed instance.

## 5. Security and lifecycle notes

- The store is not a credential store. Common secret-bearing keys such as password, secret, token, API key, authorization, and client secret are rejected, including nested configuration objects. Plugin-defined schemas and a stronger typed credential-field declaration are future work.
- Opaque credential references are allowed as ordinary configuration values; the referenced secret remains in the OS secure store.
- The usage tracker serializes lease acquisition against instance removal. A future connection manager must acquire/release leases around every operation exit path.
- The store validates component readiness using the catalog supplied by its caller. The application service/API layer must build that catalog from current installed-plugin discovery and persisted global enablement.

## 6. Implementation checklist

- [x] Add application-owned persistent Integration configuration store.
- [x] Persist Integration instances and non-secret configuration.
- [x] Persist global Tool-to-Integration defaults.
- [x] Persist chat-specific selection overrides and precedence.
- [x] Validate persisted JSON structure, size, duplicate keys, instance identities, and selection references.
- [x] Make instance removal atomic with respect to active-use lease acquisition and retire removed references.
- [x] Export the public store contracts through `vramd.plugins`.
- [x] User-run focused validation: `tests/test_plugin_integration_config.py` — **20 passed in 0.11s**.
- [x] Reconcile the implementation contract with the master design.

## 7. Validation

Run:

```bash
.venv/bin/python -m pytest tests/test_plugin_integration_config.py -q
```

The focused suite covers persistence/reload, instance replacement, secret-key rejection, global/chat selection behavior, invalid selections, readiness checks, cleanup of references, active-use removal blocking, corrupt/duplicate JSON, atomic-write failure, private permissions, and symlink rejection.

## 8. Changelog

- 2026-12-15: Added persistent Integration instances, non-secret configuration, and global/chat selection storage.
- 2026-12-15: User validation passed: `tests/test_plugin_integration_config.py` — **20 passed in 0.11s**. A redundant `tmp_path` parent-directory creation in one test was removed; production implementation was unchanged.
