from pathlib import Path
from types import SimpleNamespace

import pytest

from vramd.plugins import toolbox_application_context as context_module


def test_application_context_owns_canonical_stores_and_policy_services(monkeypatch, tmp_path):
    constructed = {}

    class FakeRegistry:
        def get_entry(self, _plugin_id):
            return None

    class FakeStore:
        def __init__(self, *args, **kwargs):
            constructed.setdefault(type(self).__name__, []).append((args, kwargs))

    class FakePluginConfigStore(FakeStore):
        pass

    class FakeInstallationStateStore(FakeStore):
        pass

    class FakeSandboxPolicyStore(FakeStore):
        pass

    class FakeIntegrationConfigStore(FakeStore):
        pass

    class FakeApprovalStore(FakeStore):
        pass

    class FakeAvailabilityStore(FakeStore):
        pass

    class FakeSummaryStore(FakeStore):
        pass

    class FakeCredentialState:
        def __init__(self, registry):
            self.registry = registry
            self.value = None

    class FakeAuthorizationService:
        def __init__(self, **kwargs):
            constructed["authorization"] = kwargs

    class FakeAvailabilityService:
        def __init__(self, *args, **kwargs):
            constructed["availability"] = (args, kwargs)

    monkeypatch.setattr(context_module, "PluginRegistry", FakeRegistry)
    monkeypatch.setattr(context_module, "default_plugin_root", lambda: tmp_path / "plugins")
    monkeypatch.setattr(context_module, "InstallationManagerStateStore", FakeInstallationStateStore)
    monkeypatch.setattr(context_module, "PluginConfigStore", FakePluginConfigStore)
    monkeypatch.setattr(context_module, "SandboxPolicyStore", FakeSandboxPolicyStore)
    monkeypatch.setattr(context_module, "IntegrationCredentialStoreState", FakeCredentialState)
    monkeypatch.setattr(context_module, "IntegrationConfigStore", FakeIntegrationConfigStore)
    monkeypatch.setattr(context_module, "ActionApprovalStore", FakeApprovalStore)
    monkeypatch.setattr(context_module, "ToolAvailabilityStore", FakeAvailabilityStore)
    monkeypatch.setattr(context_module, "ToolSummaryPreferenceStore", FakeSummaryStore)
    monkeypatch.setattr(context_module, "ActionAuthorizationService", FakeAuthorizationService)
    monkeypatch.setattr(context_module, "ToolAvailabilityService", FakeAvailabilityService)

    authorized = lambda _plugin_id, _component_id: True
    dependency_review = lambda *_args: {"ready": True}
    runtime_ready = lambda *_args: True
    class FakeConversationDatabase:
        def get_tool_event(self, operation_id):
            return {"operation_id": operation_id}

    database = FakeConversationDatabase()
    context = context_module.ToolboxApplicationContext(
        SimpleNamespace(plugin_data_directory=tmp_path / "data"),
        any_chat_authorized=authorized,
        dependency_review=dependency_review,
        runtime_ready=runtime_ready,
        conversation_database_provider=lambda: database,
    )

    assert context.tool_operation_control.state is context.tool_operation_state
    assert context.tool_operation_control.read_tool_event("event-1") == {
        "operation_id": "event-1"
    }
    assert context.credential_store_state.registry is context.registry
    config_store_args, config_store_kwargs = constructed["FakePluginConfigStore"][0]
    assert config_store_kwargs["registry"] is context.registry
    assert constructed["authorization"]["manifest_resolver"].__self__ is context
    assert constructed["authorization"]["manifest_resolver"].__func__ is context_module.ToolboxApplicationContext.resolve_installed_plugin_manifest
    assert constructed["authorization"]["any_chat_authorized"] is authorized
    args, kwargs = constructed["availability"]
    assert args[0] is context.tool_availability_store
    assert args[1].__self__ is context
    assert args[1].__func__ is context_module.ToolboxApplicationContext.resolve_installed_plugin_manifest
    assert kwargs["dependency_review"] is dependency_review
    assert kwargs["runtime_ready"] is runtime_ready
    assert kwargs["installation_identity"]("missing") == "unregistered"
    assert context.plugin_root == tmp_path / "plugins"
    assert context.discover_plugins is None

    manifest = {
        "components": [
            {
                "id": "sample-integration",
                "type": "integration",
                "provides": [
                    {"kind": "integration", "instances": {"cardinality": "single"}}
                ],
            }
        ]
    }
    installed = SimpleNamespace(
        entry=SimpleNamespace(plugin_id="sample"),
        manifest=manifest,
    )
    monkeypatch.setattr(
        context_module,
        "discover_installed_plugins",
        lambda registry, root: SimpleNamespace(plugins=(installed,)),
    )

    assert context.resolve_installed_plugin_manifest("sample") is manifest

    from vramd.plugins.components import ComponentRef

    integration_ref = ComponentRef("sample", "sample-integration")
    catalog_component = SimpleNamespace(ref=integration_ref, integration_type="sample.type")
    catalog = SimpleNamespace(
        components=(catalog_component,),
        get=lambda ref: object() if ref == integration_ref else None,
    )
    selected = object()
    selection_calls = {}

    class FakeIntegrationConfigStore:
        def list_instances_for_component(self, _catalog, _ref):
            return []

        def put_instance(self, _catalog, ref, integration_type):
            selection_calls["created"] = (ref, integration_type)

        def resolve_selection(self, _catalog, **kwargs):
            selection_calls["selection"] = kwargs
            return SimpleNamespace(status="selected", selected=selected)

    context.integration_config_store = FakeIntegrationConfigStore()
    resolved_catalog, resolved = context.resolve_tool_integration_instance(
        catalog=catalog,
        tool_plugin_id="tool",
        tool_component_id="search",
        integration_plugin_id="sample",
        integration_component_id="sample-integration",
        conversation_id="chat-1",
        instance_override_id="custom",
    )
    assert resolved_catalog is catalog
    assert resolved is selected
    assert selection_calls["created"][0].instance_id == "default"
    assert selection_calls["created"][1] == "sample.type"
    assert selection_calls["selection"]["tool"] == ComponentRef("tool", "search")
    assert selection_calls["selection"]["chat_id"] == "chat-1"
    assert selection_calls["selection"]["chat_override"].instance_id == "custom"

    def discovery_failure(_registry, _root):
        raise context_module.PluginDiscoveryError("unsafe_root", "unsafe root")

    monkeypatch.setattr(context_module, "discover_installed_plugins", discovery_failure)
    with pytest.raises(context_module.ActionAuthorizationError) as error:
        context.resolve_installed_plugin_manifest("sample")
    assert error.value.code == "plugin_manifest_unavailable"


def test_application_context_uses_one_data_root_for_tool_policy_stores(monkeypatch, tmp_path):
    paths = []

    class FakeStore:
        def __init__(self, path):
            paths.append(Path(path))

    monkeypatch.setattr(context_module, "PluginRegistry", lambda: object())
    monkeypatch.setattr(context_module, "default_plugin_root", lambda: tmp_path / "plugins")
    monkeypatch.setattr(context_module, "InstallationManagerStateStore", lambda: object())
    monkeypatch.setattr(context_module, "PluginConfigStore", lambda **_kwargs: object())
    monkeypatch.setattr(context_module, "SandboxPolicyStore", lambda: object())
    monkeypatch.setattr(
        context_module,
        "IntegrationCredentialStoreState",
        lambda _registry: SimpleNamespace(value=None),
    )
    monkeypatch.setattr(context_module, "IntegrationConfigStore", lambda: object())
    monkeypatch.setattr(context_module, "ActionApprovalStore", FakeStore)
    monkeypatch.setattr(context_module, "ToolAvailabilityStore", FakeStore)
    monkeypatch.setattr(context_module, "ToolSummaryPreferenceStore", FakeStore)
    monkeypatch.setattr(
        context_module,
        "ActionAuthorizationService",
        lambda **_kwargs: object(),
    )
    monkeypatch.setattr(
        context_module,
        "ToolAvailabilityService",
        lambda *_args, **_kwargs: object(),
    )

    root = tmp_path / "toolbox-data"
    context_module.ToolboxApplicationContext(
        SimpleNamespace(plugin_data_directory=root),
        any_chat_authorized=lambda *_args: True,
        dependency_review=lambda *_args: {},
        runtime_ready=lambda *_args: True,
    )

    assert paths == [
        root / "action-approvals.sqlite3",
        root / "tool-availability.sqlite3",
        root / "tool-summary-preferences.sqlite3",
    ]


def test_application_context_owns_runtime_policy_callbacks():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    calls = []

    class Availability:
        def any_chat_authorized(self, plugin_id, component_id):
            return (plugin_id, component_id) == ("sample", "tool")

    class PluginRuntime:
        def status(self, plugin_id):
            return {"state": "running" if plugin_id == "sample" else "sleeping"}

    class ApplicationRuntime:
        def tool_dependency_review(self, *args):
            calls.append(args)
            return {"ready": True, "selected": "instance-1"}

    context.tool_availability = Availability()
    context.runtime_graph = SimpleNamespace(
        plugin_runtime_service=PluginRuntime(),
        toolbox_application_runtime=ApplicationRuntime(),
    )

    assert context.any_chat_authorized("sample", "tool") is True
    assert context.any_chat_authorized("sample", "other") is False
    manifest = {"runtime": {"entrypoint": "server.py"}}
    assert context.runtime_ready("sample", "tool", manifest, {}) is True
    assert context.runtime_ready("other", "tool", manifest, {}) is False
    assert context.runtime_ready("sample", "tool", {}, {}) is True
    review = context.dependency_review("sample", "tool", {"name": "search"}, "chat-1")
    assert review == {"ready": True, "selected": "instance-1"}
    assert calls == [("sample", "tool", {"name": "search"}, "chat-1")]

    context.runtime_graph = None
    assert context.runtime_ready("sample", "tool", manifest, {}) is False
    assert context.dependency_review("sample", "tool", {}, None) == {
        "ready": False,
        "reason": "runtime_unavailable",
    }


def test_application_context_supplies_runtime_graph_callbacks():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    calls = []

    class Store:
        def get_auto_start_enabled(self):
            return True

        def get_config(self, plugin_id):
            return {"plugin": plugin_id}

    class Availability:
        def review(self, plugin_id, component_id):
            return {"plugin_id": plugin_id, "component_id": component_id}

    class ManagedRuntime:
        def start_service_dependencies(self, plugin_id, component_id):
            calls.append(("start_service", plugin_id, component_id))
            return {"service": "started"}

        def stop_service_dependencies(self, plugin_id, component_id):
            calls.append(("stop_service", plugin_id, component_id))

    class Connections:
        def stop(self, plugin_id, component_id):
            calls.append(("stop_integration", plugin_id, component_id))

    class ApplicationRuntime:
        def stop_plugin_components(self, plugin_id):
            calls.append(("stop_package", plugin_id))
            return {"plugin_id": plugin_id, "state": "stopped"}

    context.tool_availability_store = Store()
    context.plugin_config_store = Store()
    context.tool_availability = Availability()
    context.runtime_graph = SimpleNamespace(
        managed_component_runtime=ManagedRuntime(),
        integration_connections=Connections(),
        toolbox_application_runtime=ApplicationRuntime(),
    )

    assert context.get_auto_start_enabled() is True
    assert context.get_plugin_config("sample") == {"plugin": "sample"}
    assert context.review_tool_availability("sample", "tool") == {
        "plugin_id": "sample", "component_id": "tool"
    }
    assert context.start_service_dependencies("sample", "integration") == {
        "service": "started"
    }
    context.stop_service_dependencies("sample", "integration")
    context.stop_integration_connection("sample", "integration")
    assert context.stop_package_components("sample") == {
        "plugin_id": "sample", "state": "stopped"
    }
    assert calls == [
        ("start_service", "sample", "integration"),
        ("stop_service", "sample", "integration"),
        ("stop_integration", "sample", "integration"),
        ("stop_package", "sample"),
    ]


def test_application_context_runtime_callbacks_fail_closed_without_graph():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    context.runtime_graph = None

    with pytest.raises(RuntimeError, match="Managed Component Runtime"):
        context.start_service_dependencies("sample", "integration")
    with pytest.raises(RuntimeError, match="Managed Component Runtime"):
        context.stop_service_dependencies("sample", "integration")
    with pytest.raises(RuntimeError, match="Integration connection runtime"):
        context.stop_integration_connection("sample", "integration")
    with pytest.raises(RuntimeError, match="Toolbox application runtime"):
        context.stop_package_components("sample")


def test_application_context_resolves_integration_component_for_configuration():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    component = {
        "id": "sample.integration",
        "type": "integration",
        "integration_type": "mcp.stdio",
        "provides": [
            {"kind": "integration", "instances": {"cardinality": "multiple"}}
        ],
    }
    context.resolve_installed_plugin_manifest = lambda _plugin_id: {
        "components": [component]
    }
    ref = context_module.ComponentRef("sample.plugin", "sample.integration")

    class Catalog:
        def get(self, requested):
            assert requested == ref
            return SimpleNamespace(
                component=SimpleNamespace(
                    component_type="integration",
                    integration_type="mcp.stdio",
                ),
                enabled=True,
                status="ready",
            )

    context.runtime_graph = SimpleNamespace(
        integration_component_catalog=SimpleNamespace(build=lambda: Catalog())
    )

    catalog, resolved, component_ref, integration_type, cardinality = (
        context.resolve_integration_instance_component(
            "sample.plugin", "sample.integration"
        )
    )
    assert resolved is component
    assert component_ref == ref
    assert integration_type == "mcp.stdio"
    assert cardinality == "multiple"
    assert isinstance(catalog, Catalog)


def test_application_context_owns_global_integration_instance_crud():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    component_ref = context_module.ComponentRef("sample.plugin", "sample.integration")
    instance_ref = context_module.IntegrationInstanceRef(component_ref, "personal")
    resolution = SimpleNamespace(
        component=SimpleNamespace(ref=component_ref, adapter_type="http.api"),
        status="ready", enabled=True, error=None, blockers=(),
    )

    class Catalog:
        resolutions = [resolution]

        def get(self, ref):
            assert ref == component_ref
            return resolution

    catalog = Catalog()
    stored = {}

    def record(config, enabled):
        return SimpleNamespace(
            instance=SimpleNamespace(
                ref=instance_ref, integration_type="mcp.stdio", enabled=enabled
            ),
            config=dict(config), config_valid=True,
            config_needs_migration=False, config_issues=(),
        )

    class Store:
        def list_instances_for_component(self, _catalog, ref, *, require_ready=True):
            assert ref == component_ref
            return (stored["record"],) if "record" in stored else ()

        def put_instance(self, _catalog, ref, integration_type, **kwargs):
            assert ref == instance_ref
            assert integration_type == "mcp.stdio"
            stored["record"] = record(kwargs["config"], kwargs["enabled"])
            stored["put_kwargs"] = kwargs
            return stored["record"]

        def remove_instance(self, ref):
            assert ref == instance_ref
            stored["removed"] = True
            return True

    context.integration_config_store = Store()
    context.runtime_graph = SimpleNamespace(
        integration_component_catalog=SimpleNamespace(build=lambda: catalog)
    )
    context.resolve_integration_instance_component = lambda *_args, **_kwargs: (
        catalog,
        {"adapter_type": "http.api"},
        component_ref,
        "mcp.stdio",
        "multiple",
    )
    context.resolve_installed_plugin_manifest = lambda _plugin_id: {
        "components": [{"id": "sample.integration", "type": "integration"}]
    }

    created = context.create_integration_instance(
        "sample.plugin", "sample.integration", "personal", {"region": "eu"}, True
    )
    assert created["adapter_type"] == "http.api"
    assert created["config"] == {"region": "eu"}
    assert stored["put_kwargs"]["require_ready"] is False

    inventory = context.list_integration_instances(
        "sample.plugin", "sample.integration"
    )
    assert inventory["readiness"]["status"] == "ready"
    assert inventory["data"][0]["instance_id"] == "personal"
    assert context.get_integration_instance(
        "sample.plugin", "sample.integration", "personal"
    )["config"] == {"region": "eu"}

    updated = context.update_integration_instance(
        "sample.plugin", "sample.integration", "personal", {"region": "us"}, False
    )
    assert updated["config"] == {"region": "us"}
    assert updated["enabled"] is False
    assert context.remove_integration_instance(
        "sample.plugin", "sample.integration", "personal"
    ) == {"removed": True, "selections_cleared": True}
    assert stored["removed"] is True


def test_global_integration_inventory_includes_blocked_components():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    ready_ref = context_module.ComponentRef("ready.plugin", "ready.integration")
    blocked_ref = context_module.ComponentRef("blocked.plugin", "blocked.integration")
    dependency_ref = context_module.ComponentRef("dependency.plugin", "dependency.service")
    ready_resolution = SimpleNamespace(
        component=SimpleNamespace(
            ref=ready_ref, component_type="integration", adapter_type="mcp.stdio"
        ),
        status="ready", enabled=True, error=None, blockers=(),
    )
    blocked_resolution = SimpleNamespace(
        component=SimpleNamespace(
            ref=blocked_ref, component_type="integration", adapter_type="mcp.stdio"
        ),
        status="blocked", enabled=True, error="dependency unavailable",
        blockers=(dependency_ref,),
    )

    class Catalog:
        resolutions = [ready_resolution, blocked_resolution]

    def stored_record(component_ref, instance_id):
        instance_ref = context_module.IntegrationInstanceRef(component_ref, instance_id)
        return SimpleNamespace(
            instance=SimpleNamespace(
                ref=instance_ref, integration_type="sample.provider", enabled=True
            ),
            config={}, config_valid=True,
            config_needs_migration=False, config_issues=(),
        )

    records = {
        ready_ref: (stored_record(ready_ref, "ready-instance"),),
        blocked_ref: (stored_record(blocked_ref, "blocked-instance"),),
    }

    class Store:
        def list_instances_for_component(self, _catalog, component_ref, *, require_ready=True):
            assert require_ready is False
            return records[component_ref]

    context.integration_config_store = Store()
    context.runtime_graph = SimpleNamespace(
        integration_component_catalog=SimpleNamespace(build=lambda: Catalog())
    )

    inventory = context.list_integration_instances()

    assert {item["instance_id"] for item in inventory["data"]} == {
        "ready-instance", "blocked-instance",
    }
    assert inventory["readiness_by_component"]["ready.plugin/ready.integration"]["status"] == "ready"
    blocked = inventory["readiness_by_component"]["blocked.plugin/blocked.integration"]
    assert blocked["status"] == "blocked"
    assert blocked["error"] == "dependency unavailable"
    assert blocked["blockers"] == ["dependency.plugin/dependency.service"]


def test_application_context_integration_component_resolution_fails_closed():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    context.resolve_installed_plugin_manifest = lambda _plugin_id: {
        "components": [{
            "id": "sample.integration",
            "type": "integration",
            "integration_type": "mcp.stdio",
            "provides": [
                {"kind": "integration", "instances": {"cardinality": "single"}}
            ],
        }]
    }
    context.runtime_graph = None

    with pytest.raises(context_module.IntegrationConfigError) as error:
        context.resolve_integration_instance_component(
            "sample.plugin", "sample.integration"
        )
    assert error.value.code == "integration_unavailable"


def test_application_context_binds_dispatcher_once_with_runtime_graph():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    from vramd.plugins.toolbox_tool_activity import ToolboxToolActivityService
    from vramd.plugins.toolbox_tool_operation_state import ToolboxToolOperationState

    context.tool_operation_state = ToolboxToolOperationState()
    context.tool_activity = ToolboxToolActivityService(state=context.tool_operation_state)
    graph = object()

    context.bind_runtime_graph(graph)

    assert context.runtime_graph is graph
    assert context.tool_dispatch_service.context is context
    assert context.tool_dispatch_service.activity_publisher == context.tool_activity.publish_started
    first = context.tool_dispatch_service
    context.bind_runtime_graph(graph)
    assert context.tool_dispatch_service is first


def test_application_context_constructs_one_invocation_service_from_canonical_capabilities():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    database = object()
    availability = object()
    authorization = object()
    dispatch_calls = []
    cancel_calls = []
    force_calls = []

    def dispatch(*args, **kwargs):
        dispatch_calls.append((args, kwargs))
        return {"ok": True}

    def consume_cancel(event_id):
        cancel_calls.append(event_id)
        return True

    def consume_force_quit(event_id):
        force_calls.append(event_id)
        return False

    context.conversation_database_provider = lambda: database
    context.tool_availability = availability
    context.action_authorization = authorization
    context.tool_dispatch_service = SimpleNamespace(dispatch=dispatch)
    context.tool_operation_control = SimpleNamespace(
        consume_cancel_request=consume_cancel,
        consume_force_quit_request=consume_force_quit,
    )

    context.bind_tool_invocation_service()

    service = context.tool_invocation_service
    assert service._database_provider() is database
    assert service.availability is availability
    assert service.authorization is authorization
    assert service.dispatch is dispatch
    assert service.consume_cancel_request is consume_cancel
    assert service.consume_force_quit_request is consume_force_quit

    service.dispatch("sample.plugin", "tool", "run", {})
    assert dispatch_calls == [(
        ("sample.plugin", "tool", "run", {}),
        {},
    )]
    assert service.consume_cancel_request("event-1") is True
    assert service.consume_force_quit_request("event-1") is False
    assert cancel_calls == ["event-1"]
    assert force_calls == ["event-1"]

    with pytest.raises(RuntimeError, match="already bound"):
        context.bind_tool_invocation_service()


def test_application_context_sets_tool_auto_start_without_replacing_other_config(monkeypatch):
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    manifest = {
        "components": [
            {"id": "sample_tool", "type": "tool"},
            {"id": "sample_service", "type": "service"},
        ]
    }
    monkeypatch.setattr(
        context, "resolve_installed_plugin_manifest", lambda plugin_id: manifest
    )

    class ConfigStore:
        def __init__(self):
            self.config = {
                "theme": "dark",
                "bettervramd_auto_start_tools": {"existing_tool": True},
                "provider_settings": {"endpoint": "https://example.test"},
            }

        def update_config(self, plugin_id, updater):
            assert plugin_id == "sample.plugin"
            self.config = updater(dict(self.config))
            return dict(self.config)

    store = ConfigStore()
    context.plugin_config_store = store

    result = context.set_tool_auto_start_preference(
        "sample.plugin", "sample_tool", False
    )

    assert result == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "auto_start": False,
    }
    assert store.config == {
        "theme": "dark",
        "bettervramd_auto_start_tools": {
            "existing_tool": True,
            "sample_tool": False,
        },
        "provider_settings": {"endpoint": "https://example.test"},
    }


def test_application_context_sets_tool_summary_preference_and_restores_manifest_default(monkeypatch):
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    manifest = {
        "components": [{
            "id": "sample_tool",
            "type": "tool",
            "summary_enabled": True,
        }]
    }
    monkeypatch.setattr(
        context, "resolve_installed_plugin_manifest", lambda _plugin_id: manifest
    )

    class SummaryStore:
        def __init__(self):
            self.override = None

        def set_override(self, plugin_id, component_id, enabled):
            assert (plugin_id, component_id) == ("sample.plugin", "sample_tool")
            self.override = enabled
            return enabled

    store = SummaryStore()
    context.tool_summary_preferences = store

    assert context.set_tool_summary_preference(
        "sample.plugin", "sample_tool", False
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "summary_enabled_default": True,
        "summary_enabled_override": False,
        "summary_enabled": False,
    }
    assert context.set_tool_summary_preference(
        "sample.plugin", "sample_tool", None
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "summary_enabled_default": True,
        "summary_enabled_override": None,
        "summary_enabled": True,
    }
    assert store.override is None


def test_application_context_rejects_non_tool_summary_preference(monkeypatch):
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    monkeypatch.setattr(
        context,
        "resolve_installed_plugin_manifest",
        lambda _plugin_id: {"components": [{"id": "sample_service", "type": "service"}]},
    )
    context.tool_summary_preferences = object()

    with pytest.raises(context_module.ActionAuthorizationError) as error:
        context.set_tool_summary_preference(
            "sample.plugin", "sample_service", True
        )
    assert error.value.code == "unknown_plugin_component"


def test_application_context_rejects_non_tool_auto_start_preference(monkeypatch):
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    monkeypatch.setattr(
        context,
        "resolve_installed_plugin_manifest",
        lambda _plugin_id: {"components": [{"id": "sample_service", "type": "service"}]},
    )

    with pytest.raises(context_module.ActionAuthorizationError) as error:
        context.set_tool_auto_start_preference(
            "sample.plugin", "sample_service", True
        )
    assert error.value.code == "unknown_plugin_component"


def test_context_owns_sandbox_policy_snapshot_updates_and_clear(tmp_path):
    from vramd.plugins.sandbox_policy_store import SandboxPolicyStore

    context = context_module.ToolboxApplicationContext(
        SimpleNamespace(plugin_data_directory=tmp_path / "data")
    )
    context.registry = SimpleNamespace(
        get_entry=lambda plugin_id: object() if plugin_id == "sample.plugin" else None
    )
    context.sandbox_policy_store = SandboxPolicyStore(
        tmp_path / "config" / "sandbox-policy.json"
    )

    assert context.sandbox_policy_snapshot() == {
        "global_defaults": {}, "plugin_overrides": {}
    }
    assert context.set_global_sandbox_policy_defaults({
        "network_access": True,
        "resource_limits": {"open_files": 128},
    }) == {
        "global_defaults": {
            "network_access": True,
            "resource_limits": {"open_files": 128},
        }
    }
    assert context.set_plugin_sandbox_policy_overrides(
        "sample.plugin", {"network_access": False}
    ) == {
        "plugin_id": "sample.plugin",
        "overrides": {"network_access": False},
    }
    assert context.sandbox_policy_snapshot()["plugin_overrides"] == {
        "sample.plugin": {"network_access": False}
    }
    assert context.clear_plugin_sandbox_policy_overrides("sample.plugin") == {
        "plugin_id": "sample.plugin", "cleared": True
    }
    assert context.clear_plugin_sandbox_policy_overrides("sample.plugin") == {
        "plugin_id": "sample.plugin", "cleared": False
    }

    with pytest.raises(context_module.SandboxPolicyStoreError) as missing:
        context.set_plugin_sandbox_policy_overrides(
            "missing.plugin", {"network_access": True}
        )
    assert missing.value.code == "not_registered"

    with pytest.raises(context_module.SandboxPolicyStoreError) as invalid:
        context.set_global_sandbox_policy_defaults({"device_access": True})
    assert invalid.value.code == "invalid_policy"


def test_application_context_validates_conversation_before_setting_tool_chat_availability(tmp_path):
    from vramd.db import ConversationDatabase
    from vramd.plugins.action_authorization import ActionAuthorizationError

    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Existing chat")
    context.conversation_database_provider = lambda: database
    calls = []
    context.tool_availability = SimpleNamespace(
        set_chat=lambda plugin_id, component_id, conversation_id, active: (
            calls.append((plugin_id, component_id, conversation_id, active))
            or {"conversation_id": conversation_id, "chat_override": active}
        )
    )

    assert context.set_tool_chat_availability(
        "sample.plugin", "sample_tool", conversation["id"], False
    ) == {"conversation_id": conversation["id"], "chat_override": False}
    assert calls == [
        ("sample.plugin", "sample_tool", conversation["id"], False)
    ]

    with pytest.raises(ActionAuthorizationError) as missing:
        context.set_tool_chat_availability(
            "sample.plugin", "sample_tool", "missing-chat", False
        )
    assert missing.value.code == "conversation_not_found"
    assert len(calls) == 1



def test_application_context_validates_and_persists_manifest_declared_tool_config(monkeypatch):
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    manifest = {
        "components": [{
            "id": "sample_tool",
            "type": "tool",
            "config_schema": {
                "type": "object",
                "properties": {"timeout": {"type": "integer"}},
                "required": ["timeout"],
                "additionalProperties": False,
            },
        }]
    }
    monkeypatch.setattr(
        context, "resolve_installed_plugin_manifest", lambda plugin_id: manifest
    )

    class ConfigStore:
        def __init__(self):
            self.saved = None

        def _plugin_id(self, plugin_id):
            assert plugin_id == "sample.plugin"
            return plugin_id

        def set_config(self, plugin_id, config):
            assert plugin_id == "sample.plugin"
            self.saved = dict(config)
            return dict(config)

    store = ConfigStore()
    context.plugin_config_store = store
    config = {
        "timeout": 30,
        "theme": "dark",
        "bettervramd_auto_start_tools": {"sample_tool": True},
    }

    assert context.set_plugin_config("sample.plugin", config) == config
    assert store.saved == config

    with pytest.raises(context_module.PluginConfigError, match="declared schema"):
        context.set_plugin_config("sample.plugin", {"timeout": "slow"})


def test_application_context_rejects_non_object_plugin_config():
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    with pytest.raises(context_module.PluginConfigError, match="JSON object"):
        context.set_plugin_config("sample.plugin", [])

def test_application_context_serializes_component_readiness_catalogue():
    ref = context_module.ComponentRef("sample.plugin", "sample.tool")
    component = SimpleNamespace(
        ref=ref,
        component_name="Sample Tool",
        component_type="tool",
        dependencies=(),
    )
    resolution = SimpleNamespace(
        component=component, status="ready", error=None
    )
    catalog = SimpleNamespace(
        get=lambda candidate: resolution if candidate == ref else None,
        resolutions=(resolution,),
    )
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    context.integration_component_catalog_provider = lambda: catalog

    assert context.component_catalog_snapshot() == [{
        "plugin_id": "sample.plugin",
        "component_id": "sample.tool",
        "name": "Sample Tool",
        "type": "tool",
        "status": "ready",
        "error": None,
        "dependencies": [],
    }]

def test_application_context_serializes_owner_built_model_tool_catalog(monkeypatch):
    context = context_module.ToolboxApplicationContext.__new__(
        context_module.ToolboxApplicationContext
    )
    discovered = object()
    availability = object()
    context.discover_installed_plugins = lambda: SimpleNamespace(
        plugins=[discovered]
    )
    context.tool_availability = availability

    binding = SimpleNamespace(
        plugin_id="sample.plugin",
        component_id="sample_tool",
        action_id="lookup",
    )
    catalog = SimpleNamespace(
        definitions=({"type": "function", "function": {"name": "tool_opaque"}},),
        bindings=lambda: {"tool_opaque": binding},
    )
    calls = []
    monkeypatch.setattr(
        context_module,
        "build_model_tool_catalog",
        lambda plugins, service, conversation_id: (
            calls.append((plugins, service, conversation_id)) or catalog
        ),
    )

    assert context.model_tool_catalog_snapshot("chat-123") == {
        "definitions": [{"type": "function", "function": {"name": "tool_opaque"}}],
        "bindings": {
            "tool_opaque": {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "action_id": "lookup",
            }
        },
    }
    assert calls == [([discovered], availability, "chat-123")]
