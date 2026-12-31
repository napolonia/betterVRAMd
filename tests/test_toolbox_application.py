from pathlib import Path
from types import SimpleNamespace

from vramd.plugins import toolbox_application as application_module


def test_application_composes_one_context_and_graph_without_starting_children(monkeypatch, tmp_path):
    constructed = {}

    class FakeContext:
        def __init__(self, config, **kwargs):
            constructed["context_config"] = config
            constructed["context_kwargs"] = kwargs
            self.registry = object()
            self.plugin_root = tmp_path / "plugins"
            self.installation_state_store = object()
            self.integration_config_store = object()
            self.credential_store_state = object()
            self.sandbox_policy_store = object()
            self.tool_operation_state = SimpleNamespace(
                lock=object(),
                active_operations={},
                force_shutdown_components=set(),
            )
            self.tool_operation_control = object()
            self.start_service_dependencies = lambda *_args: None
            self.stop_service_dependencies = lambda *_args: None
            self.resolve_tool_integration_instance = lambda **_kwargs: None
            self.get_auto_start_enabled = lambda: False
            self.get_plugin_config = lambda _plugin_id: {}
            self.review_tool_availability = lambda *_args: {}
            self.stop_integration_connection = lambda *_args: None
            self.stop_package_components = lambda _plugin_id: {}
            self.bound_graph = None

        def resolve_installed_plugin_manifest(self, _plugin_id):
            return {}

        def discover_installed_plugins(self, *_args):
            return SimpleNamespace(plugins=[])

        def bind_runtime_graph(self, graph):
            self.bound_graph = graph

    graph = object()

    def create_graph(**kwargs):
        constructed["graph_kwargs"] = kwargs
        return graph

    monkeypatch.setattr(application_module, "ToolboxApplicationContext", FakeContext)
    monkeypatch.setattr(application_module, "create_toolbox_runtime_graph", create_graph)
    config = SimpleNamespace(plugin_runtime_enabled=True)
    database_provider = lambda: object()
    discovery = lambda *_args: SimpleNamespace(plugins=[])

    application = application_module.create_toolbox_application(
        config,
        conversation_database_provider=database_provider,
        discover_plugins=discovery,
        python_executable="/test/python",
        application_package=tmp_path / "application",
        runtime_roots=(tmp_path / "runtime-a", tmp_path / "runtime-b"),
    )

    context = application.context
    kwargs = constructed["graph_kwargs"]
    assert constructed["context_config"] is config
    assert constructed["context_kwargs"] == {
        "discover_plugins": discovery,
        "conversation_database_provider": database_provider,
    }
    assert application.runtime_graph is graph
    assert context.bound_graph is graph
    assert kwargs["registry"] is context.registry
    assert kwargs["plugin_root"] == context.plugin_root
    assert kwargs["installation_state_store"] is context.installation_state_store
    assert kwargs["integration_config_store"] is context.integration_config_store
    assert kwargs["credential_store_state"] is context.credential_store_state
    assert kwargs["sandbox_policy_store"] is context.sandbox_policy_store
    assert kwargs["plugin_runtime_enabled"] is True
    assert kwargs["python_executable"] == "/test/python"
    assert kwargs["application_package"] == tmp_path / "application"
    assert kwargs["runtime_roots"] == (
        tmp_path / "runtime-a", tmp_path / "runtime-b"
    )
    assert kwargs["tool_operations_lock"] is context.tool_operation_state.lock
    assert kwargs["active_tool_operations"] is context.tool_operation_state.active_operations
    assert kwargs["force_shutdown_components"] is context.tool_operation_state.force_shutdown_components
    assert kwargs["tool_operation_control"] is context.tool_operation_control
    assert kwargs["resolve_plugin_manifest"].__self__ is context
    assert kwargs["discover_plugins"].__self__ is context
