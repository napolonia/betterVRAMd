from __future__ import annotations

import pytest

from vramd.plugins.config_schema import (
    ConfigSchemaError,
    validate_config_schema,
    validate_integration_config,
    apply_integration_config_defaults,
)
from vramd.plugins.manifest import parse_manifest
from vramd.plugins.validation import ManifestValidationError


def manifest(component):
    return {
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "components": [component],
    }


def integration(**extra):
    return {
        "id": "provider",
        "type": "integration",
        "name": "Provider",
        "description": "External service provider",
        "dependencies": [],
        "integration_type": "http.api",
        **extra,
    }


def schema():
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "properties": {
            "endpoint": {"type": "string", "format": "uri", "minLength": 1},
            "timeout": {"type": "integer", "minimum": 1, "maximum": 120, "default": 30},
            "headers": {
                "type": "object",
                "additionalProperties": {"type": "string"},
            },
        },
        "required": ["endpoint"],
        "additionalProperties": False,
    }


def test_integration_manifest_accepts_and_preserves_json_schema():
    source_schema = schema()
    parsed = parse_manifest(manifest(integration(config_schema=source_schema)))
    assert parsed["components"][0]["config_schema"] == source_schema
    assert source_schema["properties"]["timeout"]["default"] == 30


def test_integration_config_schema_is_optional_for_existing_manifests():
    parsed = parse_manifest(manifest(integration()))
    assert "config_schema" not in parsed["components"][0]


@pytest.mark.parametrize("bad_schema", [
    [],
    {"type": "made-up"},
    {"type": ["object", "mystery"]},
    {"properties": {"endpoint": {"type": "string", "minLength": -1}}},
    {"required": "endpoint"},
])
def test_invalid_json_schemas_are_rejected(bad_schema):
    with pytest.raises(ManifestValidationError) as error:
        parse_manifest(manifest(integration(config_schema=bad_schema)))
    assert any(".config_schema" in issue.path for issue in error.value.issues)


def test_remote_schema_references_are_rejected_without_fetching():
    with pytest.raises(ManifestValidationError, match="local JSON Schema references"):
        parse_manifest(manifest(integration(config_schema={
            "$ref": "https://example.invalid/schema.json",
        })))


def test_tool_can_declare_and_preserve_its_own_configuration_schema():
    tool = {
        "id": "lookup",
        "type": "tool",
        "name": "Lookup",
        "description": "Look things up",
        "dependencies": [],
        "actions": [{
            "id": "run",
            "name": "Run",
            "description": "Run lookup",
            "permissions": [],
        }],
        "config_schema": schema(),
    }
    parsed = parse_manifest(manifest(tool))
    assert parsed["components"][0]["config_schema"] == schema()


def test_invalid_tool_configuration_schema_is_rejected():
    tool = {
        "id": "lookup",
        "type": "tool",
        "name": "Lookup",
        "description": "Look things up",
        "dependencies": [],
        "actions": [{
            "id": "run",
            "name": "Run",
            "description": "Run lookup",
            "permissions": [],
        }],
        "config_schema": {"type": "made-up"},
    }
    with pytest.raises(ManifestValidationError, match="config_schema"):
        parse_manifest(manifest(tool))


def test_config_values_are_checked_against_required_types_and_constraints():
    config_schema = schema()
    validate_integration_config(config_schema, {
        "endpoint": "https://search.example",
        "timeout": 20,
        "headers": {"X-Region": "eu"},
    })

    with pytest.raises(ConfigSchemaError) as error:
        validate_integration_config(config_schema, {
            "timeout": "slow",
            "unexpected": True,
        })
    paths = {issue.path for issue in error.value.issues}
    assert "$" in paths
    assert "/timeout" in paths


def test_nested_objects_arrays_enums_and_local_references_are_supported():
    config_schema = validate_config_schema({
        "$defs": {
            "credential": {
                "type": "object",
                "properties": {
                    "mode": {"enum": ["none", "bearer"]},
                    "reference": {"type": "string"},
                },
                "required": ["mode"],
                "additionalProperties": False,
            },
        },
        "type": "object",
        "properties": {
            "credentials": {"$ref": "#/$defs/credential"},
            "endpoints": {
                "type": "array",
                "items": {"type": "string"},
                "minItems": 1,
                "uniqueItems": True,
            },
        },
        "required": ["credentials", "endpoints"],
    })
    validate_integration_config(config_schema, {
        "credentials": {"mode": "bearer", "reference": "bvr1_opaque"},
        "endpoints": ["https://one.example", "https://two.example"],
    })
    with pytest.raises(ConfigSchemaError):
        validate_integration_config(config_schema, {
            "credentials": {"mode": "password"},
            "endpoints": [],
        })


def test_schema_defaults_are_annotations_not_automatically_applied():
    config_schema = schema()
    config = {"endpoint": "https://search.example"}
    validate_integration_config(config_schema, config)
    assert "timeout" not in config


def test_schema_size_and_depth_are_bounded():
    deeply_nested = {"type": "string"}
    for _ in range(40):
        deeply_nested = {"properties": {"nested": deeply_nested}}
    with pytest.raises(ConfigSchemaError, match="nesting"):
        validate_config_schema(deeply_nested)


def test_unresolved_local_references_and_unsupported_schema_dialects_are_rejected():
    with pytest.raises(ManifestValidationError, match="unresolved local"):
        parse_manifest(manifest(integration(config_schema={"$ref": "#/$defs/missing"})))
    with pytest.raises(ManifestValidationError, match="Draft 2020-12"):
        parse_manifest(manifest(integration(config_schema={
            "$schema": "https://json-schema.org/draft/2019-09/schema",
            "type": "object",
        })))


def test_schema_size_limit_is_enforced():
    with pytest.raises(ConfigSchemaError, match="bytes"):
        validate_config_schema({"description": "x" * (64 * 1024)})


def test_apply_defaults_returns_a_copy_and_preserves_explicit_values():
    schema = {
        "type": "object",
        "properties": {
            "timeout": {"type": "integer", "default": 30},
            "options": {
                "type": "object",
                "properties": {"region": {"type": "string", "default": "eu"}},
            },
        },
    }
    original = {"timeout": 12, "options": {}}
    result = apply_integration_config_defaults(schema, original)
    assert result == {"timeout": 12, "options": {"region": "eu"}}
    assert original == {"timeout": 12, "options": {}}
