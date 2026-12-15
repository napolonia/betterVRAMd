from dataclasses import dataclass
from types import SimpleNamespace

import pytest

from vramd.plugins.model_tool_catalog import (
    MAX_MODEL_TOOL_DEFINITIONS,
    ModelToolCatalogError,
    build_model_tool_catalog,
)


@dataclass
class FakeAvailability:
    unavailable: set[tuple[str, str]] | None = None

    def require_available(self, plugin_id, component_id, conversation_id):
        assert conversation_id == "chat-123"
        if (plugin_id, component_id) in (self.unavailable or set()):
            raise RuntimeError("not available")


def _plugin(plugin_id="sample.plugin", *, status="installed", manifest=None):
    if manifest is None:
        manifest = {
            "plugin": {"id": plugin_id},
            "components": [{
                "id": "weather",
                "type": "tool",
                "name": "Weather",
                "description": "Weather lookup.",
                "actions": [{
                    "id": "lookup",
                    "name": "Lookup weather",
                    "description": "Look up current weather for a city.",
                    "input_schema": {
                        "type": "object",
                        "properties": {"city": {"type": "string"}},
                        "required": ["city"],
                        "additionalProperties": False,
                    },
                }],
            }],
        }
    return SimpleNamespace(
        entry=SimpleNamespace(plugin_id=plugin_id),
        status=status,
        manifest=manifest,
    )


def test_catalog_builds_opaque_names_and_exact_action_bindings():
    catalog = build_model_tool_catalog(
        [_plugin()], FakeAvailability(), "chat-123"
    )

    assert len(catalog.definitions) == 1
    definition = catalog.definitions[0]
    name = definition["function"]["name"]
    assert name.startswith("tool_")
    assert "sample.plugin" not in name
    assert "weather" not in name
    assert "lookup" not in name
    assert definition["function"]["parameters"]["required"] == ["city"]
    binding = catalog.resolve(name)
    assert (binding.plugin_id, binding.component_id, binding.action_id) == (
        "sample.plugin", "weather", "lookup"
    )


def test_catalog_omits_broken_unregistered_and_unavailable_tools():
    broken = _plugin("broken.plugin", status="broken")
    unavailable = _plugin("disabled.plugin")
    catalog = build_model_tool_catalog(
        [broken, unavailable], FakeAvailability({("disabled.plugin", "weather")}),
        "chat-123",
    )
    assert catalog.definitions == ()
    assert catalog.bindings() == {}


def test_unknown_or_non_string_model_names_never_resolve():
    catalog = build_model_tool_catalog([_plugin()], FakeAvailability(), "chat-123")
    assert catalog.resolve("sample.plugin.weather.lookup") is None
    assert catalog.resolve("tool_not_in_this_snapshot") is None
    assert catalog.resolve(None) is None


def test_catalog_skips_invalid_manifest_entries_and_duplicate_action_identity():
    plugin = _plugin()
    component = plugin.manifest["components"][0]
    component["actions"].append(dict(component["actions"][0]))
    plugin.manifest["components"].append({
        "id": "integration", "type": "integration", "actions": component["actions"]
    })
    catalog = build_model_tool_catalog([plugin], FakeAvailability(), "chat-123")
    assert len(catalog.definitions) == 1


def test_catalog_requires_conversation_and_availability_service():
    with pytest.raises(ModelToolCatalogError):
        build_model_tool_catalog([_plugin()], FakeAvailability(), "")
    with pytest.raises(TypeError):
        build_model_tool_catalog([_plugin()], object(), "chat-123")


def test_catalog_enforces_scheduler_definition_limit():
    plugin = _plugin()
    component = plugin.manifest["components"][0]
    component["actions"] = [
        {
            "id": f"action-{index}",
            "name": f"Action {index}",
            "description": "Test action.",
            "input_schema": {"type": "object"},
        }
        for index in range(MAX_MODEL_TOOL_DEFINITIONS + 1)
    ]
    catalog_plugins = [_plugin(manifest=plugin.manifest)]
    with pytest.raises(ModelToolCatalogError, match="definition limit"):
        build_model_tool_catalog(catalog_plugins, FakeAvailability(), "chat-123")
