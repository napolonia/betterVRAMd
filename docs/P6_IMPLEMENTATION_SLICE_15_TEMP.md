# betterVRAMd P6 Implementation Slice 15: Integration Configuration Schemas

**Status:** Complete; implemented, user-validated, and reconciled  
**Branch:** `vmm-sleep-wake`  
**Predecessor:** Slice 14, Persistent Integration Configuration  
**Master design:** `docs/P6_PLUGIN_SYSTEM_DESIGN_TEMP.md`

> Scope boundary: this slice adds declarative JSON Schema contracts to Integration manifest components and a reusable validator for Integration configuration values. It does not apply defaults, change persistence, build configuration UI, bind credentials, or connect Integrations.

## 1. Purpose

Allow each Integration component to describe the shape and constraints of its non-secret configuration using JSON Schema. Keep the contract expressive and standard rather than creating a bespoke configuration language.

## 2. Contract

- Integration components may declare an optional `config_schema` object.
- Existing manifests without `config_schema` remain valid and normalize exactly as before.
- Schemas use JSON Schema Draft 2020-12.
- The schema contract supports the standard Draft 2020-12 vocabulary implemented by the `jsonschema` library, including object/array composition, nested properties, required fields, primitive types, enums/constants, numeric and string constraints, array constraints, conditional/composition keywords, and local definitions/references.
- Only local `$ref` and `$dynamicRef` values beginning with `#` are accepted. Remote references are rejected to prevent network access during manifest/configuration validation.
- Schema declarations are bounded to 64 KiB, 10,000 schema nodes, and 32 nested schema levels. The overall manifest remains subject to its existing size/depth limits.
- A schema is validated when the manifest is parsed. Invalid schema declarations make the manifest invalid with a path-specific issue.
- `validate_integration_config(schema, config)` validates a JSON-compatible configuration value and raises `ConfigSchemaError` with JSON Pointer-like issue paths when it does not satisfy the schema.
- JSON Schema `default` is annotation metadata. This slice does not inject defaults or mutate configuration values.
- Configuration remains non-secret. Schema declarations do not authorize secret values or replace the credential-reference/native credential-store boundary.
- The `jsonschema` package is loaded only when a schema is actually used. It is listed in `requirements-plugins.txt`; existing manifests and plugin imports without schemas do not require it.

## 3. Implementation

- `vramd/plugins/config_schema.py`: schema structure validation, bounds, local-reference policy, and configuration-instance validation.
- `vramd/plugins/validation.py`: accepts optional `config_schema` on Integration components, validates it, and preserves it in the normalized manifest. Tool components reject the field as unknown.
- `vramd/plugins/__init__.py`: exports `ConfigSchemaError`, `ConfigSchemaIssue`, `validate_config_schema`, and `validate_integration_config`.
- `requirements-plugins.txt`: adds `jsonschema>=4.23,<5`.

## 4. Explicitly excluded

- Applying or materializing schema defaults.
- Persisting schema versions or performing configuration migrations.
- Automatically validating or rewriting Slice 14 stored configurations on load/update.
- Per-chat configuration-value overlays.
- Configuration forms/UI and API endpoints.
- Credential field declarations, credential delivery, or secret persistence.
- Integration connection lifecycle, adapters, MCP, Tool invocation, or plugin code execution.

## 5. Validation

Install the plugin feature dependencies if they are not already present:

```bash
.venv/bin/python -m pip install -r requirements-plugins.txt
```

Run:

```bash
.venv/bin/python -m pytest tests/test_plugin_config_schema.py tests/test_plugin_manifest.py -q
```

The focused tests cover valid and invalid Draft 2020-12 schemas, backward compatibility, Integration-only placement, local and remote references, nested objects/arrays, enums, required fields, constraints, configuration validation, and non-mutating default annotations.

## 6. Checklist

- [x] Define Integration `config_schema` manifest field.
- [x] Validate Draft 2020-12 schema declarations.
- [x] Reject remote schema references.
- [x] Bound schema size, nesting, and node count.
- [x] Validate Integration configuration values against declared schemas.
- [x] Export schema validation APIs.
- [x] Declare the JSON Schema dependency.
- [x] User-run focused validation: 49 passed in 0.40s.
- [x] Reconcile the implementation with the master design.

## 7. Changelog

- 2026-12-15: Added Draft 2020-12 Integration configuration schema declarations and configuration-value validation.
- 2026-12-15: User validation passed: `tests/test_plugin_config_schema.py tests/test_plugin_manifest.py` — **49 passed in 0.40s**. Master design reconciliation completed.
