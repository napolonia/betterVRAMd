from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest

from vramd.api.server import BetterVRAMdAPI
from vramd.plugins.action_authorization import ActionAuthorizationError
from vramd.plugins.components import (
    ComponentCatalog,
    ComponentRecord,
    ComponentRef,
    ComponentResolution,
)
from vramd.plugins.integration_config import IntegrationConfigStore
from vramd.plugins.configuration import PluginConfigError, PluginConfigStore
from vramd.plugins.registry import PluginRegistry
from vramd.plugins.toolbox_application_context import ToolboxApplicationContext
from vramd.plugins.integrations import IntegrationInstanceRef


TOOL_REF = ComponentRef("web.search", "web-search")
INTEGRATION_REF = ComponentRef("web.search", "searxng-mcp")


def _catalog(*, declared_dependency: bool = True) -> ComponentCatalog:
    integration = ComponentRecord(
        ref=INTEGRATION_REF,
        plugin_name="Web Search",
        component_name="SearXNG MCP",
        component_type="integration",
        description="MCP integration fixture",
        integration_type="mcp.stdio",
        dependencies=(),
        adapter_type="mcp.stdio",
    )
    tool = ComponentRecord(
        ref=TOOL_REF,
        plugin_name="Web Search",
        component_name="Web Search",
        component_type="tool",
        description="Tool fixture",
        integration_type=None,
        dependencies=(INTEGRATION_REF,) if declared_dependency else (),
    )
    return ComponentCatalog(
        components=(tool, integration),
        resolutions=(
            ComponentResolution(tool, True, "ready"),
            ComponentResolution(integration, True, "ready"),
        ),
    )


def _manifest(*, cardinality: str = "single") -> dict:
    return {
        "plugin": {"id": "web.search", "name": "Web Search"},
        "components": [
            {
                "id": "web-search",
                "type": "tool",
                "config_schema": {
                    "$schema": "https://json-schema.org/draft/2020-12/schema",
                    "type": "object",
                    "properties": {
                        "default_engines": {
                            "type": "array",
                            "items": {"type": "string", "enum": ["google", "bing", "duckduckgo"]},
                            "minItems": 1, "uniqueItems": True, "default": ["google"],
                            "x-bettervramd-action-argument": "engines",
                        },
                        "default_language": {
                            "type": "string", "default": "en",
                            "x-bettervramd-action-argument": "language",
                        },
                        "default_max_results": {
                            "type": "integer", "minimum": 1, "maximum": 100, "default": 10,
                            "x-bettervramd-action-argument": "max_results",
                        },
                        "default_time_range": {
                            "type": "string", "enum": ["Any time", "day", "week", "month", "year"], "default": "Any time",
                            "x-bettervramd-action-argument": "time_range",
                            "x-bettervramd-action-transform": "omit-any-time",
                        },
                    },
                    "additionalProperties": False,
                },
                "dependencies": [{
                    "plugin_id": INTEGRATION_REF.plugin_id,
                    "component_id": INTEGRATION_REF.component_id,
                }],
                "actions": [{
                    "id": "search",
                    "input_schema": {
                        "type": "object",
                        "properties": {
                            "query": {"type": "string"},
                            "engines": {"type": "array", "items": {"type": "string"}},
                            "language": {"type": "string"},
                            "max_results": {"type": "integer", "minimum": 1, "maximum": 100},
                            "time_range": {"type": "string", "enum": ["day", "week", "month", "year"]},
                        },
                        "required": ["query"],
                        "additionalProperties": False,
                    },
                    "integration": {
                        "plugin_id": INTEGRATION_REF.plugin_id,
                        "component_id": INTEGRATION_REF.component_id,
                        "tool": "web_search",
                    },
                }],
            },
            {
                "id": "searxng-mcp",
                "type": "integration",
                "integration_type": "mcp.stdio",
                "dependencies": [],
                "provides": [{
                    "id": "org.bettervramd.web-search.integration",
                    "kind": "integration",
                    "instances": {"cardinality": cardinality, "sharing": "shared"},
                }],
            },
        ],
    }


def _api(tmp_path: Path, *, cardinality: str = "single", declared_dependency: bool = True):
    api = object.__new__(BetterVRAMdAPI)
    manifest = _manifest(cardinality=cardinality)
    api._resolve_installed_plugin_manifest = lambda _plugin_id: manifest
    api._build_integration_component_catalog = lambda: _catalog(
        declared_dependency=declared_dependency
    )
    api.integration_config_store = IntegrationConfigStore(tmp_path / "integrations.json")
    registry = PluginRegistry(tmp_path / "registry.json")
    registry.register_installation("web.search", "0.2.5")
    api.plugin_config_store = PluginConfigStore(tmp_path / "plugin-config", registry)
    return api


def test_unbound_http_adapter_fails_closed_before_connection_or_network_use(tmp_path: Path):
    api = _api(tmp_path)
    manifest = api._resolve_installed_plugin_manifest("web.search")
    integration_component = next(
        item for item in manifest["components"]
        if item.get("id") == INTEGRATION_REF.component_id
    )
    integration_component["adapter_type"] = "http.api"
    calls = []
    api.integration_connections = SimpleNamespace(
        call_tool=lambda *args, **kwargs: calls.append((args, kwargs))
    )

    with pytest.raises(ActionAuthorizationError) as error:
        api._invoke_declared_tool_action(
            "web.search", "web-search", "search", {"query": "must not run"},
            conversation_id="chat-1",
        )

    assert error.value.code == "integration_adapter_unavailable"
    assert calls == []


def test_declared_tool_dispatch_creates_single_instance_and_holds_lease(tmp_path: Path):
    calls = []
    api = _api(tmp_path)

    def call_tool(*args, **kwargs):
        instance_ref = kwargs["instance_ref"]
        assert api.integration_config_store.usage_tracker.usage_count(instance_ref) == 1
        assert kwargs["config"] == {}
        assert kwargs["config_fingerprint"] == "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a"
        calls.append((args, kwargs))
        return {
            "isError": False,
            "content": [{"type": "text", "text": "search results"}],
        }

    api.integration_connections = SimpleNamespace(call_tool=call_tool)

    result = api._invoke_declared_tool_action(
        "web.search", "web-search", "search", {"query": "python"},
        conversation_id="chat-1",
    )

    ref = IntegrationInstanceRef(INTEGRATION_REF, "default")
    assert result["ok"] is True
    assert calls == [(("web.search", "searxng-mcp", "web_search", {
        "query": "python", "engines": ["google"], "language": "en", "max_results": 10,
    }), {
        "instance_ref": ref,
        "config": {},
        "config_fingerprint": "44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a",
    })]
    assert api.integration_config_store.usage_tracker.usage_count(ref) == 0
    records = api.integration_config_store.list_instances_for_component(
        _catalog(), INTEGRATION_REF
    )
    assert [record.instance.ref for record in records] == [ref]


def test_declared_tool_dispatch_fails_closed_for_undeclared_integration(tmp_path: Path):
    called = False
    api = _api(tmp_path, declared_dependency=False)

    def call_tool(*_args, **_kwargs):
        nonlocal called
        called = True
        return {"isError": False, "content": []}

    api.integration_connections = SimpleNamespace(bind_instance=lambda *_args: None, call_tool=call_tool)

    with pytest.raises(ActionAuthorizationError):
        api._invoke_declared_tool_action(
            "web.search", "web-search", "search", {"query": "python"},
            conversation_id="chat-1",
        )

    assert called is False


def test_declared_tool_dispatch_releases_lease_when_mcp_call_raises(tmp_path: Path):
    api = _api(tmp_path)

    def fail_call(*_args, **_kwargs):
        raise RuntimeError("MCP transport failed")

    api.integration_connections = SimpleNamespace(bind_instance=lambda *_args: None, call_tool=fail_call)

    with pytest.raises(ActionAuthorizationError, match="MCP transport failed"):
        api._invoke_declared_tool_action(
            "web.search", "web-search", "search", {"query": "python"},
            conversation_id="chat-1",
        )

    ref = IntegrationInstanceRef(INTEGRATION_REF, "default")
    assert api.integration_config_store.usage_tracker.usage_count(ref) == 0


def test_multiple_cardinality_without_configured_instance_fails_closed(tmp_path: Path):
    called = False
    api = _api(tmp_path, cardinality="multiple")

    def call_tool(*_args, **_kwargs):
        nonlocal called
        called = True
        return {"isError": False, "content": []}

    api.integration_connections = SimpleNamespace(bind_instance=lambda *_args: None, call_tool=call_tool)

    with pytest.raises(ActionAuthorizationError) as error:
        api._invoke_declared_tool_action(
            "web.search", "web-search", "search", {"query": "python"},
            conversation_id="chat-1",
        )

    assert error.value.code == "integration_instance_unavailable"
    assert called is False



def test_declared_tool_dispatch_applies_saved_search_settings(tmp_path: Path):
    calls = []
    api = _api(tmp_path)
    api.plugin_config_store.set_config("web.search", {
        "default_engines": ["bing", "duckduckgo"],
        "default_language": "pt",
        "default_max_results": 5,
        "default_time_range": "week",
    })
    api.integration_connections = SimpleNamespace(
        bind_instance=lambda *_args: None,
        call_tool=lambda *args, **kwargs: (
            calls.append((args, kwargs))
            or {"isError": False, "content": [{"type": "text", "text": "results"}]}
        ),
    )

    result = api._invoke_declared_tool_action(
        "web.search", "web-search", "search", {"query": "python"},
        conversation_id="chat-1",
    )

    assert result["ok"] is True
    assert calls[0][0] == (
        "web.search", "searxng-mcp", "web_search",
        {
            "query": "python",
            "engines": ["bing", "duckduckgo"],
            "language": "pt",
            "max_results": 5,
            "time_range": "week",
        },
    )


def test_model_search_arguments_override_toolbox_defaults(tmp_path: Path):
    calls = []
    api = _api(tmp_path)
    api.plugin_config_store.set_config("web.search", {
        "default_engine": "bing",
        "default_language": "pt",
        "default_max_results": 5,
        "default_time_range": "month",
    })
    api.integration_connections = SimpleNamespace(
        bind_instance=lambda *_args: None,
        call_tool=lambda *args, **kwargs: (
            calls.append((args, kwargs))
            or {"isError": False, "content": [{"type": "text", "text": "results"}]}
        ),
    )

    result = api._invoke_declared_tool_action(
        "web.search", "web-search", "search",
        {"query": "python", "engines": ["duckduckgo"], "max_results": 2},
        conversation_id="chat-1",
    )

    assert result["ok"] is True
    assert calls[0][0] == (
        "web.search", "searxng-mcp", "web_search",
        {
            "query": "python",
            "engines": ["duckduckgo"],
            "language": "pt",
            "max_results": 2,
            "time_range": "month",
        },
    )



@pytest.mark.parametrize(
    "config",
    [
        {"default_engines": ["not-a-searx-engine"]},
        {"default_max_results": 0},
        {"default_time_range": "decade"},
    ],
)
def test_toolbox_search_settings_are_validated_against_component_schema(
    tmp_path: Path, config: dict
):
    api = _api(tmp_path)
    context = object.__new__(ToolboxApplicationContext)
    context.plugin_config_store = api.plugin_config_store
    context.resolve_installed_plugin_manifest = (
        api._resolve_installed_plugin_manifest
    )

    with pytest.raises(PluginConfigError) as error:
        context.set_plugin_config("web.search", config)

    assert error.value.code == "invalid_config"


def test_declared_tool_dispatch_resolves_chat_overlay_before_connection_lookup(tmp_path: Path):
    calls = []
    api = _api(tmp_path)
    catalog = api._build_integration_component_catalog()
    ref = IntegrationInstanceRef(INTEGRATION_REF, "default")
    api.integration_config_store.put_instance(
        catalog, ref, "mcp.stdio", config={"endpoint": "https://base.example"}
    )
    api.integration_config_store.put_chat_config_overlay(
        catalog, ref, chat_id="chat-a",
        overlay={"endpoint": "https://chat-a.example"},
    )
    api.integration_config_store.put_chat_config_overlay(
        catalog, ref, chat_id="chat-b",
        overlay={"endpoint": "https://chat-b.example"},
    )

    def call_tool(*_args, **kwargs):
        calls.append((dict(kwargs["config"]), kwargs["config_fingerprint"]))
        return {
            "isError": False,
            "content": [{"type": "text", "text": "search results"}],
        }

    api.integration_connections = SimpleNamespace(call_tool=call_tool)

    for chat_id in ("chat-a", "chat-b", "chat-a"):
        result = api._invoke_declared_tool_action(
            "web.search", "web-search", "search", {"query": "python"},
            conversation_id=chat_id,
        )
        assert result["ok"] is True

    assert [config for config, _fingerprint in calls] == [
        {"endpoint": "https://chat-a.example"},
        {"endpoint": "https://chat-b.example"},
        {"endpoint": "https://chat-a.example"},
    ]
    assert calls[0][1] == calls[2][1]
    assert calls[0][1] != calls[1][1]
    stored = api.integration_config_store.list_instances_for_component(
        catalog, INTEGRATION_REF
    )
    assert len(stored) == 1
    assert stored[0].config == {"endpoint": "https://base.example"}



def test_chat_overlay_dispatch_uses_isolated_connection_identities(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    from vramd.plugins import integration_connections as connections_module
    from vramd.plugins.integration_connections import IntegrationConnectionManager

    starts = []
    calls = []

    class MockConnection:
        def __init__(self, process, *, stop_process):
            self.process = process
            self._stop_process = stop_process
            self.closed = False

        def _require_open(self):
            if self.closed:
                from vramd.plugins.integration_connections import IntegrationConnectionError
                raise IntegrationConnectionError("Integration connection is not running.")

        def call_tool(self, name, arguments):
            self._require_open()
            calls.append((self.process, name, dict(arguments)))
            return {
                "isError": False,
                "content": [{"type": "text", "text": self.process["config"]["endpoint"]}],
            }

        def close(self):
            if self.closed:
                return
            self.closed = True
            self._stop_process()

    monkeypatch.setattr(connections_module, "IntegrationConnection", MockConnection)

    def start_process(plugin_id, component_id, instance_ref, config, fingerprint):
        process = {
            "plugin_id": plugin_id,
            "component_id": component_id,
            "instance_ref": instance_ref,
            "config": dict(config),
            "fingerprint": fingerprint,
        }
        starts.append(process)
        return process

    def stop_process(plugin_id, component_id, instance_ref, fingerprint):
        stopped.append((plugin_id, component_id, instance_ref, fingerprint))

    stopped = []
    manager = IntegrationConnectionManager(
        start_process=start_process,
        stop_process=stop_process,
    )
    api = _api(tmp_path)
    catalog = api._build_integration_component_catalog()
    ref = IntegrationInstanceRef(INTEGRATION_REF, "default")
    api.integration_config_store.put_instance(
        catalog, ref, "mcp.stdio", config={"endpoint": "https://base.example"}
    )
    api.integration_config_store.put_chat_config_overlay(
        catalog, ref, chat_id="chat-a",
        overlay={"endpoint": "https://chat-a.example"},
    )
    api.integration_config_store.put_chat_config_overlay(
        catalog, ref, chat_id="chat-b",
        overlay={"endpoint": "https://chat-b.example"},
    )
    api.integration_connections = manager

    for chat_id in ("chat-a", "chat-b", "chat-a"):
        result = api._invoke_declared_tool_action(
            "web.search", "web-search", "search", {"query": "overlay identity"},
            conversation_id=chat_id,
        )
        assert result["ok"] is True
        assert result["result"]["content"][0]["text"] == f"https://{chat_id}.example"

    assert len(starts) == 2
    assert [item["config"]["endpoint"] for item in starts] == [
        "https://chat-a.example",
        "https://chat-b.example",
    ]
    assert [item[0] for item in calls] == [starts[0], starts[1], starts[0]]
    assert starts[0]["fingerprint"] != starts[1]["fingerprint"]
    assert starts[0]["instance_ref"] == starts[1]["instance_ref"] == ref
    expected_arguments = {
        "query": "overlay identity",
        "engines": ["google"],
        "language": "en",
        "max_results": 10,
    }
    assert calls[0][1:] == ("web_search", expected_arguments)
    assert calls[1][1:] == ("web_search", expected_arguments)
    assert calls[2][1:] == ("web_search", expected_arguments)
    assert api.integration_config_store.usage_tracker.usage_count(ref) == 0
    assert api.integration_config_store.list_instances_for_component(
        catalog, INTEGRATION_REF
    )[0].config == {"endpoint": "https://base.example"}

    manager.stop_all()
    assert len(stopped) == 2
