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
    context = context_module.ToolboxApplicationContext(
        SimpleNamespace(plugin_data_directory=tmp_path / "data"),
        any_chat_authorized=authorized,
        dependency_review=dependency_review,
        runtime_ready=runtime_ready,
    )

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
