# betterVRAMd P6 Implementation Slice 16: Schema-Aware Integration Configuration

**Status:** Complete; user-validated and reconciled  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 15, Integration Configuration Schemas  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> Scope: connect the Slice 15 schema contract to Slice 14's persistent Integration configuration lifecycle. No UI, API, credential delivery, connection adapter, or plugin execution is introduced.

## 1. Contract

- The component catalog now carries the validated Integration `config_schema` from the normalized manifest.
- Creating or updating an Integration instance validates its non-secret configuration against that component's schema before writing.
- Declared defaults are applied explicitly during `put_instance` only. Defaults fill missing object properties recursively through nested object properties, local `$ref` targets, `allOf` branches, and existing array items. Existing values are never overwritten.
- Defaults are copied into a new configuration value; the caller's input is not mutated. The resulting configuration is rechecked against the schema and the existing secret-key boundary before persistence.
- Loading stored instances validates configuration against the current catalog schema without rewriting the store.
- A stored configuration invalidated by a later schema change is returned with `config_valid=False` and path-specific `config_issues`. The original config bytes and values are preserved.
- Schema-invalid instances cannot be newly selected. A previously selected instance that becomes schema-invalid resolves as unavailable with `configuration_invalid`.
- A later `put_instance` can explicitly replace/fix invalid configuration. No automatic migration or repair is attempted.
- Components without `config_schema` retain Slice 14 behavior.
- Credential references remain opaque non-secret values. Schema defaults cannot bypass secret-like key rejection.

## 2. Implementation

- `vramd/plugins/components.py`: exposes Integration `config_schema` on `ComponentRecord`.
- `vramd/plugins/config_schema.py`: adds `apply_integration_config_defaults` as a separate, non-mutating operation; validation itself remains side-effect-free.
- `vramd/plugins/integration_config.py`: validates on write, reports schema validity on load, and blocks invalid configurations from selection.
- `vramd/plugins/__init__.py`: exports `apply_integration_config_defaults`.
- `tests/test_plugin_integration_config.py`: covers persistence defaults, invalid writes, schema drift, non-destructive load, and selection fail-closed behavior.
- `tests/test_plugin_config_schema.py`: covers default application and input immutability.

## 3. Explicitly excluded

- Automatic migration, schema version pinning, or silent repair of existing configurations.
- Per-chat configuration-value overlays.
- Configuration UI/forms and API endpoints.
- Credential field declarations, secret delivery, or secret persistence.
- Integration connection lifecycle, built-in/MCP/direct-API adapters, Tool invocation, or plugin code execution.

## 4. Validation

Run the focused suites:

```bash
.venv/bin/python -m pytest tests/test_plugin_integration_config.py tests/test_plugin_config_schema.py tests/test_plugin_components.py -q
```

## 5. Checklist

- [x] Carry Integration schemas into the component catalog.
- [x] Validate configuration on create/update.
- [x] Apply defaults explicitly and without mutating caller data.
- [x] Validate existing configuration on load without rewriting it.
- [x] Surface schema-drift invalidity and preserve original stored values.
- [x] Prevent schema-invalid configurations from being selected.
- [x] Preserve secret-key and credential-reference boundaries.
- [x] User-run focused validation: 51 passed in 0.38s across the Integration configuration, schema, and component catalog suites.
- [x] Reconcile with the master design.

## 6. Changelog

- 2026-12-15: Connected Integration configuration schemas to persistent configuration lifecycle.
- 2026-12-15: User validation passed: **51 passed in 0.38s**.