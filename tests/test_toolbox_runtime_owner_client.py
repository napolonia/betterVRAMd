from __future__ import annotations

from vramd.plugins.toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient


class _Client:
    def __init__(self):
        self.calls = []

    def call(self, operation, payload=None):
        self.calls.append((operation, payload))
        if operation == "toolbox.runtime.snapshot":
            return {"plugins": {}}
        if operation == "toolbox.tool.approval.resolve":
            return {"status": "completed"}
        if operation == "toolbox.cli.tool.session.close":
            return {"closed": True}
        return {"ok": True}


def test_typed_owner_client_maps_runtime_operations_to_allowlisted_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.runtime_snapshot() == {"plugins": {}}
    assert client.start_auto_start_tools() == {"ok": True}
    assert client.start_plugin_components(
        "sample.plugin",
        tool_component_ids=["tool-a"],
        conversation_id="chat-1",
        integration_selections=[{
            "tool_plugin_id": "sample.plugin",
            "tool_component_id": "tool-a",
            "integration_plugin_id": "sample.plugin",
            "integration_component_id": "integration-a",
            "instance_id": "primary",
        }],
    ) == {"ok": True}
    assert client.stop_plugin_components("sample.plugin") == {"ok": True}
    assert client.force_shutdown_plugin_components("sample.plugin") == {"ok": True}

    assert transport.calls == [
        ("toolbox.runtime.snapshot", None),
        ("toolbox.runtime.auto-start", None),
        ("toolbox.runtime.start", {
            "plugin_id": "sample.plugin",
            "tool_component_ids": ["tool-a"],
            "conversation_id": "chat-1",
            "integration_selections": [{
                "tool_plugin_id": "sample.plugin",
                "tool_component_id": "tool-a",
                "integration_plugin_id": "sample.plugin",
                "integration_component_id": "integration-a",
                "instance_id": "primary",
            }],
        }),
        ("toolbox.runtime.stop", {"plugin_id": "sample.plugin"}),
        ("toolbox.runtime.force-shutdown", {"plugin_id": "sample.plugin"}),
    ]


def test_typed_owner_client_omits_optional_start_fields():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    client.start_plugin_components("sample.plugin")

    assert transport.calls == [
        ("toolbox.runtime.start", {"plugin_id": "sample.plugin"})
    ]


def test_typed_owner_client_rejects_non_object_snapshot():
    class InvalidClient:
        def call(self, _operation, _payload=None):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    import pytest
    with pytest.raises(RuntimeError, match="invalid runtime snapshot"):
        client.runtime_snapshot()



def test_typed_owner_client_invokes_tool_with_only_owner_safe_fields():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    result = client.invoke_tool_action(
        "sample.plugin",
        "web-search",
        "search",
        {"query": "hello"},
        "chat-1",
        request_id=41,
        tool_call_id="call-1",
        tool_name="web_search",
        new_tool_event_id="c" * 32,
    )

    assert result == {"ok": True}
    assert transport.calls == [(
        "toolbox.tool.invoke",
        {
            "plugin_id": "sample.plugin",
            "component_id": "web-search",
            "action_id": "search",
            "arguments": {"query": "hello"},
            "conversation_id": "chat-1",
            "request_id": 41,
            "tool_call_id": "call-1",
            "tool_name": "web_search",
            "new_tool_event_id": "c" * 32,
        },
    )]


def test_typed_owner_client_omits_optional_tool_metadata():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    client.invoke_tool_action(
        "sample.plugin", "web-search", "search", {"query": "hello"}, "chat-1"
    )

    assert transport.calls == [(
        "toolbox.tool.invoke",
        {
            "plugin_id": "sample.plugin",
            "component_id": "web-search",
            "action_id": "search",
            "arguments": {"query": "hello"},
            "conversation_id": "chat-1",
        },
    )]


def test_typed_owner_client_resolves_approval_with_only_decision_identity():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)
    assert client.resolve_tool_approval("approval-1", "a" * 32, "allow_once") == {"status": "completed"}
    assert transport.calls == [(
        "toolbox.tool.approval.resolve",
        {"request_id": "approval-1", "tool_event_id": "a" * 32, "decision": "allow_once"},
    )]


def test_typed_owner_client_rejects_non_object_approval_result():
    class InvalidClient:
        def call(self, *_args, **_kwargs):
            return []
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=InvalidClient())
    import pytest
    with pytest.raises(RuntimeError, match="invalid approval result"):
        client.resolve_tool_approval("approval-1", "a" * 32, "deny")


def test_typed_owner_client_maps_tool_cancel_and_force_quit_to_allowlisted_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)
    assert client.cancel_tool_action("chat-1", "a" * 32) == {"ok": True}
    assert client.force_quit_tool_action("chat-1", "b" * 32) == {"ok": True}
    assert transport.calls == [
        ("toolbox.tool.cancel", {
            "conversation_id": "chat-1", "tool_event_id": "a" * 32,
        }),
        ("toolbox.tool.force-quit", {
            "conversation_id": "chat-1", "tool_event_id": "b" * 32,
        }),
    ]


def test_typed_owner_client_rejects_non_object_tool_control_result():
    import pytest

    class InvalidClient:
        def call(self, *_args, **_kwargs):
            return []

    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=InvalidClient())
    with pytest.raises(RuntimeError, match="invalid Tool cancellation result"):
        client.cancel_tool_action("chat-1", "a" * 32)
    with pytest.raises(RuntimeError, match="invalid Tool Force Quit result"):
        client.force_quit_tool_action("chat-1", "a" * 32)


def test_typed_owner_client_reads_exact_durable_tool_event():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)
    assert client.get_tool_event("d" * 32) == {"ok": True}
    assert transport.calls == [(
        "toolbox.tool.event.get", {"tool_event_id": "d" * 32},
    )]


def test_typed_owner_client_updates_package_with_owner_local_source_path():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.update_package("sample.plugin", "/tmp/package.bvrplugin") == {"ok": True}
    assert transport.calls == [(
        "toolbox.package.update",
        {"plugin_id": "sample.plugin", "package_path": "/tmp/package.bvrplugin"},
    )]


def test_typed_owner_client_uninstalls_package_with_explicit_data_policy():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.uninstall_package("sample.plugin", data_policy="delete") == {"ok": True}
    assert transport.calls == [(
        "toolbox.package.uninstall",
        {"plugin_id": "sample.plugin", "data_policy": "delete"},
    )]


def test_typed_owner_client_rejects_non_object_package_uninstall_result():
    import pytest

    class InvalidClient:
        def call(self, *_args, **_kwargs):
            return []

    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=InvalidClient())
    with pytest.raises(RuntimeError, match="invalid package uninstall result"):
        client.uninstall_package("sample.plugin")


def test_typed_owner_client_installs_package_and_polls_progress():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.install_package("/tmp/package.bvrplugin", "a" * 32) == {"ok": True}
    assert client.get_package_install_progress("a" * 32, after_sequence=3) == {"ok": True}
    assert client.close_package_install_progress("a" * 32) == {"ok": True}
    assert transport.calls == [
        ("toolbox.package.install", {
            "package_path": "/tmp/package.bvrplugin", "operation_id": "a" * 32,
        }),
        ("toolbox.package.install.progress", {
            "operation_id": "a" * 32, "after_sequence": 3,
        }),
        ("toolbox.package.install.progress.close", {"operation_id": "a" * 32}),
    ]


def test_typed_owner_client_rejects_non_object_package_install_progress():
    import pytest

    class InvalidClient:
        def call(self, *_args, **_kwargs):
            return []

    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=InvalidClient())
    with pytest.raises(RuntimeError, match="invalid package install result"):
        client.install_package("/tmp/package.bvrplugin", "a" * 32)
    with pytest.raises(RuntimeError, match="invalid package install progress"):
        client.get_package_install_progress("a" * 32)


def test_typed_owner_client_uses_longer_timeouts_for_long_running_owner_operations(monkeypatch):
    from vramd.plugins import toolbox_runtime_owner_client as client_module

    calls = []

    class RuntimeClient:
        def __init__(self, state_path, *, timeout):
            calls.append(("create", state_path, timeout))
            self.timeout = timeout

        def call(self, operation, payload=None):
            calls.append(("call", self.timeout, operation, payload))
            return {"status": "ok"}

    monkeypatch.setattr(client_module, "RuntimeOwnerClient", RuntimeClient)
    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json",
        timeout=2.0,
        install_timeout=900.0,
        runtime_operation_timeout=600.0,
        tool_invocation_timeout=60.0,
    )

    assert client.start_auto_start_tools() == {"status": "ok"}
    assert client.invoke_tool_action(
        "sample.plugin", "web-search", "search", {"query": "hello"}, "chat-1"
    ) == {"status": "ok"}
    assert client.install_package("/tmp/package.bvrplugin", "a" * 32) == {
        "status": "ok",
    }
    assert client.update_package("sample.plugin", "/tmp/update.bvrplugin") == {
        "status": "ok",
    }
    assert client.uninstall_package("sample.plugin", data_policy="delete") == {
        "status": "ok",
    }
    assert calls == [
        ("create", "installation_manager.json", 2.0),
        ("create", "installation_manager.json", 900.0),
        ("create", "installation_manager.json", 600.0),
        ("create", "installation_manager.json", 60.0),
        ("call", 600.0, "toolbox.runtime.auto-start", None),
        ("call", 60.0, "toolbox.tool.invoke", {
            "plugin_id": "sample.plugin",
            "component_id": "web-search",
            "action_id": "search",
            "arguments": {"query": "hello"},
            "conversation_id": "chat-1",
        }),
        ("call", 900.0, "toolbox.package.install", {
            "package_path": "/tmp/package.bvrplugin", "operation_id": "a" * 32,
        }),
        ("call", 900.0, "toolbox.package.update", {
            "plugin_id": "sample.plugin", "package_path": "/tmp/update.bvrplugin",
        }),
        ("call", 900.0, "toolbox.package.uninstall", {
            "plugin_id": "sample.plugin", "data_policy": "delete",
        }),
    ]


def test_typed_owner_client_lists_approvals_through_allowlisted_rpc():
    class ApprovalClient:
        def __init__(self):
            self.calls = []

        def call(self, operation, payload=None):
            self.calls.append((operation, payload))
            return {"approvals": [{"plugin_id": "sample.plugin", "action_id": "run"}]}

    transport = ApprovalClient()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.list_plugin_approvals("chat", "chat-1") == [
        {"plugin_id": "sample.plugin", "action_id": "run"}
    ]
    assert transport.calls == [(
        "toolbox.approvals.list", {"scope_type": "chat", "scope_id": "chat-1"}
    )]

def test_typed_owner_client_maps_per_plugin_runtime_status_to_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.plugin_runtime_status("sample.plugin") == {"ok": True}
    assert transport.calls == [(
        "toolbox.runtime.plugin-status", {"plugin_id": "sample.plugin"}
    )]

def test_typed_owner_client_maps_toolbox_settings_to_allowlisted_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.get_toolbox_settings() == {"ok": True}
    assert client.set_auto_start_enabled(True) == {"ok": True}
    assert transport.calls == [
        ("toolbox.settings.get", None),
        ("toolbox.settings.set", {"auto_start_enabled": True}),
    ]

def test_typed_owner_client_maps_global_tool_availability_to_allowlisted_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.set_tool_global_availability("sample.plugin", "sample_tool", True) == {
        "ok": True
    }
    assert transport.calls == [
        (
            "toolbox.tools.availability.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "enabled": True,
            },
        )
    ]


def test_typed_owner_client_maps_chat_tool_availability_to_allowlisted_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.set_tool_chat_availability(
        "sample.plugin", "sample_tool", "chat-1", False
    ) == {"ok": True}
    assert transport.calls == [
        (
            "toolbox.tools.availability.chat.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "conversation_id": "chat-1",
                "active": False,
            },
        )
    ]


def test_typed_owner_client_rejects_non_object_chat_tool_availability_result():
    import pytest

    class InvalidClient:
        def call(self, *_args, **_kwargs):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    with pytest.raises(RuntimeError, match="invalid chat Tool availability"):
        client.set_tool_chat_availability(
            "sample.plugin", "sample_tool", "chat-1", False
        )


def test_typed_owner_client_maps_any_chat_authorization_to_allowlisted_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.set_tool_any_chat_authorization(
        "sample.plugin", "sample_tool", True
    ) == {"ok": True}
    assert transport.calls == [
        (
            "toolbox.tools.any-chat-authorization.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "enabled": True,
            },
        )
    ]


def test_typed_owner_client_rejects_non_object_any_chat_authorization_result():
    import pytest

    class InvalidClient:
        def call(self, *_args, **_kwargs):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    with pytest.raises(RuntimeError, match="invalid Tool any-chat authorization"):
        client.set_tool_any_chat_authorization("sample.plugin", "sample_tool", True)


def test_typed_owner_client_maps_tool_summary_preference_to_allowlisted_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.set_tool_summary_preference(
        "sample.plugin", "sample_tool", None
    ) == {"ok": True}
    assert transport.calls == [
        (
            "toolbox.tools.summary-preference.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "summary_enabled": None,
            },
        )
    ]


def test_typed_owner_client_rejects_non_object_tool_summary_preference_result():
    import pytest

    class InvalidClient:
        def call(self, *_args, **_kwargs):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    with pytest.raises(RuntimeError, match="invalid Tool summary preference"):
        client.set_tool_summary_preference("sample.plugin", "sample_tool", None)


def test_typed_owner_client_maps_tool_auto_start_to_allowlisted_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.set_tool_auto_start_preference(
        "sample.plugin", "sample_tool", True
    ) == {"ok": True}
    assert transport.calls == [
        (
            "toolbox.tools.auto-start.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "enabled": True,
            },
        )
    ]


def test_typed_owner_client_rejects_non_object_tool_auto_start_result():
    import pytest

    class InvalidClient:
        def call(self, *_args, **_kwargs):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    with pytest.raises(RuntimeError, match="invalid Tool Auto-start preference"):
        client.set_tool_auto_start_preference("sample.plugin", "sample_tool", True)


def test_typed_owner_client_maps_sandbox_policy_operations_to_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.get_sandbox_policy() == {"ok": True}
    assert client.set_global_sandbox_policy_defaults(
        {"network_access": True}
    ) == {"ok": True}
    assert client.set_plugin_sandbox_policy_overrides(
        "sample.plugin", {"process_execution": False}
    ) == {"ok": True}
    assert client.clear_plugin_sandbox_policy_overrides("sample.plugin") == {
        "ok": True
    }
    assert transport.calls == [
        ("toolbox.sandbox-policy.get", None),
        ("toolbox.sandbox-policy.global.set", {
            "global_defaults": {"network_access": True},
        }),
        ("toolbox.sandbox-policy.plugin.set", {
            "plugin_id": "sample.plugin",
            "overrides": {"process_execution": False},
        }),
        ("toolbox.sandbox-policy.plugin.clear", {
            "plugin_id": "sample.plugin",
        }),
    ]


def test_typed_owner_client_rejects_non_object_sandbox_policy_result():
    import pytest

    class InvalidClient:
        def call(self, *_args, **_kwargs):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    with pytest.raises(RuntimeError, match="invalid sandbox policy snapshot"):
        client.get_sandbox_policy()


def test_typed_owner_client_maps_integration_instance_operations_to_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.list_integration_instances() == {"ok": True}
    assert client.list_integration_instances("sample.plugin", "sample.integration") == {"ok": True}
    assert client.get_integration_instance(
        "sample.plugin", "sample.integration", "personal"
    ) == {"ok": True}
    config = {"region": "eu"}
    assert client.create_integration_instance(
        "sample.plugin", "sample.integration", "personal", config
    ) == {"ok": True}
    assert client.update_integration_instance(
        "sample.plugin", "sample.integration", "personal", config, False
    ) == {"ok": True}
    assert client.remove_integration_instance(
        "sample.plugin", "sample.integration", "personal"
    ) == {"ok": True}
    assert transport.calls == [
        ("toolbox.integration-instances.list", {}),
        ("toolbox.integration-instances.list", {
            "plugin_id": "sample.plugin", "component_id": "sample.integration"
        }),
        ("toolbox.integration-instances.get", {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal",
        }),
        ("toolbox.integration-instances.create", {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal", "config": config, "enabled": True,
        }),
        ("toolbox.integration-instances.update", {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal", "config": config, "enabled": False,
        }),
        ("toolbox.integration-instances.remove", {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal",
        }),
    ]


def test_typed_owner_client_maps_global_integration_selection_operations_to_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.list_global_integration_selections() == {"ok": True}
    assert client.list_global_integration_selections("chat-1") == {"ok": True}
    assert client.set_global_integration_selection(
        "sample.tool", "search", "sample.integration", "provider", "personal"
    ) == {"ok": True}
    assert client.clear_global_integration_selection(
        "sample.tool", "search", "sample.integration", "provider"
    ) == {"ok": True}
    assert client.set_chat_integration_selection(
        "sample.tool", "search", "sample.integration", "provider", "work", "chat-1"
    ) == {"ok": True}
    assert client.clear_chat_integration_selection(
        "sample.tool", "search", "sample.integration", "provider", "chat-1"
    ) == {"ok": True}
    assert client.get_chat_integration_config_overlay(
        "sample.plugin", "sample.integration", "personal", "chat-1"
    ) == {"ok": True}
    assert client.put_chat_integration_config_overlay(
        "sample.plugin", "sample.integration", "personal", "chat-1", {"region": "eu"}
    ) == {"ok": True}
    assert client.clear_chat_integration_config_overlay(
        "sample.plugin", "sample.integration", "personal", "chat-1",
        path=("headers", "accept"),
    ) == {"ok": True}
    cleanup_client = ToolboxRuntimeOwnerClient(
        "installation_manager.json",
        client=type("CleanupClient", (), {"call": lambda self, operation, payload=None: (
            transport.calls.append((operation, payload)) or {"removed": 2}
        )})(),
    )
    assert cleanup_client.clear_chat_integration_config_overlays("chat-1") == {"removed": 2}
    assert transport.calls == [
        ("toolbox.integration-selections.list", {}),
        ("toolbox.integration-selections.list", {"conversation_id": "chat-1"}),
        ("toolbox.integration-selections.set", {
            "tool_plugin_id": "sample.tool", "tool_component_id": "search",
            "integration_plugin_id": "sample.integration",
            "integration_component_id": "provider", "instance_id": "personal",
        }),
        ("toolbox.integration-selections.clear", {
            "tool_plugin_id": "sample.tool", "tool_component_id": "search",
            "integration_plugin_id": "sample.integration", "integration_component_id": "provider",
        }),
        ("toolbox.integration-selections.chat-set", {
            "tool_plugin_id": "sample.tool", "tool_component_id": "search",
            "integration_plugin_id": "sample.integration", "integration_component_id": "provider",
            "instance_id": "work", "conversation_id": "chat-1",
        }),
        ("toolbox.integration-selections.chat-clear", {
            "tool_plugin_id": "sample.tool", "tool_component_id": "search",
            "integration_plugin_id": "sample.integration", "integration_component_id": "provider",
            "conversation_id": "chat-1",
        }),
        ("toolbox.integration-config-overlay.get", {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal", "conversation_id": "chat-1",
        }),
        ("toolbox.integration-config-overlay.put", {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal", "conversation_id": "chat-1", "overlay": {"region": "eu"},
        }),
        ("toolbox.integration-config-overlay.clear", {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal", "conversation_id": "chat-1",
            "path": ["headers", "accept"],
        }),
        ("toolbox.integration-config-overlay.clear-conversation", {"conversation_id": "chat-1"}),
    ]


def test_typed_owner_client_maps_plugin_config_operations_to_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.get_plugin_config("sample.plugin") == {"ok": True}
    config = {"timeout": 30, "reserved": {"tool": True}}
    assert client.set_plugin_config("sample.plugin", config) == {"ok": True}
    assert transport.calls == [
        ("toolbox.plugin-config.get", {"plugin_id": "sample.plugin"}),
        ("toolbox.plugin-config.set", {
            "plugin_id": "sample.plugin", "config": config
        }),
    ]


def test_typed_owner_client_rejects_non_object_plugin_config_result():
    import pytest

    class InvalidClient:
        def call(self, operation, payload=None):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    with pytest.raises(RuntimeError, match="invalid plugin configuration"):
        client.get_plugin_config("sample.plugin")

def test_typed_owner_client_maps_approval_mutations_to_rpc():
    class ApprovalClient:
        def __init__(self):
            self.calls = []

        def call(self, operation, payload=None):
            self.calls.append((operation, payload))
            if operation.endswith("approve-once"):
                return {"approval_token": "token-1"}
            if operation.endswith("remember"):
                return {"remembered": True}
            return {"revoked": True}

    transport = ApprovalClient()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)
    assert client.approve_plugin_action_once("request-1") == "token-1"
    assert client.remember_plugin_action("request-1") == {"remembered": True}
    assert client.revoke_plugin_approval(
        "sample.plugin", "sample_tool", "run", "global", "default"
    ) is True
    assert transport.calls == [
        ("toolbox.approvals.approve-once", {"request_id": "request-1"}),
        ("toolbox.approvals.remember", {"request_id": "request-1"}),
        ("toolbox.approvals.revoke", {
            "plugin_id": "sample.plugin", "component_id": "sample_tool",
            "action_id": "run", "scope_type": "global", "scope_id": "default",
        }),
    ]


def test_typed_owner_client_maps_component_catalog_read_to_rpc():
    class CatalogClient:
        def __init__(self):
            self.calls = []

        def call(self, operation, payload=None):
            self.calls.append((operation, payload))
            return {"items": [{"plugin_id": "sample.plugin", "component_id": "sample.tool"}]}

    transport = CatalogClient()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)
    assert client.list_component_catalog() == [
        {"plugin_id": "sample.plugin", "component_id": "sample.tool"}
    ]
    assert transport.calls == [("toolbox.components.catalog", {})]


def test_typed_owner_client_rejects_invalid_component_catalog_result():
    import pytest

    class InvalidClient:
        def call(self, operation, payload=None):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    with pytest.raises(RuntimeError, match="invalid component readiness catalogue"):
        client.list_component_catalog()



def test_typed_owner_client_maps_installed_plugin_inventory_reads_to_rpc():
    class InventoryClient:
        def __init__(self):
            self.calls = []

        def call(self, operation, payload=None):
            self.calls.append((operation, payload))
            if operation == "toolbox.plugins.list":
                return {"plugins": [{"id": "sample.plugin"}], "orphans": []}
            if operation == "toolbox.plugins.get":
                plugin_id = (payload or {}).get("plugin_id")
                return {"id": plugin_id} if plugin_id == "sample.plugin" else None
            return None

    fake = InventoryClient()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=fake)
    assert client.list_installed_plugins() == {
        "plugins": [{"id": "sample.plugin"}], "orphans": []
    }
    assert client.get_installed_plugin("sample.plugin") == {"id": "sample.plugin"}
    assert client.get_installed_plugin("missing.plugin") is None
    assert fake.calls == [
        ("toolbox.plugins.list", {}),
        ("toolbox.plugins.get", {"plugin_id": "sample.plugin"}),
        ("toolbox.plugins.get", {"plugin_id": "missing.plugin"}),
    ]


def test_typed_owner_client_rejects_invalid_installed_plugin_inventory():
    class InvalidClient:
        def call(self, _operation, _payload=None):
            return {"plugins": [], "orphans": None}

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    import pytest
    with pytest.raises(RuntimeError, match="invalid installed plugin inventory"):
        client.list_installed_plugins()



def test_typed_owner_client_maps_tool_inventory_reads_to_rpc():
    class InventoryClient:
        def __init__(self):
            self.calls = []

        def call(self, operation, payload=None):
            self.calls.append((operation, payload))
            return {"items": [{"plugin_id": "sample.plugin", "component_id": "sample.tool"}]}

    fake = InventoryClient()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=fake)

    assert client.list_plugin_tools() == [
        {"plugin_id": "sample.plugin", "component_id": "sample.tool"}
    ]
    assert client.list_plugin_tools("chat-123") == [
        {"plugin_id": "sample.plugin", "component_id": "sample.tool"}
    ]
    assert fake.calls == [
        ("toolbox.tools.list", {}),
        ("toolbox.tools.list", {"conversation_id": "chat-123"}),
    ]


def test_typed_owner_client_rejects_invalid_tool_inventory():
    class InvalidClient:
        def call(self, _operation, _payload=None):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    import pytest
    with pytest.raises(RuntimeError, match="invalid Tool inventory"):
        client.list_plugin_tools()

def test_typed_owner_client_builds_model_tool_catalog_snapshot():
    snapshot = {
        "definitions": [{"type": "function", "function": {"name": "tool_opaque"}}],
        "bindings": {
            "tool_opaque": {
                "plugin_id": "sample.plugin",
                "component_id": "sample.tool",
                "action_id": "lookup",
            }
        },
    }

    class CatalogClient:
        def __init__(self):
            self.calls = []

        def call(self, operation, payload=None):
            self.calls.append((operation, payload))
            return snapshot

    fake = CatalogClient()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=fake)

    assert client.build_model_tool_catalog("chat-123") == snapshot
    assert fake.calls == [
        ("toolbox.tools.model-catalog", {"conversation_id": "chat-123"})
    ]


def test_typed_owner_client_rejects_invalid_model_tool_catalog_bindings():
    class InvalidClient:
        def call(self, _operation, _payload=None):
            return {"definitions": [], "bindings": {"tool_bad": {"plugin_id": "x"}}}

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    import pytest
    with pytest.raises(RuntimeError, match="invalid model Tool bindings"):
        client.build_model_tool_catalog("chat-123")


def test_typed_owner_client_maps_ephemeral_cli_tool_lifecycle_operations():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.invoke_cli_tool_action(
        "sample.plugin", "web-search", "search", {"query": "hello"},
        "cli-session-1", request_id=41, tool_call_id="call-1",
        tool_name="tool_search", new_tool_event_id="c" * 32,
    ) == {"ok": True}
    assert client.get_cli_tool_event("cli-session-1", "c" * 32) == {"ok": True}
    assert client.resolve_cli_tool_approval(
        "cli-session-1", "approval-1", "c" * 32, "allow_once"
    ) == {"ok": True}
    assert client.close_cli_tool_session("cli-session-1") == {"closed": True}

    assert transport.calls == [
        ("toolbox.cli.tool.invoke", {
            "plugin_id": "sample.plugin",
            "component_id": "web-search",
            "action_id": "search",
            "arguments": {"query": "hello"},
            "session_id": "cli-session-1",
            "request_id": 41,
            "tool_call_id": "call-1",
            "tool_name": "tool_search",
            "new_tool_event_id": "c" * 32,
        }),
        ("toolbox.cli.tool.event.get", {
            "session_id": "cli-session-1",
            "tool_event_id": "c" * 32,
        }),
        ("toolbox.cli.tool.approval.resolve", {
            "session_id": "cli-session-1",
            "request_id": "approval-1",
            "tool_event_id": "c" * 32,
            "decision": "allow_once",
        }),
        ("toolbox.cli.tool.session.close", {"session_id": "cli-session-1"}),
    ]
