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
