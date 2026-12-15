# betterVRAMd P6 Implementation Slice 17: Integration Configuration Schema Versioning and Migration

**Status:** Complete and user-validated  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 16, Schema-Aware Integration Configuration  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

## 1. Goal

Make Integration configuration schema changes explicit and non-destructive. A configuration that was saved against an older schema must not silently become current merely because it happens to pass the new validator.

## 2. Contract

- Each schema-backed Integration instance stores a SHA-256 fingerprint of the exact normalized JSON Schema used when its configuration was last explicitly saved or migrated.
- The fingerprint is deterministic: canonical JSON with sorted object keys, compact separators, UTF-8 encoding.
- Reading configuration never updates the fingerprint or rewrites stored data.
- A missing or mismatched fingerprint means migration is required, even if the old values happen to satisfy the new schema.
- Migration-required configurations are invalid for selection and resolve as unavailable with `configuration_migration_required`.
- A schema change that leaves values invalid is also migration-required; original configuration remains untouched.
- Migration is an explicit store operation and is blocked while an active operation holds the Integration instance. It may apply current schema defaults to a copy of the existing values, or accept a caller-supplied replacement configuration. The final result must pass the current schema and existing secret-key checks before it is atomically persisted.
- A failed migration leaves the previous stored configuration and fingerprint untouched.
- Schema-less Integrations retain the existing behavior and store no schema fingerprint.
- Existing pre-Slice-17 records remain readable. Schema-backed records without fingerprints are treated as requiring explicit migration rather than being silently adopted.

## 3. Implementation

- `vramd/plugins/integration_config.py`: persist and validate schema fingerprints; expose `IntegrationConfigStore.migrate_instance`; block stale configurations from selection.
- `tests/test_plugin_integration_config.py`: cover schema drift even when values remain valid, default-assisted explicit migration, caller-supplied replacement for incompatible old values, and non-destructive reads.

## 4. Explicitly excluded

- Executable plugin-provided migration code.
- Declarative multi-step migration languages or arbitrary transformation scripts.
- Automatic migration during load, selection, plugin update, or startup.
- Configuration UI/API and user prompts.
- Credential migration or secret delivery.

## 5. Validation

```bash
.venv/bin/python -m pytest tests/test_plugin_integration_config.py tests/test_plugin_config_schema.py tests/test_plugin_components.py -q
```

## 6. Checklist

- [x] Add deterministic schema fingerprints to schema-backed instance records.
- [x] Detect changed and legacy-unversioned configurations without rewriting them.
- [x] Block migration-required configurations from new and existing selections.
- [x] Add an explicit, atomic migration operation.
- [x] Support default-assisted migration and caller-supplied replacement values.
- [x] Prevent migration while active operations hold the instance.
- [x] User-run focused validation.
- [x] Reconcile implementation with the master design.

## 7. Changelog

- 2026-12-15: Implemented explicit schema fingerprinting and migration service.
- 2026-12-15: User-run focused validation passed: **55 passed in 0.31s**.
