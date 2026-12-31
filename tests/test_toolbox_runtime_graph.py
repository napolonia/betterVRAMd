from pathlib import Path
from types import SimpleNamespace

from vramd.plugins import toolbox_runtime_graph as graph_module


def _graph_args():
    config = SimpleNamespace(
        plugin_data_directory=Path("/tmp/plugin-data"),
        plugin_workspace_directory=Path("/tmp/plugin-workspaces"),
        plugin_cgroup_root=None,
    )
    registry = object()
    plugin_root = Path("/tmp/plugins")
    state_store = object()
    integration_config_store = object()
    credential_store_state = SimpleNamespace(get_or_create=lambda: object())
    sandbox_policy_store = object()
    operations_lock = object()
    active_operations = {}
    shutdown_components = set()
    callbacks = {
        "start_service_dependencies": lambda *_args: None,
        "stop_service_dependencies": lambda *_args: None,
        "resolve_tool_integration_instance": lambda **kwargs: kwargs,
        "resolve_plugin_manifest": lambda _plugin_id: {},
        "discover_plugins": lambda *_args: SimpleNamespace(plugins=[]),
        "get_auto_start_enabled": lambda: False,
        "get_plugin_config": lambda _plugin_id: {},
        "review_tool_availability": lambda *_args: {},
        "tool_operations_lock": operations_lock,
        "active_tool_operations": active_operations,
        "force_shutdown_components": shutdown_components,
        "tool_operation_control": SimpleNamespace(
            force_quit_plugin_action=lambda *_args: None,
            read_tool_event=lambda _operation_id: None,
        ),
        "stop_integration_connection": lambda *_args: None,
        "stop_package_components": lambda _plugin_id: {},
    }
    return {
        "config": config,
        "registry": registry,
        "plugin_root": plugin_root,
        "installation_state_store": state_store,
        "integration_config_store": integration_config_store,
        "credential_store_state": credential_store_state,
        "sandbox_policy_store": sandbox_policy_store,
        "plugin_runtime_enabled": False,
        "python_executable": "/usr/bin/python3",
        "application_package": Path("/tmp/app"),
        "runtime_roots": (Path("/usr"),),
        **callbacks,
    }


def test_runtime_graph_builds_one_shared_process_and_dependency_graph(monkeypatch):
    constructed = {}

    class FakeManagedComponentRuntime:
        def __init__(self, **kwargs):
            constructed["managed"] = kwargs
            self.kwargs = kwargs
            self.launcher = None
            self.service_runtime = None

    class FakeCatalog:
        def __init__(self, **kwargs):
            constructed["catalog"] = kwargs
            self.kwargs = kwargs

        def build(self):
            return self

    class FakeIntegrationProcessRuntime:
        def __init__(self, **kwargs):
            constructed["integration"] = kwargs
            self.kwargs = kwargs
            self.connection_manager = None

        @staticmethod
        def consumer_id(*_args, **_kwargs):
            return "consumer"

        def create_connection_manager(self):
            self.connection_manager = object()
            constructed["connection_manager"] = self.connection_manager
            return self.connection_manager

    class FakeMCPAdapter:
        def __init__(self, connection_manager):
            self.connection_manager = connection_manager

    class FakeAdapterRegistry:
        def __init__(self, *, mcp_adapter):
            self.mcp_adapter = mcp_adapter

    class FakePluginRuntime:
        @classmethod
        def from_application(cls, **kwargs):
            constructed["plugin_runtime"] = kwargs
            return object()

    class FakeToolboxRuntime:
        def __init__(self, **kwargs):
            constructed["toolbox"] = kwargs
            self.kwargs = kwargs
            self.component_plugins_started = set()
            self.component_plugin_start_failures = {}
            self.component_service_consumers_started = set()

    monkeypatch.setattr(graph_module, "ManagedComponentRuntime", FakeManagedComponentRuntime)
    monkeypatch.setattr(graph_module, "IntegrationComponentCatalog", FakeCatalog)
    monkeypatch.setattr(graph_module, "IntegrationProcessRuntime", FakeIntegrationProcessRuntime)
    monkeypatch.setattr(graph_module, "MCPStdioIntegrationAdapter", FakeMCPAdapter)
    monkeypatch.setattr(graph_module, "IntegrationAdapterRegistry", FakeAdapterRegistry)
    monkeypatch.setattr(graph_module, "PluginRuntimeService", FakePluginRuntime)
    monkeypatch.setattr(graph_module, "ToolboxApplicationRuntime", FakeToolboxRuntime)

    args = _graph_args()
    graph = graph_module.create_toolbox_runtime_graph(**args)

    assert graph.process_state.lock is constructed["managed"]["process_lock"]
    assert graph.process_state is constructed["integration"]["process_state"]
    assert graph.managed_component_runtime is constructed["catalog"]["managed_component_runtime"]
    assert graph.managed_component_runtime is constructed["integration"]["managed_component_runtime"]
    assert graph.integration_config_store is args["integration_config_store"]
    assert graph.integration_config_store is constructed["integration"]["config_store"]
    assert graph.integration_connections is graph.integration_process_runtime.connection_manager
    assert graph.integration_adapters.mcp_adapter.connection_manager is graph.integration_connections
    assert graph.toolbox_application_runtime.kwargs["integration_process_runtime"] is graph.integration_process_runtime
    assert graph.toolbox_application_runtime.kwargs["integration_connections"] is graph.integration_connections
    assert graph.toolbox_application_runtime.kwargs["plugin_runtime"] is graph.plugin_runtime_service
    assert graph.toolbox_application_runtime.kwargs["tool_operations_lock"] is args["tool_operations_lock"]
    assert graph.toolbox_application_runtime.kwargs["active_tool_operations"] is args["active_tool_operations"]
    assert graph.toolbox_application_runtime.kwargs["force_shutdown_components"] is args["force_shutdown_components"]
    assert "start_tool_components" not in graph.toolbox_application_runtime.kwargs
    catalog_builder = graph.toolbox_application_runtime.kwargs["build_component_catalog"]
    assert catalog_builder.__self__ is graph.integration_component_catalog
    resolved = graph.toolbox_application_runtime.kwargs["resolve_tool_integration_instance"](
        tool_plugin_id="tool",
        tool_component_id="search",
    )
    assert resolved["catalog"] is graph.integration_component_catalog
    assert resolved["tool_plugin_id"] == "tool"
    assert constructed["plugin_runtime"]["registry"] is args["registry"]
    assert constructed["plugin_runtime"]["policy_store"] is args["sandbox_policy_store"]
    assert graph.managed_component_runtime.launcher is None
    assert graph.managed_component_runtime.service_runtime is None


def test_runtime_graph_rejects_non_boolean_plugin_runtime_setting():
    args = _graph_args()
    args["plugin_runtime_enabled"] = 1
    try:
        graph_module.create_toolbox_runtime_graph(**args)
    except ValueError as exc:
        assert "plugin_runtime_enabled" in str(exc)
    else:
        raise AssertionError("non-boolean plugin runtime setting was accepted")



def _shutdown_graph(events, *, active=None, barriers=None, integration_failure=None):
    import threading

    class PluginRuntime:
        def stop_all(self):
            events.append("plugins")

        def snapshot(self):
            return {"plugins": {"sample.plugin": {}}}

        def is_active(self, _plugin_id):
            return False

    class Connections:
        def stop_all(self):
            events.append("connections")

    class IntegrationRuntime:
        def stop_all(self):
            events.append("integrations")
            if integration_failure is not None:
                raise RuntimeError(integration_failure)

    class Services:
        def stop_all(self):
            events.append("services")

    application_runtime = SimpleNamespace(
        tool_operations_lock=threading.RLock(),
        active_tool_operations={} if active is None else active,
        force_shutdown_components=set() if barriers is None else barriers,
    )
    return graph_module.ToolboxRuntimeGraph(
        process_state=SimpleNamespace(processes={}, lock=threading.RLock()),
        managed_component_runtime=SimpleNamespace(service_runtime=Services()),
        integration_config_store=object(),
        integration_component_catalog=object(),
        integration_process_runtime=IntegrationRuntime(),
        integration_connections=Connections(),
        integration_adapters=object(),
        plugin_runtime_service=PluginRuntime(),
        toolbox_application_runtime=application_runtime,
    )


def test_runtime_graph_shutdown_stops_children_in_dependency_order():
    events = []
    graph = _shutdown_graph(events)

    graph.shutdown()

    assert events == ["plugins", "connections", "integrations", "services"]


def test_runtime_graph_shutdown_refuses_active_tool_operations_before_stopping_children():
    events = []
    graph = _shutdown_graph(
        events,
        active={"operation-1": {"plugin_id": "sample.plugin", "component_id": "tool"}},
    )

    try:
        graph.shutdown()
    except RuntimeError as exc:
        assert "Tool operations are active" in str(exc)
    else:
        raise AssertionError("shutdown accepted an active Tool operation")

    assert events == []


def test_runtime_graph_shutdown_refuses_force_shutdown_barrier_before_stopping_children():
    events = []
    graph = _shutdown_graph(events, barriers={"sample.plugin/tool"})

    try:
        graph.shutdown()
    except RuntimeError as exc:
        assert "Force Shutdown is in progress" in str(exc)
    else:
        raise AssertionError("shutdown accepted an active Force Shutdown barrier")

    assert events == []


def test_runtime_graph_shutdown_does_not_stop_services_after_integration_failure():
    events = []
    graph = _shutdown_graph(events, integration_failure="child could not be reaped")

    try:
        graph.shutdown()
    except RuntimeError as exc:
        assert "child could not be reaped" in str(exc)
    else:
        raise AssertionError("shutdown ignored an Integration cleanup failure")

    assert events == ["plugins", "connections", "integrations"]
