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

        def bind_tool_dispatch_service(self, service):
            self.tool_dispatch_service = service

        def bind_tool_invocation_service(self, *, dispatch=None):
            constructed["invocation_dispatch"] = dispatch
            self.tool_invocation_service = object()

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
    assert context.tool_invocation_service is not None
    assert constructed["invocation_dispatch"] is None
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


def test_application_dispatches_allowlisted_runtime_operations_and_rejects_unknown_fields():
    calls = []
    runtime = SimpleNamespace(
        plugin_runtime_snapshot=lambda: {"plugins": {"sample.plugin": {"state": "stopped"}}},
        start_auto_start_tools=lambda: calls.append(("auto-start",)),
        start_plugin_components=lambda plugin_id, **kwargs: (
            calls.append(("start", plugin_id, kwargs)) or {"plugin_id": plugin_id, "state": "running"}
        ),
        stop_plugin_components=lambda plugin_id: (
            calls.append(("stop", plugin_id)) or {"plugin_id": plugin_id, "state": "stopped"}
        ),
        force_shutdown_plugin_components=lambda plugin_id: (
            calls.append(("force", plugin_id)) or {"plugin_id": plugin_id, "state": "stopped"}
        ),
    )
    application = application_module.ToolboxApplication(
        context=object(),
        runtime_graph=SimpleNamespace(toolbox_application_runtime=runtime),
    )

    assert application.dispatch("toolbox.runtime.snapshot", {}) == {
        "plugins": {"sample.plugin": {"state": "stopped"}}
    }
    assert application.dispatch("toolbox.runtime.auto-start", {}) == {"started": True}
    assert application.dispatch(
        "toolbox.runtime.start",
        {"plugin_id": "sample.plugin", "tool_component_ids": ["tool-a"]},
    ) == {"plugin_id": "sample.plugin", "state": "running"}
    assert application.dispatch(
        "toolbox.runtime.stop", {"plugin_id": "sample.plugin"}
    ) == {"plugin_id": "sample.plugin", "state": "stopped"}
    assert application.dispatch(
        "toolbox.runtime.force-shutdown", {"plugin_id": "sample.plugin"}
    ) == {"plugin_id": "sample.plugin", "state": "stopped"}

    assert calls[0] == ("auto-start",)
    assert calls[1][0:2] == ("start", "sample.plugin")
    assert calls[1][2]["tool_component_ids"] == ["tool-a"]
    assert calls[2] == ("stop", "sample.plugin")
    assert calls[3] == ("force", "sample.plugin")

    import pytest
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch("toolbox.runtime.stop", {
            "plugin_id": "sample.plugin", "arbitrary_method": "shutdown"
        })
    with pytest.raises(ValueError, match="plugin_id"):
        application.dispatch("toolbox.runtime.stop", {"plugin_id": ""})
    with pytest.raises(ValueError, match="Unsupported"):
        application.dispatch("toolbox.runtime.delete-everything", {})


def test_application_dispatch_validates_nested_integration_selections():
    runtime = SimpleNamespace(
        start_plugin_components=lambda *_args, **kwargs: kwargs
    )
    application = application_module.ToolboxApplication(
        context=object(),
        runtime_graph=SimpleNamespace(toolbox_application_runtime=runtime),
    )
    selection = {
        "tool_plugin_id": "sample.plugin",
        "tool_component_id": "tool",
        "integration_plugin_id": "sample.plugin",
        "integration_component_id": "integration",
        "instance_id": "primary",
    }
    result = application.dispatch(
        "toolbox.runtime.start",
        {"plugin_id": "sample.plugin", "integration_selections": [selection]},
    )
    assert result["integration_selections"] == [selection]

    import pytest
    with pytest.raises(ValueError, match="invalid selection"):
        application.dispatch(
            "toolbox.runtime.start",
            {"plugin_id": "sample.plugin", "integration_selections": [{"instance_id": "primary"}]},
        )


def test_application_dispatch_validates_and_routes_declared_tool_actions():
    calls = []

    class Dispatcher:
        def dispatch(self, *args, **kwargs):
            calls.append((args, kwargs))
            return {"ok": True, "result": {"content": "done"}}

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_dispatch_service=Dispatcher()),
        runtime_graph=object(),
    )
    payload = {
        "plugin_id": "sample.plugin",
        "component_id": "web-search",
        "action_id": "search",
        "arguments": {"query": "hello"},
        "conversation_id": "chat-1",
        "operation_id": "a" * 32,
        "request_id": 41,
        "tool_call_id": "call-1",
        "tool_name": "web_search",
    }
    assert application.dispatch("toolbox.tool.dispatch", payload) == {
        "ok": True, "result": {"content": "done"}
    }
    assert calls == [(
        ("sample.plugin", "web-search", "search", {"query": "hello"}),
        {
            "conversation_id": "chat-1",
            "operation_id": "a" * 32,
            "request_id": 41,
            "tool_call_id": "call-1",
            "tool_name": "web_search",
        },
    )]

    import pytest
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.tool.dispatch", {**payload, "arbitrary_method": "stop"}
        )
    with pytest.raises(ValueError, match="arguments"):
        application.dispatch(
            "toolbox.tool.dispatch", {**payload, "arguments": []}
        )



def test_application_dispatches_tool_invocation_with_owner_created_trusted_context():
    from vramd.plugins.action_authorization import ActionExecutionContext
    import pytest

    calls = []

    class Invocation:
        def invoke(self, *args, **kwargs):
            calls.append((args, kwargs))
            return {
                "ok": False,
                "approval_request": {
                    "request_id": "approval-1",
                    "permissions": ("network", "read"),
                },
                "tool_event_id": "a" * 32,
            }

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_invocation_service=Invocation()),
        runtime_graph=object(),
    )
    result = application.dispatch(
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
    )

    args, kwargs = calls[0]
    assert args[:4] == (
        "sample.plugin", "web-search", "search", {"query": "hello"}
    )
    trusted_context = args[4]
    assert isinstance(trusted_context, ActionExecutionContext)
    assert trusted_context.scope_type == "chat"
    assert trusted_context.scope_id == "chat-1"
    assert trusted_context.tools_enabled is True
    assert trusted_context.tool_active is True
    assert trusted_context.tool_event_id is None
    assert kwargs == {
        "request_id": 41,
        "new_tool_event_id": "c" * 32,
        "tool_call_id": "call-1",
        "tool_name": "web_search",
    }
    assert result["approval_request"]["permissions"] == ["network", "read"]
    assert result["tool_event_id"] == "a" * 32

    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.tool.invoke",
            {
                "plugin_id": "sample.plugin",
                "component_id": "web-search",
                "action_id": "search",
                "arguments": {},
                "conversation_id": "chat-1",
                "tools_enabled": False,
            },
        )
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.tool.invoke",
            {
                "plugin_id": "sample.plugin",
                "component_id": "web-search",
                "action_id": "search",
                "arguments": {},
                "conversation_id": "chat-1",
                "approval_token": "must-not-cross-ipc",
            },
        )



def test_application_invocation_failure_preserves_only_safe_error_and_event_identity():
    from vramd.plugins.action_authorization import ActionAuthorizationError

    class Invocation:
        def invoke(self, *_args, **_kwargs):
            error = ActionAuthorizationError(
                "Action requires approval in this execution scope.",
                code="action_approval_required",
            )
            error.tool_event_id = "b" * 32
            raise error

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_invocation_service=Invocation()),
        runtime_graph=object(),
    )
    result = application.dispatch(
        "toolbox.tool.invoke",
        {
            "plugin_id": "sample.plugin",
            "component_id": "tool",
            "action_id": "run",
            "arguments": {},
            "conversation_id": "chat-1",
        },
    )
    assert result == {
        "ok": False,
        "error": {
            "code": "action_approval_required",
            "message": "Action requires approval in this execution scope.",
        },
        "tool_event_id": "b" * 32,
    }


def _approval_application(decision="allow_once"):
    from vramd.plugins.action_authorization import ActionAuthorizationError

    event = {
        "id": "a" * 32,
        "conversation_id": "chat-1",
        "plugin_id": "sample.plugin",
        "component_id": "tool",
        "action_id": "read",
        "arguments": {"path": "README.md"},
        "request_id": 41,
        "tool_call_id": "call-1",
        "tool_name": "read",
        "status": "awaiting_approval",
    }
    class Database:
        def get_tool_event(self, event_id):
            assert event_id == event["id"]
            return dict(event)
        def update_tool_event(self, conversation_id, event_id, status, *, error=None):
            assert conversation_id == "chat-1"
            assert event_id == event["id"]
            event["status"] = status
            if error is not None:
                event["error"] = error
            return dict(event)
    class Authorization:
        calls = []
        def approve_once_for_context(self, *args):
            self.calls.append(("allow_once", args))
            return "owner-only-token"
        def remember_for_context(self, *args):
            self.calls.append(("remember", args))
        def deny_for_context(self, *args):
            self.calls.append(("deny", args))
    class Availability:
        def require_available(self, *args):
            self.calls.append(args)
        calls = []
    class Invocation:
        def invoke(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            event["status"] = "completed"
            return {"ok": True, "result": {"text": "done"}}
        calls = []
    database, authorization, availability, invocation = (
        Database(), Authorization(), Availability(), Invocation()
    )
    context = SimpleNamespace(
        conversation_database_provider=lambda: database,
        action_authorization=authorization,
        tool_availability=availability,
        tool_invocation_service=invocation,
    )
    application = application_module.ToolboxApplication(context=context, runtime_graph=object())
    return application, event, authorization, availability, invocation


def test_application_resolves_allow_once_inside_owner_and_reuses_exact_event():
    from vramd.plugins.action_authorization import ActionExecutionContext
    application, event, authorization, availability, invocation = _approval_application()
    result = application.dispatch("toolbox.tool.approval.resolve", {
        "request_id": "approval-1", "tool_event_id": "a" * 32, "decision": "allow_once"
    })
    assert result["status"] == "completed"
    assert result["outcome"] == {
        "ok": True, "status": "completed", "tool_event_id": "a" * 32,
        "result": {"text": "done"},
    }
    assert event["status"] == "completed"
    assert authorization.calls[0][0] == "allow_once"
    assert availability.calls == [("sample.plugin", "tool", "chat-1")]
    args, kwargs = invocation.calls[0]
    assert isinstance(args[4], ActionExecutionContext)
    assert args[4].scope_id == "chat-1"
    assert kwargs == {
        "approval_token": "owner-only-token", "tool_event_id": "a" * 32,
        "request_id": 41, "tool_call_id": "call-1", "tool_name": "read",
    }


def test_application_denies_exact_pending_event_without_invoking_tool():
    application, event, authorization, _availability, invocation = _approval_application()
    result = application.dispatch("toolbox.tool.approval.resolve", {
        "request_id": "approval-1", "tool_event_id": "a" * 32, "decision": "deny"
    })
    assert result["status"] == "cancelled"
    assert result["outcome"]["error"]["code"] == "user_denied"
    assert event["status"] == "cancelled"
    assert authorization.calls[0][0] == "deny"
    assert invocation.calls == []


def test_application_approval_resolution_rejects_mismatched_request_without_consuming_it():
    from vramd.plugins.action_authorization import ActionAuthorizationError
    application, event, authorization, _availability, _invocation = _approval_application()
    def mismatch(*_args):
        raise ActionAuthorizationError("Approval request does not match.", code="approval_request_mismatch")
    authorization.approve_once_for_context = mismatch
    import pytest
    with pytest.raises(ActionAuthorizationError) as error:
        application.dispatch("toolbox.tool.approval.resolve", {
            "request_id": "wrong-request", "tool_event_id": "a" * 32, "decision": "allow_once"
        })
    assert error.value.code == "approval_request_mismatch"
    assert event["status"] == "awaiting_approval"


def test_application_approval_resolution_rejects_untrusted_payload_fields():
    application, *_ = _approval_application()
    import pytest
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch("toolbox.tool.approval.resolve", {
            "request_id": "approval-1", "tool_event_id": "a" * 32,
            "decision": "allow_once", "plugin_id": "attacker.plugin",
        })


def test_application_remembers_approval_before_continuing_same_event():
    application, event, authorization, _availability, invocation = _approval_application()
    result = application.dispatch("toolbox.tool.approval.resolve", {
        "request_id": "approval-1", "tool_event_id": "a" * 32, "decision": "remember"
    })
    assert result["status"] == "completed"
    assert authorization.calls[0][0] == "remember"
    assert invocation.calls[0][1]["approval_token"] is None
    assert invocation.calls[0][1]["tool_event_id"] == event["id"]


def test_application_closes_event_when_approval_continuation_is_rejected():
    from vramd.plugins.action_authorization import ActionAuthorizationError
    application, event, authorization, _availability, _invocation = _approval_application()
    def rejected(*_args):
        raise ActionAuthorizationError("Approval expired.", code="approval_request_expired")
    authorization.approve_once_for_context = rejected
    result = application.dispatch("toolbox.tool.approval.resolve", {
        "request_id": "approval-1", "tool_event_id": "a" * 32, "decision": "allow_once"
    })
    assert result["status"] == "failed"
    assert result["outcome"]["error"] == {
        "code": "approval_request_expired",
        "message": "Approved Tool action could not be continued.",
    }
    assert event["status"] == "failed"


def test_application_dispatches_tool_cancel_and_force_quit_through_canonical_control():
    calls = []

    class Control:
        def cancel_plugin_action(self, conversation_id, tool_event_id):
            calls.append(("cancel", conversation_id, tool_event_id))
            return {"tool_event_id": tool_event_id, "cancel_requested": True}

        def force_quit_plugin_action(self, conversation_id, tool_event_id):
            calls.append(("force-quit", conversation_id, tool_event_id))
            return {"tool_event_id": tool_event_id, "force_quit": True}

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_operation_control=Control()),
        runtime_graph=object(),
    )
    payload = {"conversation_id": "chat-1", "tool_event_id": "a" * 32}
    assert application.dispatch("toolbox.tool.cancel", payload) == {
        "tool_event_id": "a" * 32, "cancel_requested": True,
    }
    assert application.dispatch("toolbox.tool.force-quit", payload) == {
        "tool_event_id": "a" * 32, "force_quit": True,
    }
    assert calls == [
        ("cancel", "chat-1", "a" * 32),
        ("force-quit", "chat-1", "a" * 32),
    ]


def test_application_tool_operation_control_rejects_untrusted_or_malformed_payloads():
    import pytest

    class Control:
        def cancel_plugin_action(self, *_args):
            raise AssertionError("invalid payload must not reach control")
        force_quit_plugin_action = cancel_plugin_action

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_operation_control=Control()),
        runtime_graph=object(),
    )
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch("toolbox.tool.cancel", {
            "conversation_id": "chat-1", "tool_event_id": "a" * 32,
            "cancel_callback": "not-allowed",
        })
    with pytest.raises(ValueError, match="tool_event_id"):
        application.dispatch("toolbox.tool.force-quit", {
            "conversation_id": "chat-1", "tool_event_id": "../process",
        })
    with pytest.raises(ValueError, match="conversation_id"):
        application.dispatch("toolbox.tool.cancel", {
            "conversation_id": "", "tool_event_id": "a" * 32,
        })


def test_application_invocation_rejects_invalid_host_event_identity():
    import pytest

    class Invocation:
        def invoke(self, *_args, **_kwargs):
            raise AssertionError("invalid event identity must be rejected before invocation")

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_invocation_service=Invocation()),
        runtime_graph=object(),
    )
    with pytest.raises(ValueError, match="new_tool_event_id"):
        application.dispatch("toolbox.tool.invoke", {
            "plugin_id": "sample.plugin",
            "component_id": "tool",
            "action_id": "read",
            "arguments": {},
            "conversation_id": "chat-1",
            "new_tool_event_id": "../not-an-event",
        })


def test_application_returns_bounded_durable_tool_event_projection():
    event_id = "d" * 32

    class Database:
        def get_tool_event(self, requested_id):
            assert requested_id == event_id
            return {
                "id": event_id,
                "conversation_id": "chat-1",
                "plugin_id": "sample.plugin",
                "component_id": "tool",
                "action_id": "read",
                "request_id": 41,
                "tool_call_id": "call-1",
                "tool_name": "read",
                "status": "running",
                "arguments": {"secret": "not-returned"},
                "result": {"large": "not-returned"},
                "error": None,
                "created_at": 1.0,
                "updated_at": 2.0,
            }

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(
            conversation_database_provider=lambda: Database()
        ),
        runtime_graph=object(),
    )
    snapshot = application.dispatch(
        "toolbox.tool.event.get", {"tool_event_id": event_id}
    )

    assert snapshot == {
        "id": event_id,
        "conversation_id": "chat-1",
        "plugin_id": "sample.plugin",
        "component_id": "tool",
        "action_id": "read",
        "request_id": 41,
        "tool_call_id": "call-1",
        "tool_name": "read",
        "status": "running",
        "error": None,
        "created_at": 1.0,
        "updated_at": 2.0,
    }
    assert "arguments" not in snapshot
    assert "result" not in snapshot


def test_application_installs_package_and_exposes_bounded_progress(monkeypatch):
    calls = []

    class PackageService:
        def __init__(self, **kwargs):
            calls.append(("init", kwargs))

        def install_package(self, package_path, *, progress_callback=None):
            calls.append(("install", package_path))
            progress_callback("Validating package")
            progress_callback("Installing dependencies")
            return {
                "id": "sample.plugin",
                "version": "1.0.0",
                "installed_at": "2026-12-31T00:00:00Z",
                "status": "installed",
            }

    monkeypatch.setattr(application_module, "PackageManagementService", PackageService)
    monkeypatch.setattr(application_module, "PythonArtifactCache", lambda: "artifact-cache")
    context = SimpleNamespace(
        registry="registry",
        plugin_root=Path("/plugins"),
        installation_state_store=SimpleNamespace(path=Path("/state/installation_manager.json")),
        plugin_config_store="config-store",
    )
    application = application_module.ToolboxApplication(
        context=context, runtime_graph=object()
    )
    operation_id = "a" * 32

    result = application.dispatch(
        "toolbox.package.install",
        {"package_path": "/tmp/upload.bvrplugin", "operation_id": operation_id},
    )
    assert result == {
        "id": "sample.plugin",
        "version": "1.0.0",
        "installed_at": "2026-12-31T00:00:00Z",
        "status": "installed",
    }
    assert calls[0][0] == "init"
    assert calls[1] == ("install", "/tmp/upload.bvrplugin")

    progress = application.dispatch(
        "toolbox.package.install.progress",
        {"operation_id": operation_id, "after_sequence": 0},
    )
    assert progress == {
        "started": True,
        "finished": True,
        "events": [
            {"sequence": 1, "message": "Validating package"},
            {"sequence": 2, "message": "Installing dependencies"},
        ],
        "last_sequence": 2,
    }
    assert application.dispatch(
        "toolbox.package.install.progress",
        {"operation_id": operation_id, "after_sequence": 1},
    )["events"] == [{"sequence": 2, "message": "Installing dependencies"}]
    assert application.dispatch(
        "toolbox.package.install.progress.close",
        {"operation_id": operation_id},
    ) == {"closed": True}
    assert application.dispatch(
        "toolbox.package.install.progress",
        {"operation_id": operation_id},
    )["started"] is False


def test_application_package_install_progress_rejects_invalid_id_and_active_close():
    import pytest

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(), runtime_graph=object()
    )
    with pytest.raises(ValueError, match="operation_id"):
        application.dispatch(
            "toolbox.package.install.progress",
            {"operation_id": "../unsafe"},
        )
    operation_id = "b" * 32
    application._begin_package_install_progress(operation_id)
    with pytest.raises(RuntimeError, match="still active"):
        application.dispatch(
            "toolbox.package.install.progress.close",
            {"operation_id": operation_id},
        )
    application._finish_package_install_progress(operation_id)
    assert application.dispatch(
        "toolbox.package.install.progress.close",
        {"operation_id": operation_id},
    ) == {"closed": True}


def test_application_updates_package_inside_owner_runtime_mutation_guards(monkeypatch):
    from contextlib import contextmanager
    import pytest

    calls = []

    class PluginRuntime:
        @contextmanager
        def mutation_guard(self, plugin_id, *, stop_if_active=False):
            calls.append(("plugin-enter", plugin_id, stop_if_active))
            try:
                yield
            finally:
                calls.append(("plugin-exit", plugin_id))

    class IntegrationRuntime:
        def begin_package_mutation(self, plugin_id):
            calls.append(("integration-begin", plugin_id))

        def end_package_mutation(self, plugin_id):
            calls.append(("integration-end", plugin_id))

    class ServiceRuntime:
        def active_references(self):
            calls.append(("active-references",))
            return [{"provider_installation_id": "service-1"}]

    class PackageService:
        def __init__(self, **kwargs):
            calls.append(("service-init", kwargs))

        def update_package(self, plugin_id, package_path, **kwargs):
            calls.append(("update", plugin_id, package_path, kwargs))
            return SimpleNamespace(
                plugin_id=plugin_id,
                plugin_version="2.0.0",
                installed_at="2026-12-31T00:00:00Z",
            )

    monkeypatch.setattr(application_module, "PackageManagementService", PackageService)
    monkeypatch.setattr(application_module, "PythonArtifactCache", lambda: "artifact-cache")
    context = SimpleNamespace(
        registry="registry",
        plugin_root=Path("/plugins"),
        installation_state_store=SimpleNamespace(path=Path("/state/installation_manager.json")),
        plugin_config_store="config-store",
    )
    graph = SimpleNamespace(
        plugin_runtime_service=PluginRuntime(),
        integration_process_runtime=IntegrationRuntime(),
        managed_component_runtime=SimpleNamespace(service_runtime=ServiceRuntime()),
    )
    application = application_module.ToolboxApplication(context=context, runtime_graph=graph)

    result = application.dispatch(
        "toolbox.package.update",
        {"plugin_id": "sample.plugin", "package_path": "/tmp/update.bvrplugin"},
    )

    assert result == {
        "plugin_id": "sample.plugin",
        "version": "2.0.0",
        "installed_at": "2026-12-31T00:00:00Z",
        "status": "updated",
        "cleanup_pending": False,
        "cleanup_name": None,
    }
    assert [item[0] for item in calls] == [
        "plugin-enter", "integration-begin", "active-references",
        "service-init", "update", "integration-end", "plugin-exit",
    ]
    assert calls[0] == ("plugin-enter", "sample.plugin", True)
    update = next(item for item in calls if item[0] == "update")
    assert update[1:3] == ("sample.plugin", "/tmp/update.bvrplugin")
    assert update[3]["active_references"] == [
        {"provider_installation_id": "service-1"}
    ]

    for invalid_path in ("", "relative-package.bvrplugin", "bad\x00path"):
        with pytest.raises(ValueError, match="package_path"):
            application.dispatch(
                "toolbox.package.update",
                {"plugin_id": "sample.plugin", "package_path": invalid_path},
            )


def test_application_uninstalls_package_inside_owner_runtime_mutation_guards(monkeypatch):
    from contextlib import contextmanager
    import pytest

    calls = []

    class PluginRuntime:
        @contextmanager
        def mutation_guard(self, plugin_id):
            calls.append(("plugin-guard-enter", plugin_id))
            try:
                yield
            finally:
                calls.append(("plugin-guard-exit", plugin_id))

    class IntegrationRuntime:
        def begin_package_mutation(self, plugin_id):
            calls.append(("integration-begin", plugin_id))

        def end_package_mutation(self, plugin_id):
            calls.append(("integration-end", plugin_id))

    class ServiceRuntime:
        def active_references(self):
            calls.append(("active-references",))
            return [{"provider_installation_id": "service-1"}]

    class ManagedComponentRuntime:
        service_runtime = ServiceRuntime()

        def stop_service_dependencies(self, plugin_id, component_id):
            calls.append(("release-service", plugin_id, component_id))

    class PackageService:
        def __init__(self, **kwargs):
            calls.append(("service-init", kwargs))

        def uninstall_package(self, plugin_id, **kwargs):
            calls.append(("uninstall", plugin_id, kwargs))
            return {
                "result": SimpleNamespace(
                    plugin_id=plugin_id,
                    status="removed",
                    cleanup_path=None,
                    data_policy=kwargs["data_policy"],
                    configuration_cleanup="retained",
                    credentials_cleanup="retained",
                ),
                "cleanup_pending": False,
                "service_cleanup_failed": False,
                "operation_id": "operation-1",
            }

    monkeypatch.setattr(application_module, "PackageManagementService", PackageService)
    monkeypatch.setattr(application_module, "PythonArtifactCache", lambda: "artifact-cache")
    context = SimpleNamespace(
        registry="registry",
        plugin_root=Path("/plugins"),
        installation_state_store=SimpleNamespace(path=Path("/state/installation_manager.json")),
        plugin_config_store="config-store",
        credential_store_state=SimpleNamespace(value=None),
    )
    graph = SimpleNamespace(
        plugin_runtime_service=PluginRuntime(),
        integration_process_runtime=IntegrationRuntime(),
        managed_component_runtime=ManagedComponentRuntime(),
    )
    application = application_module.ToolboxApplication(context=context, runtime_graph=graph)

    result = application.dispatch(
        "toolbox.package.uninstall",
        {"plugin_id": "sample.plugin", "data_policy": "retain"},
    )

    assert result == {
        "plugin_id": "sample.plugin",
        "status": "removed",
        "cleanup_pending": False,
        "cleanup_name": None,
        "data_policy": "retain",
        "configuration_cleanup": "retained",
        "credentials_cleanup": "retained",
        "service_cleanup_failed": False,
        "operation_id": "operation-1",
    }
    assert [item[0] for item in calls] == [
        "plugin-guard-enter",
        "integration-begin",
        "active-references",
        "service-init",
        "uninstall",
        "integration-end",
        "plugin-guard-exit",
    ]
    uninstall = next(item for item in calls if item[0] == "uninstall")
    assert uninstall[2]["active_references"] == [
        {"provider_installation_id": "service-1"}
    ]
    assert uninstall[2]["release_service_dependencies"] == (
        graph.managed_component_runtime.stop_service_dependencies
    )

    with pytest.raises(ValueError, match="data_policy"):
        application.dispatch(
            "toolbox.package.uninstall",
            {"plugin_id": "sample.plugin", "data_policy": "discard"},
        )


def test_application_uninstall_delete_policy_uses_owner_credential_store(monkeypatch):
    from contextlib import contextmanager

    calls = []
    credential_store = object()

    class CredentialState:
        value = None

        def get_or_create(self):
            calls.append(("credential-store",))
            self.value = credential_store
            return credential_store

    class PluginRuntime:
        @contextmanager
        def mutation_guard(self, _plugin_id):
            yield

    class IntegrationRuntime:
        def begin_package_mutation(self, _plugin_id):
            pass

        def end_package_mutation(self, _plugin_id):
            pass

    class PackageService:
        def __init__(self, **kwargs):
            calls.append(("service-init", kwargs["credential_store"]))

        def uninstall_package(self, plugin_id, **kwargs):
            return {
                "result": SimpleNamespace(
                    plugin_id=plugin_id, status="removed", cleanup_path=None,
                    data_policy=kwargs["data_policy"],
                    configuration_cleanup="deleted", credentials_cleanup="deleted",
                ),
                "cleanup_pending": False, "service_cleanup_failed": False,
                "operation_id": "operation-2",
            }

    monkeypatch.setattr(application_module, "PackageManagementService", PackageService)
    monkeypatch.setattr(application_module, "PythonArtifactCache", lambda: None)
    context = SimpleNamespace(
        registry="registry", plugin_root=Path("/plugins"),
        installation_state_store=object(), plugin_config_store="config",
        credential_store_state=CredentialState(),
    )
    graph = SimpleNamespace(
        plugin_runtime_service=PluginRuntime(),
        integration_process_runtime=IntegrationRuntime(),
        managed_component_runtime=SimpleNamespace(service_runtime=None, stop_service_dependencies=lambda *_: None),
    )
    application = application_module.ToolboxApplication(context=context, runtime_graph=graph)

    application.dispatch(
        "toolbox.package.uninstall",
        {"plugin_id": "sample.plugin", "data_policy": "delete"},
    )

    assert calls == [("credential-store",), ("service-init", credential_store)]

def test_application_lists_approval_records_through_authorization_service():
    approvals = [{
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "action_id": "run",
    }]
    calls = []
    authorization = SimpleNamespace(
        list_approvals=lambda scope_type, scope_id: (
            calls.append((scope_type, scope_id)) or approvals
        )
    )
    application = application_module.ToolboxApplication(
        context=SimpleNamespace(action_authorization=authorization),
        runtime_graph=SimpleNamespace(),
    )

    assert application.dispatch("toolbox.approvals.list", {
        "scope_type": "chat", "scope_id": "chat-1",
    }) == {"approvals": approvals}
    assert calls == [("chat", "chat-1")]

    import pytest
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch("toolbox.approvals.list", {
            "scope_type": "chat", "scope_id": "chat-1", "extra": True,
        })

def test_application_reads_per_plugin_runtime_status():
    runtime = SimpleNamespace(
        status=lambda plugin_id: {
            "plugin_id": plugin_id, "state": "stopped", "pid": None,
        }
    )
    application = application_module.ToolboxApplication(
        context=SimpleNamespace(),
        runtime_graph=SimpleNamespace(
            toolbox_application_runtime=SimpleNamespace(plugin_runtime=runtime)
        ),
    )

    assert application.dispatch("toolbox.runtime.plugin-status", {
        "plugin_id": "sample.plugin",
    }) == {"plugin_id": "sample.plugin", "state": "stopped", "pid": None}

def test_application_reads_and_updates_global_toolbox_auto_start_setting():
    values = {"enabled": False}
    store = SimpleNamespace(
        get_auto_start_enabled=lambda: values["enabled"],
        set_auto_start_enabled=lambda enabled: values.update(enabled=enabled) or enabled,
    )
    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_availability_store=store),
        runtime_graph=SimpleNamespace(),
    )

    assert application.dispatch("toolbox.settings.get", {}) == {
        "auto_start_enabled": False
    }
    assert application.dispatch(
        "toolbox.settings.set", {"auto_start_enabled": True}
    ) == {"auto_start_enabled": True}
    assert application.dispatch("toolbox.settings.get", {}) == {
        "auto_start_enabled": True
    }

    import pytest
    with pytest.raises(ValueError, match="must be a boolean"):
        application.dispatch("toolbox.settings.set", {"auto_start_enabled": "true"})
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch("toolbox.settings.set", {
            "auto_start_enabled": False, "extra": True
        })

def test_application_sets_global_tool_availability_through_owner_service():
    calls = []
    service = SimpleNamespace(
        set_global=lambda plugin_id, component_id, enabled: (
            calls.append((plugin_id, component_id, enabled))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "global_enabled": enabled,
            }
        )
    )
    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_availability=service),
        runtime_graph=SimpleNamespace(),
    )

    result = application.dispatch(
        "toolbox.tools.availability.set",
        {
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "enabled": True,
        },
    )

    assert result == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "global_enabled": True,
    }
    assert calls == [("sample.plugin", "sample_tool", True)]

    import pytest
    with pytest.raises(ValueError, match="must be a boolean"):
        application.dispatch(
            "toolbox.tools.availability.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "enabled": 1,
            },
        )
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.tools.availability.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "enabled": True,
                "conversation_id": "chat-1",
            },
        )


def test_application_sets_chat_tool_availability_through_context():
    calls = []
    context = SimpleNamespace(
        set_tool_chat_availability=lambda plugin_id, component_id, conversation_id, active: (
            calls.append((plugin_id, component_id, conversation_id, active))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "conversation_id": conversation_id,
                "chat_override": active,
                "available": active,
            }
        )
    )
    application = application_module.ToolboxApplication(
        context=context, runtime_graph=SimpleNamespace()
    )

    payload = {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "conversation_id": "chat-1",
        "active": False,
    }
    assert application.dispatch(
        "toolbox.tools.availability.chat.set", payload
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "conversation_id": "chat-1",
        "chat_override": False,
        "available": False,
    }
    assert calls == [("sample.plugin", "sample_tool", "chat-1", False)]

    import pytest
    with pytest.raises(ValueError, match="boolean or null"):
        application.dispatch(
            "toolbox.tools.availability.chat.set",
            {**payload, "active": 1},
        )
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.tools.availability.chat.set",
            {**payload, "enabled": False},
        )


def test_application_sets_any_chat_authorization_through_context():
    calls = []
    service = SimpleNamespace(
        set_any_chat_authorized=lambda plugin_id, component_id, enabled: (
            calls.append((plugin_id, component_id, enabled))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "any_chat_authorized": enabled,
            }
        )
    )
    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_availability=service),
        runtime_graph=SimpleNamespace(),
    )

    assert application.dispatch(
        "toolbox.tools.any-chat-authorization.set",
        {
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "enabled": True,
        },
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "any_chat_authorized": True,
    }
    assert calls == [("sample.plugin", "sample_tool", True)]

    import pytest
    with pytest.raises(ValueError, match="must be a boolean"):
        application.dispatch(
            "toolbox.tools.any-chat-authorization.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "enabled": 1,
            },
        )
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.tools.any-chat-authorization.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "enabled": True,
                "conversation_id": "chat-1",
            },
        )


def test_application_sets_tool_summary_preference_through_context():
    calls = []
    context = SimpleNamespace(
        set_tool_summary_preference=lambda plugin_id, component_id, enabled: (
            calls.append((plugin_id, component_id, enabled))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "summary_enabled_default": True,
                "summary_enabled_override": enabled,
                "summary_enabled": True if enabled is None else enabled,
            }
        )
    )
    application = application_module.ToolboxApplication(
        context=context,
        runtime_graph=SimpleNamespace(),
    )

    assert application.dispatch(
        "toolbox.tools.summary-preference.set",
        {
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "summary_enabled": None,
        },
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "summary_enabled_default": True,
        "summary_enabled_override": None,
        "summary_enabled": True,
    }
    assert calls == [("sample.plugin", "sample_tool", None)]

    import pytest
    with pytest.raises(ValueError, match="boolean or null"):
        application.dispatch(
            "toolbox.tools.summary-preference.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "summary_enabled": 1,
            },
        )
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.tools.summary-preference.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "summary_enabled": True,
                "conversation_id": "chat-1",
            },
        )


def test_application_sets_tool_auto_start_preference_through_context():
    calls = []
    context = SimpleNamespace(
        set_tool_auto_start_preference=lambda plugin_id, component_id, enabled: (
            calls.append((plugin_id, component_id, enabled))
            or {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "auto_start": enabled,
            }
        )
    )
    application = application_module.ToolboxApplication(
        context=context,
        runtime_graph=SimpleNamespace(),
    )

    assert application.dispatch(
        "toolbox.tools.auto-start.set",
        {
            "plugin_id": "sample.plugin",
            "component_id": "sample_tool",
            "enabled": True,
        },
    ) == {
        "plugin_id": "sample.plugin",
        "component_id": "sample_tool",
        "auto_start": True,
    }
    assert calls == [("sample.plugin", "sample_tool", True)]

    import pytest
    with pytest.raises(ValueError, match="must be a boolean"):
        application.dispatch(
            "toolbox.tools.auto-start.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "enabled": 1,
            },
        )
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.tools.auto-start.set",
            {
                "plugin_id": "sample.plugin",
                "component_id": "sample_tool",
                "enabled": True,
                "conversation_id": "chat-1",
            },
        )


def test_application_dispatches_bounded_sandbox_policy_operations():
    calls = []
    context = SimpleNamespace(
        sandbox_policy_snapshot=lambda: {"global_defaults": {}, "plugin_overrides": {}},
        set_global_sandbox_policy_defaults=lambda value: (
            calls.append(("global", value)) or {"global_defaults": value}
        ),
        set_plugin_sandbox_policy_overrides=lambda plugin_id, value: (
            calls.append(("plugin", plugin_id, value))
            or {"plugin_id": plugin_id, "overrides": value}
        ),
        clear_plugin_sandbox_policy_overrides=lambda plugin_id: (
            calls.append(("clear", plugin_id))
            or {"plugin_id": plugin_id, "cleared": True}
        ),
    )
    application = application_module.ToolboxApplication(
        context=context, runtime_graph=SimpleNamespace()
    )

    assert application.dispatch("toolbox.sandbox-policy.get", {}) == {
        "global_defaults": {}, "plugin_overrides": {}
    }
    assert application.dispatch(
        "toolbox.sandbox-policy.global.set",
        {"global_defaults": {"network_access": True}},
    ) == {"global_defaults": {"network_access": True}}
    assert application.dispatch(
        "toolbox.sandbox-policy.plugin.set",
        {"plugin_id": "sample.plugin", "overrides": {"process_execution": False}},
    ) == {
        "plugin_id": "sample.plugin", "overrides": {"process_execution": False}
    }
    assert application.dispatch(
        "toolbox.sandbox-policy.plugin.clear", {"plugin_id": "sample.plugin"}
    ) == {"plugin_id": "sample.plugin", "cleared": True}
    assert calls == [
        ("global", {"network_access": True}),
        ("plugin", "sample.plugin", {"process_execution": False}),
        ("clear", "sample.plugin"),
    ]

    import pytest
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.sandbox-policy.global.set",
            {"global_defaults": {}, "extra": True},
        )
    with pytest.raises(ValueError, match="must be an object"):
        application.dispatch(
            "toolbox.sandbox-policy.plugin.set",
            {"plugin_id": "sample.plugin", "overrides": []},
        )
    with pytest.raises(ValueError, match="plugin_id"):
        application.dispatch(
            "toolbox.sandbox-policy.plugin.clear", {"plugin_id": ""}
        )


def test_application_dispatches_global_integration_instance_operations():
    import pytest

    calls = []
    context = SimpleNamespace(
        list_integration_instances=lambda plugin_id=None, component_id=None: (
            {"data": [], "readiness": None}
        ),
        get_integration_instance=lambda plugin_id, component_id, instance_id: (
            {"plugin_id": plugin_id, "component_id": component_id, "instance_id": instance_id}
        ),
        create_integration_instance=lambda *args: calls.append(("create", *args) ) or {"created": True},
        update_integration_instance=lambda *args: calls.append(("update", *args) ) or {"updated": True},
        remove_integration_instance=lambda *args: calls.append(("remove", *args) ) or {"removed": True},
    )
    application = application_module.ToolboxApplication(
        context=context, runtime_graph=SimpleNamespace()
    )

    assert application.dispatch("toolbox.integration-instances.list", {}) == {
        "data": [], "readiness": None
    }
    assert application.dispatch(
        "toolbox.integration-instances.list",
        {"plugin_id": "sample.plugin", "component_id": "sample.integration"},
    ) == {"data": [], "readiness": None}
    assert application.dispatch(
        "toolbox.integration-instances.get",
        {"plugin_id": "sample.plugin", "component_id": "sample.integration", "instance_id": "personal"},
    )["instance_id"] == "personal"
    assert application.dispatch(
        "toolbox.integration-instances.create",
        {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal", "config": {"region": "eu"}, "enabled": True,
        },
    ) == {"created": True}
    assert application.dispatch(
        "toolbox.integration-instances.update",
        {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal", "config": {"region": "us"}, "enabled": False,
        },
    ) == {"updated": True}
    assert application.dispatch(
        "toolbox.integration-instances.remove",
        {
            "plugin_id": "sample.plugin", "component_id": "sample.integration",
            "instance_id": "personal",
        },
    ) == {"removed": True}
    assert [item[0] for item in calls] == ["create", "update", "remove"]

    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.integration-instances.list", {"unexpected": True}
        )
    with pytest.raises(ValueError, match="supplied together"):
        application.dispatch(
            "toolbox.integration-instances.list", {"plugin_id": "sample.plugin"}
        )
    with pytest.raises(ValueError, match="must be an object"):
        application.dispatch(
            "toolbox.integration-instances.create",
            {
                "plugin_id": "sample.plugin", "component_id": "sample.integration",
                "instance_id": "personal", "config": [], "enabled": True,
            },
        )

def test_application_dispatches_global_integration_selection_operations():
    import pytest

    calls = []
    context = SimpleNamespace(
        list_global_integration_selections=lambda conversation_id=None: (
            calls.append(("list", conversation_id)) or {"data": []}
        ),
        set_global_integration_selection=lambda *args: (
            calls.append(("set", *args)) or {"saved": True, "conversation_id": None}
        ),
        clear_global_integration_selection=lambda *args: (
            calls.append(("clear", *args)) or {"cleared": True, "conversation_id": None}
        ),
        set_chat_integration_selection=lambda *args: (
            calls.append(("chat_set", *args)) or {"saved": True}
        ),
        clear_chat_integration_selection=lambda *args: (
            calls.append(("chat_clear", *args)) or {"cleared": True}
        ),
        get_chat_integration_config_overlay=lambda *args: (
            calls.append(("overlay_get", *args)) or {"overlay": {}}
        ),
        put_chat_integration_config_overlay=lambda *args: (
            calls.append(("overlay_put", *args)) or {"overlay": dict(args[-1])}
        ),
        clear_chat_integration_config_overlay=lambda *args, **kwargs: (
            calls.append(("overlay_clear", *args, kwargs)) or {"cleared": True}
        ),
        clear_chat_integration_config_overlays=lambda conversation_id: (
            calls.append(("overlay_clear_conversation", conversation_id)) or {"removed": 2}
        ),
    )
    application = application_module.ToolboxApplication(
        context=context, runtime_graph=SimpleNamespace()
    )
    assert application.dispatch("toolbox.integration-selections.list", {}) == {"data": []}
    assert application.dispatch(
        "toolbox.integration-selections.list", {"conversation_id": "chat-1"}
    ) == {"data": []}
    selection = {
        "tool_plugin_id": "sample.tool",
        "tool_component_id": "search",
        "integration_plugin_id": "sample.integration",
        "integration_component_id": "provider",
        "instance_id": "personal",
    }
    assert application.dispatch(
        "toolbox.integration-selections.set", selection
    ) == {"saved": True, "conversation_id": None}
    assert application.dispatch(
        "toolbox.integration-selections.clear",
        {key: value for key, value in selection.items() if key != "instance_id"},
    ) == {"cleared": True, "conversation_id": None}
    chat_selection = {**selection, "conversation_id": "chat-1"}
    assert application.dispatch(
        "toolbox.integration-selections.chat-set", chat_selection
    ) == {"saved": True}
    assert application.dispatch(
        "toolbox.integration-selections.chat-clear",
        {key: value for key, value in chat_selection.items() if key != "instance_id"},
    ) == {"cleared": True}
    overlay_identity = {
        "plugin_id": "sample.plugin", "component_id": "provider",
        "instance_id": "personal", "conversation_id": "chat-1",
    }
    assert application.dispatch(
        "toolbox.integration-config-overlay.get", overlay_identity
    ) == {"overlay": {}}
    assert application.dispatch(
        "toolbox.integration-config-overlay.put",
        {**overlay_identity, "overlay": {"region": "eu"}},
    ) == {"overlay": {"region": "eu"}}
    assert application.dispatch(
        "toolbox.integration-config-overlay.clear",
        {**overlay_identity, "path": ["headers", "accept"]},
    ) == {"cleared": True}
    assert application.dispatch(
        "toolbox.integration-config-overlay.clear-conversation",
        {"conversation_id": "chat-1"},
    ) == {"removed": 2}
    assert calls == [
        ("list", None),
        ("list", "chat-1"),
        ("set", "sample.tool", "search", "sample.integration", "provider", "personal"),
        ("clear", "sample.tool", "search", "sample.integration", "provider"),
        ("chat_set", "sample.tool", "search", "sample.integration", "provider", "personal", "chat-1"),
        ("chat_clear", "sample.tool", "search", "sample.integration", "provider", "chat-1"),
        ("overlay_get", "sample.plugin", "provider", "personal", "chat-1"),
        ("overlay_put", "sample.plugin", "provider", "personal", "chat-1", {"region": "eu"}),
        ("overlay_clear", "sample.plugin", "provider", "personal", "chat-1", {"path": ("headers", "accept")}),
        ("overlay_clear_conversation", "chat-1"),
    ]
    with pytest.raises(ValueError, match="must be non-empty text"):
        application.dispatch(
            "toolbox.integration-selections.set", {**selection, "instance_id": ""}
        )


def test_application_dispatches_plugin_approval_mutations():
    calls = []

    class Authorization:
        def approve_once(self, request_id):
            calls.append(("approve_once", request_id))
            return "token-1"

        def remember(self, request_id):
            calls.append(("remember", request_id))

        def revoke(self, *args):
            calls.append(("revoke", *args))
            return True

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(action_authorization=Authorization()),
        runtime_graph=SimpleNamespace(),
    )
    assert application.dispatch(
        "toolbox.approvals.approve-once", {"request_id": "request-1"}
    ) == {"approval_token": "token-1"}
    assert application.dispatch(
        "toolbox.approvals.remember", {"request_id": "request-1"}
    ) == {"remembered": True}
    assert application.dispatch(
        "toolbox.approvals.revoke",
        {
            "plugin_id": "sample.plugin", "component_id": "sample_tool",
            "action_id": "run", "scope_type": "global", "scope_id": "default",
        },
    ) == {"revoked": True}
    assert calls == [
        ("approve_once", "request-1"),
        ("remember", "request-1"),
        ("revoke", "sample.plugin", "sample_tool", "run", "global", "default"),
    ]


def test_application_dispatches_bounded_plugin_configuration_operations():
    import pytest

    calls = []
    context = SimpleNamespace(
        get_plugin_config=lambda plugin_id: {"theme": "dark", "plugin_id": plugin_id},
        set_plugin_config=lambda plugin_id, config: (
            calls.append((plugin_id, config)) or dict(config)
        ),
    )
    application = application_module.ToolboxApplication(
        context=context, runtime_graph=SimpleNamespace()
    )

    assert application.dispatch(
        "toolbox.plugin-config.get", {"plugin_id": "sample.plugin"}
    ) == {"theme": "dark", "plugin_id": "sample.plugin"}
    config = {"timeout": 30, "bettervramd_auto_start_tools": {"tool": True}}
    assert application.dispatch(
        "toolbox.plugin-config.set",
        {"plugin_id": "sample.plugin", "config": config},
    ) == config
    assert calls == [("sample.plugin", config)]

    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.plugin-config.get",
            {"plugin_id": "sample.plugin", "extra": True},
        )
    with pytest.raises(ValueError, match="JSON object"):
        application.dispatch(
            "toolbox.plugin-config.set",
            {"plugin_id": "sample.plugin", "config": []},
        )

def test_application_dispatches_component_catalog_read():
    import pytest

    context = SimpleNamespace(component_catalog_snapshot=lambda: [
        {"plugin_id": "sample.plugin", "component_id": "sample.tool"}
    ])
    application = application_module.ToolboxApplication(
        context=context, runtime_graph=SimpleNamespace()
    )
    assert application.dispatch("toolbox.components.catalog", {}) == {
        "items": [{"plugin_id": "sample.plugin", "component_id": "sample.tool"}]
    }
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch("toolbox.components.catalog", {"plugin_id": "sample.plugin"})



def test_application_dispatches_installed_plugin_inventory_reads():
    inventory = {
        "plugins": [{
            "id": "sample.plugin",
            "version": "1.2.0",
            "installed_at": "2026-12-31T12:00:00Z",
            "status": "installed",
            "manifest": {"plugin": {"id": "sample.plugin"}},
            "error_code": None,
            "error": None,
        }],
        "orphans": [{"name": "orphan-dir", "status": "orphan"}],
    }
    context = SimpleNamespace(
        plugin_inventory_snapshot=lambda: inventory,
        get_installed_plugin=lambda plugin_id: (
            inventory["plugins"][0] if plugin_id == "sample.plugin" else None
        ),
    )
    application = application_module.ToolboxApplication(
        context=context,
        runtime_graph=object(),
    )

    assert application.dispatch("toolbox.plugins.list", {}) == inventory
    assert application.dispatch(
        "toolbox.plugins.get", {"plugin_id": "sample.plugin"}
    ) == inventory["plugins"][0]
    assert application.dispatch(
        "toolbox.plugins.get", {"plugin_id": "missing.plugin"}
    ) is None

    import pytest
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch("toolbox.plugins.list", {"unexpected": True})
    with pytest.raises(ValueError, match="missing required fields"):
        application.dispatch("toolbox.plugins.get", {})



def test_application_dispatches_tool_inventory_reads():
    inventory = [{"plugin_id": "sample.plugin", "component_id": "sample.tool"}]
    context = SimpleNamespace(
        tool_inventory_snapshot=lambda conversation_id=None: (
            inventory if conversation_id == "chat-123" else []
        )
    )
    application = application_module.ToolboxApplication(
        context=context, runtime_graph=object()
    )

    assert application.dispatch("toolbox.tools.list", {}) == {"items": []}
    assert application.dispatch(
        "toolbox.tools.list", {"conversation_id": "chat-123"}
    ) == {"items": inventory}

    import pytest
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch("toolbox.tools.list", {"unexpected": True})
    with pytest.raises(ValueError, match="conversation_id"):
        application.dispatch("toolbox.tools.list", {"conversation_id": ""})

def test_application_dispatches_model_tool_catalog_requests():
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
    context = SimpleNamespace(
        model_tool_catalog_snapshot=lambda conversation_id: (
            snapshot if conversation_id == "chat-123" else {}
        )
    )
    application = application_module.ToolboxApplication(
        context=context, runtime_graph=object()
    )

    assert application.dispatch(
        "toolbox.tools.model-catalog", {"conversation_id": "chat-123"}
    ) == snapshot

    import pytest
    with pytest.raises(ValueError, match="conversation_id"):
        application.dispatch("toolbox.tools.model-catalog", {"conversation_id": ""})
    with pytest.raises(ValueError, match="unsupported fields"):
        application.dispatch(
            "toolbox.tools.model-catalog",
            {"conversation_id": "chat-123", "extra": True},
        )


def test_application_routes_ephemeral_cli_invocation_approval_and_session_close():
    from vramd.plugins.action_authorization import ActionExecutionContext

    calls = []

    class Invocation:
        def invoke(self, plugin_id, component_id, action_id, arguments, context, **kwargs):
            calls.append(("invoke", plugin_id, component_id, action_id, arguments, context, kwargs))
            return {"ok": True, "tool_event_id": "c" * 32}

        def get_cli_tool_event(self, session_id, event_id):
            calls.append(("event", session_id, event_id))
            return {"tool_event_id": event_id, "session_id": session_id, "status": "running"}

        def resolve_cli_approval(self, session_id, request_id, event_id, decision):
            calls.append(("approval", session_id, request_id, event_id, decision))
            return {"ok": True, "tool_event_id": event_id}

        def clear_cli_scope(self, session_id):
            calls.append(("close", session_id))
            return 2

    application = application_module.ToolboxApplication(
        context=SimpleNamespace(tool_invocation_service=Invocation()),
        runtime_graph=object(),
    )
    session_id = "cli-session-123"
    invoked = application.dispatch("toolbox.cli.tool.invoke", {
        "plugin_id": "sample.plugin",
        "component_id": "tool",
        "action_id": "read",
        "arguments": {"query": "hello"},
        "session_id": session_id,
        "new_tool_event_id": "c" * 32,
    })
    assert invoked == {"ok": True, "tool_event_id": "c" * 32}
    assert isinstance(calls[0][5], ActionExecutionContext)
    assert calls[0][5].scope_type == "cli"
    assert calls[0][5].scope_id == session_id
    assert calls[0][6]["new_tool_event_id"] == "c" * 32

    event = application.dispatch("toolbox.cli.tool.event.get", {
        "session_id": session_id,
        "tool_event_id": "c" * 32,
    })
    assert event["status"] == "running"

    approval = application.dispatch("toolbox.cli.tool.approval.resolve", {
        "session_id": session_id,
        "request_id": "approval-1",
        "tool_event_id": "c" * 32,
        "decision": "allow_once",
    })
    assert approval == {"ok": True, "tool_event_id": "c" * 32}

    closed = application.dispatch("toolbox.cli.tool.session.close", {
        "session_id": session_id,
    })
    assert closed == {"closed": True, "discarded_events": 2}
    assert calls[1] == ("event", session_id, "c" * 32)
    assert calls[2] == ("approval", session_id, "approval-1", "c" * 32, "allow_once")
    assert calls[3] == ("close", session_id)
