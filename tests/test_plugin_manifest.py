from __future__ import annotations

import hashlib
import json

import pytest

from vramd.plugins.manifest import parse_manifest
from vramd.plugins.validation import (
    MAX_MANIFEST_BYTES,
    ManifestValidationError,
    validate_manifest,
)


def tool(component_id="search", *, dependencies=None, actions=None):
    return {
        "id": component_id,
        "type": "tool",
        "name": "Search",
        "description": "Search the web",
        "dependencies": dependencies or [],
        "actions": actions if actions is not None else [{
            "id": "query",
            "name": "Search query",
            "description": "Run a search",
            "permissions": ["network.search"],
        }],
    }


def integration(component_id="search-provider"):
    return {
        "id": component_id,
        "type": "integration",
        "name": "Search provider",
        "description": "HTTP API search provider",
        "dependencies": [],
        "integration_type": "http.api",
        "adapter_type": "http.api",
    }


def manifest(components):
    return {
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "components": components,
    }


def service(component_id="search-engine", *, dependencies=None, runtime=None):
    return {
        "id": component_id,
        "type": "service",
        "name": "Search engine",
        "description": "Package-managed local HTTP search engine",
        "dependencies": dependencies or [],
        "runtime": runtime if runtime is not None else {
            "kind": "python",
            "entrypoint": "searxng/__main__.py",
            "wheels": [],
        },
    }


def errors(payload):
    with pytest.raises(ManifestValidationError) as caught:
        validate_manifest(payload)
    return [issue.path for issue in caught.value.issues]


def test_valid_tool_only_manifest():
    result = parse_manifest(json.dumps(manifest([tool()])))
    assert result["plugin"]["id"] == "sample.plugin"
    assert result["components"][0]["actions"][0]["permissions"] == ["network.search"]


def test_tool_summary_enabled_defaults_to_disabled_and_preserves_manifest_value():
    defaulted = validate_manifest(manifest([tool()]))["components"][0]
    assert defaulted["summary_enabled"] is False

    payload = manifest([tool()])
    payload["components"][0]["summary_enabled"] = True
    enabled = validate_manifest(payload)["components"][0]
    assert enabled["summary_enabled"] is True


@pytest.mark.parametrize("value", [1, 0, "true", None, [], {}])
def test_tool_summary_enabled_must_be_a_boolean(value):
    payload = manifest([tool()])
    payload["components"][0]["summary_enabled"] = value
    assert "$.components[0].summary_enabled" in errors(payload)


def test_tool_can_declare_a_settings_config_schema():
    payload = manifest([tool()])
    payload["components"][0]["config_schema"] = {
        "type": "object",
        "properties": {"enabled": {"type": "boolean", "default": True}},
    }
    result = validate_manifest(payload)
    assert result["components"][0]["config_schema"]["properties"]["enabled"]["default"] is True


def test_invalid_tool_settings_config_schema_is_rejected():
    payload = manifest([tool()])
    payload["components"][0]["config_schema"] = {"type": "not-a-json-schema-type"}
    assert any(path.startswith("$.components[0].config_schema") for path in errors(payload))


def test_valid_integration_only_manifest():
    result = validate_manifest(manifest([integration()]))
    assert result["components"][0]["integration_type"] == "http.api"
    assert result["components"][0]["adapter_type"] == "http.api"


def test_valid_package_managed_service_component_has_python_runtime():
    result = validate_manifest(manifest([service()]))
    component = result["components"][0]
    assert component["type"] == "service"
    assert component["runtime"]["entrypoint"] == "searxng/__main__.py"
    assert component["runtime"]["wheels"] == []
    assert "integration_type" not in component


def test_legacy_integration_manifest_defaults_to_mcp_adapter():
    component = integration()
    del component["adapter_type"]

    result = validate_manifest(manifest([component]))

    assert result["components"][0]["adapter_type"] == "mcp.stdio"


@pytest.mark.parametrize("adapter_type", ["", "MCP.STDIO", "http", "unknown.adapter"])
def test_integration_rejects_unknown_adapter_types(adapter_type):
    component = integration()
    component["adapter_type"] = adapter_type

    assert "$.components[0].adapter_type" in errors(manifest([component]))


@pytest.mark.parametrize("adapter_type", ["builtin", "http.api"])
def test_application_hosted_adapters_reject_package_runtime(adapter_type):
    component = integration()
    component["adapter_type"] = adapter_type
    component["runtime"] = {
        "kind": "python",
        "entrypoint": "integration.py",
    }

    assert "$.components[0].runtime" in errors(manifest([component]))


def test_service_runtime_can_use_an_explicit_toolbox_python_runtime_provider():
    component = service(runtime={
        "kind": "python",
        "entrypoint": "engine.py",
    })
    component["requires"] = [{
        "id": "service-runtime",
        "provider": "org.bettervramd.search.python-runtime",
        "version": "=1.0.0",
        "kind": "python-runtime",
        "scopes": ["provider-isolated"],
        "selection": "dedicated",
    }]
    payload = manifest([component])
    payload["manifest_version"] = 2

    result = validate_manifest(payload)

    assert result["components"][0]["runtime"]["wheels"] == []


def test_service_component_must_declare_a_python_runtime():
    component = service()
    del component["runtime"]
    assert "$.components[0].runtime" in errors(manifest([component]))


@pytest.mark.parametrize("runtime", [
    {},
    {"kind": "shell", "entrypoint": "start.sh", "wheels": []},
    {"kind": "python", "entrypoint": "../start.py", "wheels": []},
    {"kind": "python", "entrypoint": "engine.py"},
])
def test_service_runtime_uses_the_same_restricted_offline_python_contract(runtime):
    component = service(runtime=runtime)
    assert any(path.startswith("$.components[0].runtime") for path in errors(manifest([component])))


def test_one_manifest_can_describe_tools_and_integrations():
    result = validate_manifest(manifest([tool(), integration()]))
    assert [item["type"] for item in result["components"]] == ["tool", "integration"]


def test_integration_can_declare_an_isolated_python_runtime_and_wheel_inventory():
    component = integration()
    component["adapter_type"] = "mcp.stdio"
    component["runtime"] = {
        "kind": "python",
        "entrypoint": "src/server.py",
        "wheels": [{
            "path": "wheels/example-1.2.3-py3-none-any.whl",
            "sha256": "a" * 64,
        }],
    }

    result = validate_manifest(manifest([component]))

    assert result["components"][0]["runtime"] == component["runtime"]


@pytest.mark.parametrize("runtime", [
    "python",
    None,
    {},
    {"kind": "node", "entrypoint": "src/server.py", "wheels": []},
    {"kind": "python", "entrypoint": "../server.py", "wheels": []},
    {"kind": "python", "entrypoint": "src/server.py", "wheels": "not-an-array"},
    {"kind": "python", "entrypoint": "src/server.py", "wheels": [{"path": "../bad.whl", "sha256": "a" * 64}]},
    {"kind": "python", "entrypoint": "src/server.py", "wheels": [{"path": "wheels/good.whl", "sha256": "not-a-hash"}]},
    {"kind": "python", "entrypoint": "src/server.py", "wheels": [{"path": "wheels/good.whl", "sha256": "A" * 64}]},
    {"kind": "python", "entrypoint": "src/server.py", "wheels": [{"path": "wheels/good.zip", "sha256": "a" * 64}]},
    {"kind": "python", "entrypoint": "src/server.py", "wheels": [{"path": "wheels/good.whl", "sha256": "a" * 64, "command": "evil"}]},
    {"kind": "python", "entrypoint": "src/server.py", "wheels": [
        {"path": "wheels/good.whl", "sha256": "a" * 64},
        {"path": "wheels/good.whl", "sha256": "b" * 64},
    ]},
])
def test_invalid_integration_runtime_declarations_are_rejected(runtime):
    component = integration()
    component["runtime"] = runtime
    paths = errors(manifest([component]))
    assert any(path.startswith("$.components[0].runtime") for path in paths)


def test_integration_runtime_can_use_toolbox_providers_without_package_wheels():
    component = integration()
    component["adapter_type"] = "mcp.stdio"
    component["runtime"] = {
        "kind": "python",
        "entrypoint": "src/server.py",
    }
    result = validate_manifest(manifest([component]))
    assert result["components"][0]["runtime"]["wheels"] == []


def test_integration_runtime_wheel_inventory_has_no_arbitrary_count_limit():
    component = integration()
    component["adapter_type"] = "mcp.stdio"
    component["runtime"] = {
        "kind": "python",
        "entrypoint": "src/server.py",
        "wheels": [
            {"path": f"wheels/package-{index}.whl", "sha256": "a" * 64}
            for index in range(129)
        ],
    }
    result = validate_manifest(manifest([component]))
    assert len(result["components"][0]["runtime"]["wheels"]) == 129


def test_tool_cannot_declare_an_integration_runtime():
    component = tool()
    component["runtime"] = {
        "kind": "python",
        "entrypoint": "src/server.py",
        "wheels": [],
    }
    assert "$.components[0].runtime" in errors(manifest([component]))


def test_tool_action_can_map_to_a_declared_mcp_integration():
    dependent = tool(dependencies=[{
        "plugin_id": "sample.plugin",
        "component_id": "search-provider",
    }], actions=[{
        "id": "query",
        "name": "Search query",
        "description": "Run a search",
        "permissions": ["network.search"],
        "integration": {
            "plugin_id": "sample.plugin",
            "component_id": "search-provider",
            "tool": "web_search",
        },
    }])
    result = validate_manifest(manifest([dependent, integration()]))
    assert result["components"][0]["actions"][0]["integration"] == {
        "plugin_id": "sample.plugin",
        "component_id": "search-provider",
        "tool": "web_search",
    }


def test_tool_action_integration_mapping_must_target_a_declared_dependency():
    dependent = tool(actions=[{
        "id": "query",
        "name": "Search query",
        "description": "Run a search",
        "permissions": [],
        "integration": {
            "plugin_id": "sample.plugin",
            "component_id": "search-provider",
            "tool": "web_search",
        },
    }])
    paths = errors(manifest([dependent, integration()]))
    assert "$.components[0].actions[0].integration" in paths


def test_tool_action_integration_mapping_rejects_unknown_fields():
    dependent = tool(dependencies=[{
        "plugin_id": "sample.plugin",
        "component_id": "search-provider",
    }], actions=[{
        "id": "query",
        "name": "Search query",
        "description": "Run a search",
        "permissions": [],
        "integration": {
            "plugin_id": "sample.plugin",
            "component_id": "search-provider",
            "tool": "web_search",
            "command": "shell",
        },
    }])
    paths = errors(manifest([dependent, integration()]))
    assert "$.components[0].actions[0].integration" in paths


def test_component_dependency_can_reference_another_local_component():
    dependent = tool(dependencies=[{
        "plugin_id": "sample.plugin",
        "component_id": "search-provider",
    }])
    result = validate_manifest(manifest([dependent, integration()]))
    assert result["components"][0]["dependencies"][0]["component_id"] == "search-provider"


def test_external_component_dependency_is_preserved_for_later_resolution():
    dependent = tool(dependencies=[{
        "plugin_id": "other.plugin",
        "component_id": "provider",
    }])
    result = validate_manifest(manifest([dependent]))
    assert result["components"][0]["dependencies"][0]["plugin_id"] == "other.plugin"


def test_integration_can_depend_on_a_tool_too():
    dependent = integration()
    dependent["dependencies"] = [{
        "plugin_id": "sample.plugin",
        "component_id": "search",
    }]
    result = validate_manifest(manifest([tool(), dependent]))
    assert result["components"][1]["dependencies"][0]["component_id"] == "search"


def test_component_without_dependencies_is_valid():
    assert validate_manifest(manifest([tool()]))["components"][0]["dependencies"] == []


def test_duplicate_component_and_action_ids_are_rejected():
    assert "$.components[1].id" in errors(manifest([tool("same"), integration("same")]))
    duplicate_actions = tool(actions=[
        {"id": "run", "name": "Run", "permissions": []},
        {"id": "run", "name": "Run again", "permissions": []},
    ])
    assert "$.components[0].actions[1].id" in errors(manifest([duplicate_actions]))


@pytest.mark.parametrize("payload", [
    {},
    {"manifest_version": 1, "plugin": {}, "components": []},
    {"manifest_version": 1, "plugin": {"id": "bad id", "name": "X", "version": "1.0.0"}, "components": []},
    {"manifest_version": 1, "plugin": {"id": "sample", "name": "X", "version": "not-semver"}, "components": []},
    {"manifest_version": 1, "plugin": {"id": "sample", "name": 7, "version": "1.0.0"}, "components": [tool()]},
    {"manifest_version": 1, "plugin": {"id": "sample", "name": "X", "version": "1.0.0"}, "components": "not-an-array"},
])
def test_missing_or_malformed_plugin_fields_are_rejected(payload):
    with pytest.raises(ManifestValidationError):
        validate_manifest(payload)



@pytest.mark.parametrize("version", [
    "01.2.3",
    "1.02.3",
    "1.2.03",
    "1.2.3-01",
    "1.2.3-..",
    "1.2.3+",
])
def test_invalid_semver_versions_are_rejected(version):
    payload = manifest([tool()])
    payload["plugin"]["version"] = version
    assert "$.plugin.version" in errors(payload)


@pytest.mark.parametrize("version", [
    "0.0.0",
    "1.2.3-alpha.1",
    "1.2.3+build.7",
    "1.2.3-rc.1+build.7",
])
def test_valid_semver_versions_are_accepted(version):
    payload = manifest([tool()])
    payload["plugin"]["version"] = version
    assert validate_manifest(payload)["plugin"]["version"] == version

@pytest.mark.parametrize("version", [0, 3, -1, True, "2"])
def test_unsupported_manifest_version_is_rejected(version):
    assert "$.manifest_version" in errors({**manifest([tool()]), "manifest_version": version})


def test_component_description_dependencies_and_action_permissions_are_required():
    missing_description = tool()
    del missing_description["description"]
    assert "$.components[0].description" in errors(manifest([missing_description]))

    missing_action_description = tool(actions=[{
        "id": "run",
        "name": "Run",
        "permissions": [],
    }])
    assert "$.components[0].actions[0].description" in errors(manifest([missing_action_description]))

    missing_dependencies = tool()
    del missing_dependencies["dependencies"]
    assert "$.components[0].dependencies" in errors(manifest([missing_dependencies]))

    missing_permissions = tool(actions=[{"id": "run", "name": "Run"}])
    assert "$.components[0].actions[0].permissions" in errors(manifest([missing_permissions]))


def test_malformed_duplicate_and_unresolved_local_dependencies_are_rejected():
    assert "$.components[0].dependencies[0]" in errors(manifest([
        tool(dependencies=[{"plugin_id": "sample.plugin", "component_id": "missing"}])
    ]))
    assert "$.components[0].dependencies[1]" in errors(manifest([
        tool(dependencies=[
            {"plugin_id": "other", "component_id": "provider"},
            {"plugin_id": "other", "component_id": "provider"},
        ])
    ]))
    assert "$.components[0].dependencies[0]" in errors(manifest([
        tool(dependencies=[{"component_id": "missing"}])
    ]))


def test_invalid_action_and_permission_declarations_are_rejected():
    bad = tool(actions=[{"id": "Bad ID", "name": "Run", "permissions": ["filesystem.*"]}])
    paths = errors(manifest([bad]))
    assert "$.components[0].actions[0].id" in paths
    assert "$.components[0].actions[0].permissions[0]" in paths


def test_unknown_security_sensitive_fields_are_rejected():
    payload = manifest([tool()])
    payload["permissions"] = ["admin"]
    payload["components"][0]["actions"][0]["approved"] = True
    paths = errors(payload)
    assert "$.permissions" in paths
    assert "$.components[0].actions[0].approved" in paths


def test_oversized_input_and_excessive_depth_are_rejected():
    with pytest.raises(ManifestValidationError, match="size limit"):
        parse_manifest(" " * (MAX_MANIFEST_BYTES + 1))
    deeply_nested = manifest([tool()])
    nested_value = 0
    for _ in range(40):
        nested_value = [nested_value]
    deeply_nested["extra"] = nested_value
    with pytest.raises(ManifestValidationError, match="nesting depth"):
        validate_manifest(deeply_nested)


def test_duplicate_json_keys_and_non_finite_numbers_are_rejected():
    with pytest.raises(ManifestValidationError, match="duplicate object key"):
        parse_manifest('{"manifest_version":1,"manifest_version":1}')
    with pytest.raises(ManifestValidationError, match="non-standard JSON constant"):
        parse_manifest('{"manifest_version":NaN}')
    deeply_nested_json = '{"nested":' + "[" * 1100 + "0" + "]" * 1100 + "}"
    with pytest.raises(ManifestValidationError, match="maximum JSON nesting depth"):
        parse_manifest(deeply_nested_json)


def test_manifest_validation_does_not_mutate_input():
    original = manifest([tool()])
    snapshot = json.loads(json.dumps(original))
    validate_manifest(original)
    assert original == snapshot


def test_manifest_parser_never_accepts_arbitrary_python_objects():
    with pytest.raises(ManifestValidationError):
        parse_manifest(object())


def test_mapping_input_obeys_size_limit_and_rejects_non_string_nested_keys():
    with pytest.raises(ManifestValidationError, match="size limit"):
        validate_manifest({**manifest([tool()]), "extension": "x" * MAX_MANIFEST_BYTES})
    malformed = manifest([tool()])
    malformed["plugin"][1] = "not-a-json-object-key"
    with pytest.raises(ManifestValidationError, match="object key"):
        validate_manifest(malformed)
    with pytest.raises(ManifestValidationError, match="non-JSON object type"):
        validate_manifest({**manifest([tool()]), "extension": ("not", "json")})



@pytest.mark.parametrize("entrypoint", [
    "main.py",
    "src/main.py",
    "pkg_1/worker-2.py",
])
def test_valid_python_runtime_entrypoint_is_preserved(entrypoint):
    payload = manifest([tool()])
    payload["runtime"] = {"kind": "python", "entrypoint": entrypoint}
    result = validate_manifest(payload)
    assert result["runtime"] == {"kind": "python", "entrypoint": entrypoint}


@pytest.mark.parametrize("runtime", [
    "python",
    None,
    {},
    {"kind": "node", "entrypoint": "main.py"},
    {"kind": "python", "entrypoint": ""},
    {"kind": "python", "entrypoint": "/main.py"},
    {"kind": "python", "entrypoint": "../main.py"},
    {"kind": "python", "entrypoint": "src/../main.py"},
    {"kind": "python", "entrypoint": "src\\\\main.py"},
    {"kind": "python", "entrypoint": "main.pyc"},
    {"kind": "python", "entrypoint": "src//main.py"},
    {"kind": "python", "entrypoint": "main.py", "executable": "evil.exe"},
])
def test_invalid_runtime_declarations_are_rejected(runtime):
    payload = manifest([tool()])
    payload["runtime"] = runtime
    with pytest.raises(ManifestValidationError):
        validate_manifest(payload)


def test_runtime_is_optional_for_declarative_plugins():
    assert "runtime" not in validate_manifest(manifest([tool()]))


def test_action_input_schema_is_normalized_and_validated():
    payload = manifest([tool()])
    result = validate_manifest(payload)
    assert result["components"][0]["actions"][0]["input_schema"] == {
        "type": "object", "properties": {}, "additionalProperties": False
    }

    payload = manifest([tool(actions=[{
        "id": "query", "name": "Search query", "description": "Run a search",
        "permissions": [], "input_schema": {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object", "properties": {"query": {"type": "string"}},
            "required": ["query"], "additionalProperties": False,
        },
    }])])
    schema = validate_manifest(payload)["components"][0]["actions"][0]["input_schema"]
    assert schema["required"] == ["query"]


def test_invalid_action_input_schema_is_rejected():
    payload = manifest([tool(actions=[{
        "id": "query", "name": "Search query", "description": "Run a search",
        "permissions": [], "input_schema": {"type": "not-a-json-schema-type"},
    }])])
    paths = errors(payload)
    assert any(
        path.startswith("$.components[0].actions[0].input_schema")
        for path in paths
    )


def test_action_input_schema_rejects_remote_references():
    payload = manifest([tool(actions=[{
        "id": "query", "name": "Search query", "description": "Run a search",
        "permissions": [], "input_schema": {"$ref": "https://example.com/schema.json"},
    }])])
    paths = errors(payload)
    assert "$.components[0].actions[0].input_schema.$ref" in paths


def _manifest_v2_with_provider_metadata():
    payload = manifest([tool(), integration(), service()])
    payload["manifest_version"] = 2
    payload["components"][0]["requires"] = [
        {
            "id": "search-connection",
            "provider": "org.bettervramd.search.integration",
            "version": ">=1.2.0 <2.0.0",
            "kind": "integration",
            "scopes": ["package"],
            "selection": "reuse-compatible",
        },
        {
            "id": "search-engine",
            "provider": "org.bettervramd.search.service",
            "version": ">=2.0.0 <3.0.0",
            "kind": "service",
            "scopes": ["service-instance"],
            "selection": "user-selected",
            "optional": True,
        },
        {
            "id": "runtime",
            "provider": "org.bettervramd.search.python-runtime",
            "version": "=1.0.0",
            "kind": "python-runtime",
            "scopes": ["provider-isolated"],
            "selection": "dedicated",
        },
    ]
    payload["components"][1]["provides"] = [
        {
            "id": "org.bettervramd.search.integration",
            "version": "1.2.0",
            "kind": "integration",
            "coexistence": "side-by-side",
            "scope": "package",
            "instances": {"cardinality": "multiple", "sharing": "shared"},
            "provisioning": {"strategy": "package-payload"},
        },
        {
            "id": "org.bettervramd.search.python-runtime",
            "version": "1.0.0",
            "kind": "python-runtime",
            "coexistence": "side-by-side",
            "scope": "provider-isolated",
            "provisioning": {
                "strategy": "python-wheel-set",
                "lockfile": "locks/search-runtime.json",
            },
        },
    ]
    payload["components"][2]["provides"] = [
        {
            "id": "org.bettervramd.search.service",
            "version": "2.1.0",
            "kind": "service",
            "coexistence": "side-by-side",
            "scope": "service-instance",
            "instances": {"cardinality": "multiple", "sharing": "shared"},
            "provisioning": {"strategy": "managed-service"},
        },
    ]
    return payload


def test_manifest_v2_provider_and_requirement_contract_is_normalized():
    result = parse_manifest(json.dumps(_manifest_v2_with_provider_metadata()))

    assert result["manifest_version"] == 2
    tool_component, integration_component, service_component = result["components"]
    assert tool_component["requires"][0] == {
        "id": "search-connection",
        "provider": "org.bettervramd.search.integration",
        "version": ">=1.2.0 <2.0.0",
        "kind": "integration",
        "scopes": ["package"],
        "selection": "reuse-compatible",
        "optional": False,
    }
    assert tool_component["requires"][1]["optional"] is True
    assert integration_component["provides"][1]["provisioning"] == {
        "strategy": "python-wheel-set",
        "lockfile": "locks/search-runtime.json",
    }
    assert service_component["provides"][0]["instances"] == {
        "cardinality": "multiple",
        "sharing": "shared",
    }


def test_manifest_v1_keeps_legacy_normalized_shape_and_rejects_v2_fields():
    result = validate_manifest(manifest([tool()]))
    assert result["manifest_version"] == 1
    assert "provides" not in result["components"][0]
    assert "requires" not in result["components"][0]

    payload = manifest([tool()])
    payload["components"][0]["requires"] = []
    assert "$.components[0].requires" in errors(payload)


def test_manifest_v2_defaults_provider_arrays_to_empty():
    payload = manifest([tool()])
    payload["manifest_version"] = 2
    component = validate_manifest(payload)["components"][0]
    assert component["provides"] == []
    assert component["requires"] == []


@pytest.mark.parametrize("version_range", [
    "1.2.3",
    "^1.2.3",
    "~1.2.3",
    ">=1.2.3 || <2.0.0",
    ">=1.2.3  <2.0.0",
    ">=1.2.3 >=1.3.0",
    ">=1.2",
    ">=01.2.3",
    "",
])
def test_manifest_v2_rejects_unsupported_version_range_grammar(version_range):
    payload = _manifest_v2_with_provider_metadata()
    payload["components"][0]["requires"][0]["version"] = version_range
    assert "$.components[0].requires[0].version" in errors(payload)


def test_manifest_v2_rejects_duplicate_provider_and_requirement_ids():
    payload = _manifest_v2_with_provider_metadata()
    payload["components"][2]["provides"][0]["id"] = payload["components"][1]["provides"][0]["id"]
    paths = errors(payload)
    assert "$.components[2].provides[0].id" in paths

    payload = _manifest_v2_with_provider_metadata()
    payload["components"][0]["requires"][1]["id"] = payload["components"][0]["requires"][0]["id"]
    assert "$.components[0].requires[1].id" in errors(payload)


@pytest.mark.parametrize("field,value", [
    ("kind", "native-binary"),
    ("coexistence", "replace"),
    ("scope", "application"),
    ("instances", {"cardinality": "many", "sharing": "shared"}),
    ("provisioning", {"strategy": "run-script"}),
    ("provisioning", {"strategy": "python-wheel-set", "lockfile": "../escape.json"}),
    ("unexpected", True),
])
def test_manifest_v2_rejects_invalid_provider_declarations(field, value):
    payload = _manifest_v2_with_provider_metadata()
    provider = payload["components"][1]["provides"][0]
    if field == "unexpected":
        provider[field] = value
    else:
        provider[field] = value
    assert any(path.startswith("$.components[1].provides[0]") for path in errors(payload))


@pytest.mark.parametrize("field,value", [
    ("provider", "not-a-namespaced-id"),
    ("kind", "binary"),
    ("scopes", ["application"]),
    ("selection", "automatic"),
    ("optional", "yes"),
    ("unknown", True),
])
def test_manifest_v2_rejects_invalid_requirement_declarations(field, value):
    payload = _manifest_v2_with_provider_metadata()
    payload["components"][0]["requires"][0][field] = value
    assert any(path.startswith("$.components[0].requires[0]") for path in errors(payload))


def test_manifest_v2_rejects_provider_kind_component_and_scope_mismatches():
    payload = _manifest_v2_with_provider_metadata()
    payload["components"][1]["provides"][0]["kind"] = "service"
    paths = errors(payload)
    assert "$.components[1].provides[0].kind" in paths
    assert "$.components[1].provides[0].scope" in paths


def test_manifest_v2_malformed_non_string_enum_values_fail_as_validation_errors():
    payload = _manifest_v2_with_provider_metadata()
    provider = payload["components"][1]["provides"][0]
    provider["kind"] = []
    provider["scope"] = {}
    provider["coexistence"] = []
    provider["instances"]["cardinality"] = []
    requirement = payload["components"][0]["requires"][0]
    requirement["kind"] = {}
    requirement["scopes"] = [[]]
    requirement["selection"] = {}
    assert errors(payload)


def test_manifest_v2_can_require_a_builtin_application_capability():
    payload = manifest([tool()])
    payload["manifest_version"] = 2
    payload["components"][0]["requires"] = [{
        "id": "workspace-files",
        "provider": "org.bettervramd.capability.files.readonly",
        "version": ">=1.0.0 <2.0.0",
        "kind": "application-capability",
        "scopes": ["application"],
        "selection": "reuse-compatible",
    }]
    result = validate_manifest(payload)
    assert result["components"][0]["requires"][0]["kind"] == "application-capability"


def test_manifest_v2_application_capability_cannot_be_package_provided():
    payload = _manifest_v2_with_provider_metadata()
    payload["components"][1]["provides"][0]["kind"] = "application-capability"
    assert "$.components[1].provides[0].kind" in errors(payload)


def test_manifest_v2_application_capability_requires_reuse_selection():
    payload = manifest([tool()])
    payload["manifest_version"] = 2
    payload["components"][0]["requires"] = [{
        "id": "workspace-files",
        "provider": "org.bettervramd.capability.files.readonly",
        "version": ">=1.0.0",
        "kind": "application-capability",
        "scopes": ["application"],
        "selection": "dedicated",
    }]
    assert "$.components[0].requires[0].selection" in errors(payload)


def _manifest_with_generated_service_archive(content="VERSION_STRING = \"1.2.3\"" + chr(10)):
    payload = _manifest_v2_with_provider_metadata()
    service_provider = payload["components"][2]["provides"][0]
    service_provider["provisioning"] = {
        "strategy": "managed-service-archive",
        "archive": {
            "url": "https://example.com/source.tar.gz",
            "sha256": "a" * 64,
            "revision": "abcdef1234567",
            "strip_prefix": "source",
            "generated_files": [{
                "path": "searx/version_frozen.py",
                "content": content,
                "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
            }],
        },
    }
    return payload


def test_manifest_v2_normalizes_hash_pinned_generated_service_archive_files():
    result = validate_manifest(_manifest_with_generated_service_archive())
    archive = result["components"][2]["provides"][0]["provisioning"]["archive"]
    assert archive["generated_files"][0]["path"] == "searx/version_frozen.py"
    assert archive["generated_files"][0]["sha256"] == hashlib.sha256(
        archive["generated_files"][0]["content"].encode("utf-8")
    ).hexdigest()


def test_manifest_v2_rejects_generated_service_archive_file_hash_mismatch():
    payload = _manifest_with_generated_service_archive()
    payload["components"][2]["provides"][0]["provisioning"]["archive"]["generated_files"][0]["sha256"] = "0" * 64
    paths = errors(payload)
    assert "$.components[2].provides[0].provisioning.archive.generated_files[0].sha256" in paths


def test_manifest_v2_rejects_unsafe_generated_service_archive_file_path():
    payload = _manifest_with_generated_service_archive()
    payload["components"][2]["provides"][0]["provisioning"]["archive"]["generated_files"][0]["path"] = "../outside.py"
    paths = errors(payload)
    assert "$.components[2].provides[0].provisioning.archive.generated_files[0].path" in paths
