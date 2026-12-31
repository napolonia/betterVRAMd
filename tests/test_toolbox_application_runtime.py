from __future__ import annotations

from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from vramd.plugins.components import ComponentRef
from vramd.plugins.integrations import IntegrationInstanceRef
from vramd.plugins.toolbox_application_runtime import ToolboxApplicationRuntime


def _runtime(*, operation_available=True, package_runtime=False):
    events = []
    tool_manifest = {
        "components": [{
            "id": "search",
            "type": "tool",
            "actions": [{
                "id": "search",
                "integration": {
                    "plugin_id": "provider.package",
                    "component_id": "search",
                    "tool": "web_search",
                },
            }],
        }],
    }
    if package_runtime:
        tool_manifest["runtime"] = {"kind": "python"}
    integration_manifest = {
        "components": [{
            "id": "search",
            "type": "integration",
            "adapter_type": "mcp.stdio",
        }],
    }
    installed = SimpleNamespace(
        status="installed",
        entry=SimpleNamespace(plugin_id="consumer.package"),
        manifest=tool_manifest,
    )
    instance_ref = IntegrationInstanceRef(
        ComponentRef("provider.package", "search"), "default"
    )
    catalog = object()

    class Connections:
        def connect_with_status(self, *_args, **_kwargs):
            events.append("connect")
            tools = [{"name": "web_search"}] if operation_available else []
            return SimpleNamespace(tools=tools), True

        def stop(self, *_args, **_kwargs):
            events.append("integration-stop")

    class ConfigStore:
        def resolve_effective_config(self, *_args, **_kwargs):
            return {"region": "eu"}

        def effective_config_fingerprint(self, _config):
            return "a" * 64

        def lease_instance(self, *_args, **_kwargs):
            return nullcontext()

    class PluginRuntime:
        def start(self, _plugin_id):
            events.append("package-start")
            return {"state": "running"}

        def stop(self, _plugin_id):
            events.append("package-stop")
            return {"state": "stopped"}

        def snapshot(self):
            return {"plugins": {}}

    class IntegrationProcessRuntime:
        def has_active_process(self, *_args):
            return False

    runtime = ToolboxApplicationRuntime(
        registry=object(),
        plugin_root=object(),
        plugin_runtime=PluginRuntime(),
        integration_process_runtime=IntegrationProcessRuntime(),
        integration_adapters=SimpleNamespace(
            resolve=lambda _kind: SimpleNamespace(
                adapter=object(), execution_mode="managed_process"
            )
        ),
        integration_connections=Connections(),
        integration_config_store=ConfigStore(),
        start_service_dependencies=lambda *_args: events.append("service-start"),
        stop_service_dependencies=lambda *_args: events.append("service-stop"),
        resolve_tool_integration_instance=lambda **_kwargs: (catalog, instance_ref),
        resolve_plugin_manifest=lambda _plugin_id: integration_manifest,
        discover_plugins=lambda _registry, _root: SimpleNamespace(plugins=[installed]),
    )
    return runtime, events


def test_component_start_preserves_service_before_integration_and_package_order():
    runtime, events = _runtime(package_runtime=True)

    result = runtime.start_plugin_components("consumer.package")

    assert events == ["service-start", "connect", "package-start"]
    assert result["state"] == "running"
    assert result["components"][0]["instance_id"] == "default"
    assert result["runtime"] == {"state": "running"}
    assert runtime.component_plugins_started == {"consumer.package"}
    assert runtime.component_service_consumers_started == {("provider.package", "search")}


def test_component_start_failure_rolls_back_new_integration_and_service_dependencies():
    runtime, events = _runtime(operation_available=False)

    with pytest.raises(RuntimeError, match="does not provide declared operation"):
        runtime.start_plugin_components("consumer.package")

    assert events == [
        "service-start",
        "connect",
        "integration-stop",
        "service-stop",
    ]
    assert runtime.component_plugins_started == set()
    assert runtime.component_service_consumers_started == set()
    assert "consumer.package" in runtime.component_plugin_start_failures


def test_component_stop_preserves_package_then_integration_then_service_order():
    runtime, events = _runtime(package_runtime=True)
    runtime.component_plugins_started.add("consumer.package")
    runtime.component_service_consumers_started.add(("provider.package", "search"))

    result = runtime.stop_plugin_components("consumer.package")

    assert events == ["package-stop", "integration-stop", "service-stop"]
    assert result == {
        "plugin_id": "consumer.package",
        "state": "stopped",
        "runtime": {"state": "stopped"},
    }
    assert runtime.component_plugins_started == set()
    assert runtime.component_service_consumers_started == set()


def test_runtime_snapshot_combines_package_and_component_process_state():
    runtime, _events = _runtime()
    runtime.component_plugins_started.add("consumer.package")
    runtime.component_plugin_start_failures["consumer.package"] = "previous failure"

    snapshot = runtime.plugin_runtime_snapshot()

    assert snapshot["plugins"]["consumer.package"] == {
        "state": "running",
        "failure": "previous failure",
        "cleanup_pending": False,
    }



def test_tool_dependency_review_reports_nested_selection_and_activation_readiness():
    runtime, _events = _runtime()
    tool_ref = ComponentRef("consumer.package", "search")
    integration_ref = ComponentRef("provider.package", "search")
    service_ref = ComponentRef("service.package", "database")

    def record(name, kind, dependencies=()):
        return SimpleNamespace(
            component_name=name,
            component_type=kind,
            dependencies=tuple(dependencies),
        )

    records = {
        tool_ref: SimpleNamespace(
            component=record("Search", "tool", (integration_ref,)),
            status="blocked",
            error=None,
        ),
        integration_ref: SimpleNamespace(
            component=record("Web Search", "integration", (service_ref,)),
            status="ready",
            error=None,
        ),
        service_ref: SimpleNamespace(
            component=record("Database", "service"),
            status="ready",
            error=None,
        ),
    }

    class Catalog:
        def get(self, ref):
            return records.get(ref)

    class SelectionStore:
        def resolve_selection(self, _catalog, *, tool, integration, chat_id):
            assert tool == tool_ref
            assert integration == integration_ref
            assert chat_id == "chat-1"
            return SimpleNamespace(
                status="selected",
                source="global",
                selected=SimpleNamespace(instance_id="primary"),
                error=None,
            )

    runtime.build_component_catalog = Catalog
    runtime.integration_config_store = SelectionStore()
    result = runtime.tool_dependency_review(
        "consumer.package",
        "search",
        {"dependencies": [{"plugin_id": "provider.package", "component_id": "search"}]},
        "chat-1",
    )

    assert result["ready"] is False
    assert result["activation_ready"] is True
    assert result["selection_ready"] is True
    assert result["selection_required"] is True
    assert result["selection_status"] == "selected"
    integration = result["details"][0]
    assert integration["selection"] == {
        "status": "selected",
        "source": "global",
        "instance_id": "primary",
        "error": None,
    }
    assert integration["blockers"][0]["name"] == "Database"


def test_tool_dependency_review_fails_closed_when_catalog_is_unavailable():
    runtime, _events = _runtime()
    runtime.build_component_catalog = lambda: (_ for _ in ()).throw(RuntimeError("offline"))

    result = runtime.tool_dependency_review(
        "consumer.package", "search", {"dependencies": ["declared"]}, None
    )

    assert result["ready"] is False
    assert result["selection_ready"] is False
    assert result["details"] == [{
        "status": "unavailable",
        "error": "component_catalog_unavailable",
        "blockers": [],
    }]


def test_auto_start_uses_installation_scoped_availability_and_isolates_failures():
    runtime, _events = _runtime()
    calls = []
    runtime.get_auto_start_enabled = lambda: True
    runtime.get_plugin_config = lambda _plugin_id: {
        "bettervramd_auto_start_tools": {"search": True}
    }
    runtime.review_tool_availability = lambda plugin_id, component_id: {
        "global_enabled": plugin_id == "consumer.package" and component_id == "search"
    }

    def start(plugin_id, *, tool_component_ids=None, **_kwargs):
        calls.append((plugin_id, tool_component_ids))
        raise RuntimeError("Integration is unavailable")

    runtime.start_plugin_components = start
    runtime.start_auto_start_tools()
    assert calls == [("consumer.package", ["search"])]
    assert runtime.component_plugin_start_failures["consumer.package"] == (
        "Auto-start failures: search: Integration is unavailable"
    )


def test_auto_start_master_switch_prevents_discovery():
    runtime, _events = _runtime()
    runtime.get_auto_start_enabled = lambda: False
    runtime.discover_plugins = lambda *_args: pytest.fail("discovery must not run")
    runtime.start_auto_start_tools()
