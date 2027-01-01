from __future__ import annotations

from vramd.plugins.toolbox_runtime_owner_facade import ToolboxRuntimeOwnerFacade


class _OwnerClient:
    def __init__(self):
        self.calls = []

    def ping(self):
        self.calls.append(("ping",))
        return {"application_ready": True}

    def invoke_tool_action(self, *args, **kwargs):
        self.calls.append(("invoke_tool", args, kwargs))
        return {"ok": True, "tool_event_id": "a" * 32}

    def runtime_snapshot(self):
        self.calls.append(("snapshot",))
        return {"plugins": {"sample.plugin": {"state": "running"}}}

    def start_auto_start_tools(self):
        self.calls.append(("auto_start",))
        return {"started": True}

    def start_plugin_components(self, plugin_id, **kwargs):
        self.calls.append(("start", plugin_id, kwargs))
        return {"started": [plugin_id]}

    def stop_plugin_components(self, plugin_id):
        self.calls.append(("stop", plugin_id))
        return {"stopped": [plugin_id]}

    def force_shutdown_plugin_components(self, plugin_id):
        self.calls.append(("force_shutdown", plugin_id))
        return {"stopped": [plugin_id]}


def test_facade_exposes_host_neutral_runtime_operations():
    client = _OwnerClient()
    facade = ToolboxRuntimeOwnerFacade(client)

    assert facade.ping() == {"application_ready": True}
    assert facade.invoke_tool_action(
        "sample.plugin",
        "web-search",
        "search",
        {"query": "hello"},
        "chat-1",
        request_id=41,
        tool_call_id="call-1",
        tool_name="web_search",
        new_tool_event_id="c" * 32,
    ) == {"ok": True, "tool_event_id": "a" * 32}
    assert facade.runtime_snapshot() == {
        "plugins": {"sample.plugin": {"state": "running"}}
    }
    assert facade.plugin_runtime_snapshot() == {
        "plugins": {"sample.plugin": {"state": "running"}}
    }
    assert facade.start_auto_start_tools() == {"started": True}
    assert facade.start_plugin_components(
        "sample.plugin",
        tool_component_ids=["tool-a"],
        conversation_id="chat-1",
    ) == {"started": ["sample.plugin"]}
    assert facade.stop_plugin_components("sample.plugin") == {
        "stopped": ["sample.plugin"]
    }
    assert facade.force_shutdown_plugin_components("sample.plugin") == {
        "stopped": ["sample.plugin"]
    }

    assert client.calls == [
        ("ping",),
        ("invoke_tool", (
            "sample.plugin", "web-search", "search", {"query": "hello"}, "chat-1"
        ), {
            "request_id": 41,
            "tool_call_id": "call-1",
            "tool_name": "web_search",
            "new_tool_event_id": "c" * 32,
        }),
        ("snapshot",),
        ("snapshot",),
        ("auto_start",),
        ("start", "sample.plugin", {
            "tool_component_ids": ["tool-a"],
            "conversation_id": "chat-1",
            "integration_selections": None,
        }),
        ("stop", "sample.plugin"),
        ("force_shutdown", "sample.plugin"),
    ]


def test_connect_ensures_owner_before_constructing_client(tmp_path):
    events = []
    client = _OwnerClient()

    def ensure_owner(state_path, *, timeout):
        events.append(("ensure", state_path, timeout))

    def client_factory(state_path, *, timeout):
        events.append(("client", state_path, timeout))
        return client

    facade = ToolboxRuntimeOwnerFacade.connect(
        tmp_path / "installation_manager.json",
        startup_timeout=8.0,
        request_timeout=3.0,
        ensure_owner=ensure_owner,
        client_factory=client_factory,
    )

    assert facade._client is client
    assert events == [
        ("ensure", tmp_path / "installation_manager.json", 8.0),
        ("client", tmp_path / "installation_manager.json", 3.0),
    ]


def test_connect_does_not_construct_client_when_owner_readiness_fails(tmp_path):
    events = []

    def ensure_owner(_state_path, *, timeout):
        events.append(("ensure", timeout))
        raise RuntimeError("owner readiness failed")

    def client_factory(*_args, **_kwargs):
        raise AssertionError("client must not be constructed before owner readiness")

    import pytest
    with pytest.raises(RuntimeError, match="owner readiness failed"):
        ToolboxRuntimeOwnerFacade.connect(
            tmp_path / "installation_manager.json",
            ensure_owner=ensure_owner,
            client_factory=client_factory,
        )

    assert events == [("ensure", 15.0)]


def test_facade_resolves_tool_approval_through_owner_client():
    class Client:
        def __init__(self):
            self.calls = []
        def resolve_tool_approval(self, *args):
            self.calls.append(args)
            return {"status": "cancelled"}
    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.resolve_tool_approval("approval-1", "a" * 32, "deny") == {
        "status": "cancelled"
    }
    assert client.calls == [("approval-1", "a" * 32, "deny")]


def test_facade_forwards_tool_cancellation_and_force_quit():
    class Client:
        def __init__(self):
            self.calls = []
        def cancel_tool_action(self, *args):
            self.calls.append(("cancel", args))
            return {"cancel_requested": True}
        def force_quit_tool_action(self, *args):
            self.calls.append(("force-quit", args))
            return {"force_quit": True}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.cancel_tool_action("chat-1", "a" * 32) == {
        "cancel_requested": True
    }
    assert facade.force_quit_tool_action("chat-1", "b" * 32) == {
        "force_quit": True
    }
    assert client.calls == [
        ("cancel", ("chat-1", "a" * 32)),
        ("force-quit", ("chat-1", "b" * 32)),
    ]


def test_facade_reads_exact_durable_tool_event():
    class Client:
        def __init__(self):
            self.calls = []
        def get_tool_event(self, event_id):
            self.calls.append(event_id)
            return {"id": event_id, "status": "running"}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.get_tool_event("d" * 32) == {
        "id": "d" * 32, "status": "running",
    }
    assert client.calls == ["d" * 32]


def test_facade_forwards_chat_tool_availability():
    class Client:
        def __init__(self):
            self.calls = []

        def set_tool_chat_availability(
            self, plugin_id, component_id, conversation_id, active
        ):
            self.calls.append((plugin_id, component_id, conversation_id, active))
            return {"conversation_id": conversation_id, "chat_override": active}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)

    assert facade.set_tool_chat_availability(
        "sample.plugin", "sample_tool", "chat-1", False
    ) == {"conversation_id": "chat-1", "chat_override": False}
    assert client.calls == [
        ("sample.plugin", "sample_tool", "chat-1", False)
    ]


def test_facade_delegates_package_update_to_owner_client():
    class Client:
        def __init__(self):
            self.calls = []

        def runtime_snapshot(self):
            return {}

        def update_package(self, plugin_id, package_path):
            self.calls.append((plugin_id, package_path))
            return {"status": "updated"}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)

    assert facade.update_package("sample.plugin", "/tmp/package.bvrplugin") == {
        "status": "updated",
    }
    assert client.calls == [("sample.plugin", "/tmp/package.bvrplugin")]


def test_facade_delegates_package_uninstall_to_owner_client():
    class Client:
        def __init__(self):
            self.calls = []

        def uninstall_package(self, plugin_id, *, data_policy):
            self.calls.append((plugin_id, data_policy))
            return {"status": "removed", "cleanup_pending": False}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)

    assert facade.uninstall_package("sample.plugin", data_policy="delete") == {
        "status": "removed", "cleanup_pending": False,
    }
    assert client.calls == [("sample.plugin", "delete")]


def test_facade_delegates_package_install_and_progress_lifecycle():
    class Client:
        def __init__(self):
            self.calls = []

        def install_package(self, package_path, operation_id):
            self.calls.append(("install", package_path, operation_id))
            return {"status": "installed"}

        def get_package_install_progress(self, operation_id, *, after_sequence):
            self.calls.append(("progress", operation_id, after_sequence))
            return {"finished": False, "events": []}

        def close_package_install_progress(self, operation_id):
            self.calls.append(("close", operation_id))
            return {"closed": True}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.install_package("/tmp/package.bvrplugin", "a" * 32) == {
        "status": "installed",
    }
    assert facade.get_package_install_progress("a" * 32, after_sequence=4) == {
        "finished": False, "events": [],
    }
    assert facade.close_package_install_progress("a" * 32) == {"closed": True}
    assert client.calls == [
        ("install", "/tmp/package.bvrplugin", "a" * 32),
        ("progress", "a" * 32, 4),
        ("close", "a" * 32),
    ]

def test_facade_forwards_approval_listing_to_owner_client():
    class Client:
        def __init__(self):
            self.calls = []

        def list_plugin_approvals(self, scope_type, scope_id):
            self.calls.append((scope_type, scope_id))
            return [{"plugin_id": "sample.plugin"}]

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.list_plugin_approvals("chat", "chat-1") == [
        {"plugin_id": "sample.plugin"}
    ]
    assert client.calls == [("chat", "chat-1")]

def test_facade_forwards_per_plugin_runtime_status_to_owner_client():
    class Client:
        def __init__(self):
            self.calls = []
        def plugin_runtime_status(self, plugin_id):
            self.calls.append(plugin_id)
            return {"plugin_id": plugin_id, "state": "stopped"}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.plugin_runtime_status("sample.plugin") == {
        "plugin_id": "sample.plugin", "state": "stopped"
    }
    assert client.calls == ["sample.plugin"]

def test_facade_forwards_global_toolbox_settings_to_owner_client():
    class Client:
        def __init__(self):
            self.calls = []
        def get_toolbox_settings(self):
            self.calls.append(("get",))
            return {"auto_start_enabled": False}
        def set_auto_start_enabled(self, enabled):
            self.calls.append(("set", enabled))
            return {"auto_start_enabled": enabled}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.get_toolbox_settings() == {"auto_start_enabled": False}
    assert facade.set_auto_start_enabled(True) == {"auto_start_enabled": True}
    assert client.calls == [("get",), ("set", True)]

def test_facade_forwards_global_tool_availability_to_owner_client():
    class Client:
        def __init__(self):
            self.calls = []

        def set_tool_global_availability(self, plugin_id, component_id, enabled):
            self.calls.append((plugin_id, component_id, enabled))
            return {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "global_enabled": enabled,
            }

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)

    assert facade.set_tool_global_availability(
        "sample.plugin", "sample_tool", False
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "global_enabled": False,
    }
    assert client.calls == [("sample.plugin", "sample_tool", False)]


def test_facade_forwards_any_chat_authorization_to_owner_client():
    class Client:
        def __init__(self):
            self.calls = []

        def set_tool_any_chat_authorization(self, plugin_id, component_id, enabled):
            self.calls.append((plugin_id, component_id, enabled))
            return {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "any_chat_authorized": enabled,
            }

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)

    assert facade.set_tool_any_chat_authorization(
        "sample.plugin", "sample_tool", True
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "any_chat_authorized": True,
    }
    assert client.calls == [("sample.plugin", "sample_tool", True)]


def test_facade_forwards_tool_summary_preference_to_owner_client():
    class Client:
        def __init__(self):
            self.calls = []

        def set_tool_summary_preference(self, plugin_id, component_id, enabled):
            self.calls.append((plugin_id, component_id, enabled))
            return {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "summary_enabled_override": enabled,
            }

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)

    assert facade.set_tool_summary_preference(
        "sample.plugin", "sample_tool", None
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "summary_enabled_override": None,
    }
    assert client.calls == [("sample.plugin", "sample_tool", None)]


def test_facade_forwards_tool_auto_start_preference_to_owner_client():
    class Client:
        def __init__(self):
            self.calls = []

        def set_tool_auto_start_preference(self, plugin_id, component_id, enabled):
            self.calls.append((plugin_id, component_id, enabled))
            return {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "auto_start": enabled,
            }

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)

    assert facade.set_tool_auto_start_preference(
        "sample.plugin", "sample_tool", False
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "auto_start": False,
    }
    assert client.calls == [("sample.plugin", "sample_tool", False)]


def test_facade_forwards_sandbox_policy_operations():
    class Client:
        def __init__(self):
            self.calls = []
        def get_sandbox_policy(self):
            self.calls.append(("get",))
            return {"global_defaults": {}, "plugin_overrides": {}}
        def set_global_sandbox_policy_defaults(self, value):
            self.calls.append(("global", value))
            return {"global_defaults": value}
        def set_plugin_sandbox_policy_overrides(self, plugin_id, value):
            self.calls.append(("plugin", plugin_id, value))
            return {"plugin_id": plugin_id, "overrides": value}
        def clear_plugin_sandbox_policy_overrides(self, plugin_id):
            self.calls.append(("clear", plugin_id))
            return {"plugin_id": plugin_id, "cleared": True}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.get_sandbox_policy() == {
        "global_defaults": {}, "plugin_overrides": {}
    }
    assert facade.set_global_sandbox_policy_defaults(
        {"network_access": True}
    ) == {"global_defaults": {"network_access": True}}
    assert facade.set_plugin_sandbox_policy_overrides(
        "sample.plugin", {"process_execution": False}
    ) == {
        "plugin_id": "sample.plugin",
        "overrides": {"process_execution": False},
    }
    assert facade.clear_plugin_sandbox_policy_overrides("sample.plugin") == {
        "plugin_id": "sample.plugin", "cleared": True
    }
    assert client.calls == [
        ("get",),
        ("global", {"network_access": True}),
        ("plugin", "sample.plugin", {"process_execution": False}),
        ("clear", "sample.plugin"),
    ]


def test_facade_forwards_integration_instance_operations():
    class Client:
        def __init__(self):
            self.calls = []

        def list_integration_instances(self, plugin_id=None, component_id=None):
            self.calls.append(("list", plugin_id, component_id))
            return {"data": [], "readiness": None}

        def get_integration_instance(self, plugin_id, component_id, instance_id):
            self.calls.append(("get", plugin_id, component_id, instance_id))
            return {"instance_id": instance_id}

        def create_integration_instance(self, *args):
            self.calls.append(("create", *args))
            return {"created": True}

        def update_integration_instance(self, *args):
            self.calls.append(("update", *args))
            return {"updated": True}

        def remove_integration_instance(self, *args):
            self.calls.append(("remove", *args))
            return {"removed": True}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    config = {"region": "eu"}
    assert facade.list_integration_instances() == {"data": [], "readiness": None}
    assert facade.get_integration_instance(
        "sample.plugin", "sample.integration", "personal"
    ) == {"instance_id": "personal"}
    assert facade.create_integration_instance(
        "sample.plugin", "sample.integration", "personal", config
    ) == {"created": True}
    assert facade.update_integration_instance(
        "sample.plugin", "sample.integration", "personal", config, False
    ) == {"updated": True}
    assert facade.remove_integration_instance(
        "sample.plugin", "sample.integration", "personal"
    ) == {"removed": True}
    assert [call[0] for call in client.calls] == [
        "list", "get", "create", "update", "remove"
    ]


def test_facade_forwards_global_integration_selection_operations():
    class Client:
        def __init__(self):
            self.calls = []

        def list_global_integration_selections(self):
            self.calls.append(("list",))
            return {"data": []}

        def set_global_integration_selection(self, *args):
            self.calls.append(("set", *args))
            return {"saved": True}

        def clear_global_integration_selection(self, *args):
            self.calls.append(("clear", *args))
            return {"cleared": True}

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.list_global_integration_selections() == {"data": []}
    assert facade.set_global_integration_selection(
        "sample.tool", "search", "sample.integration", "provider", "personal"
    ) == {"saved": True}
    assert facade.clear_global_integration_selection(
        "sample.tool", "search", "sample.integration", "provider"
    ) == {"cleared": True}
    assert client.calls == [
        ("list",),
        ("set", "sample.tool", "search", "sample.integration", "provider", "personal"),
        ("clear", "sample.tool", "search", "sample.integration", "provider"),
    ]


def test_facade_forwards_plugin_config_operations():
    class Client:
        def __init__(self):
            self.calls = []

        def get_plugin_config(self, plugin_id):
            self.calls.append(("get", plugin_id))
            return {"theme": "dark"}

        def set_plugin_config(self, plugin_id, config):
            self.calls.append(("set", plugin_id, dict(config)))
            return dict(config)

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.get_plugin_config("sample.plugin") == {"theme": "dark"}
    config = {"timeout": 30}
    assert facade.set_plugin_config("sample.plugin", config) == config
    assert client.calls == [
        ("get", "sample.plugin"),
        ("set", "sample.plugin", config),
    ]

def test_facade_forwards_component_catalog_read():
    class Client:
        def __init__(self):
            self.calls = 0

        def list_component_catalog(self):
            self.calls += 1
            return [{"plugin_id": "sample.plugin", "component_id": "sample.tool"}]

    client = Client()
    facade = ToolboxRuntimeOwnerFacade(client)
    assert facade.list_component_catalog() == [
        {"plugin_id": "sample.plugin", "component_id": "sample.tool"}
    ]
    assert client.calls == 1



def test_facade_forwards_installed_plugin_inventory_reads():
    class Client:
        def list_installed_plugins(self):
            return {"plugins": [{"id": "sample.plugin"}], "orphans": []}

        def get_installed_plugin(self, plugin_id):
            return {"id": plugin_id}

    facade = ToolboxRuntimeOwnerFacade(Client())
    assert facade.list_installed_plugins() == {
        "plugins": [{"id": "sample.plugin"}], "orphans": []
    }
    assert facade.get_installed_plugin("sample.plugin") == {
        "id": "sample.plugin"
    }



def test_facade_forwards_tool_inventory_reads():
    class Client:
        def list_plugin_tools(self, conversation_id=None):
            return [{"conversation_id": conversation_id}]

    facade = ToolboxRuntimeOwnerFacade(Client())
    assert facade.list_plugin_tools() == [{"conversation_id": None}]
    assert facade.list_plugin_tools("chat-123") == [
        {"conversation_id": "chat-123"}
    ]

def test_facade_forwards_model_tool_catalog_requests():
    class Client:
        def build_model_tool_catalog(self, conversation_id):
            return {"conversation_id": conversation_id}

    facade = ToolboxRuntimeOwnerFacade(Client())
    assert facade.build_model_tool_catalog("chat-123") == {
        "conversation_id": "chat-123"
    }


def test_facade_exposes_ephemeral_cli_tool_lifecycle_methods():
    class Client:
        def invoke_cli_tool_action(self, *args, **kwargs):
            return {"args": args, "kwargs": kwargs}

        def get_cli_tool_event(self, *args):
            return {"event": args}

        def resolve_cli_tool_approval(self, *args):
            return {"approval": args}

        def close_cli_tool_session(self, *args):
            return {"closed": args}

    facade = ToolboxRuntimeOwnerFacade(Client())
    assert facade.invoke_cli_tool_action(
        "plugin", "tool", "action", {"q": "x"}, "cli-session",
        request_id=7,
    ) == {
        "args": ("plugin", "tool", "action", {"q": "x"}, "cli-session"),
        "kwargs": {"request_id": 7},
    }
    assert facade.get_cli_tool_event("cli-session", "a" * 32) == {
        "event": ("cli-session", "a" * 32)
    }
    assert facade.resolve_cli_tool_approval(
        "cli-session", "approval", "a" * 32, "deny"
    ) == {"approval": ("cli-session", "approval", "a" * 32, "deny")}
    assert facade.close_cli_tool_session("cli-session") == {
        "closed": ("cli-session",)
    }
