from __future__ import annotations

from pathlib import Path
import threading
from types import SimpleNamespace

from vramd.plugins import toolbox_runtime_owner as owner_module


def test_toolbox_runtime_owner_constructs_canonical_application_after_lock_and_shuts_it_down(
    monkeypatch, tmp_path
):
    state_path = tmp_path / "installation_manager.json"
    config = SimpleNamespace(
        conversation_database_file=tmp_path / "conversations.sqlite3"
    )
    calls = []
    application = SimpleNamespace(shutdown=lambda: calls.append("shutdown"))

    def create_application(received_config, **kwargs):
        calls.append(("create", received_config, kwargs))
        return application

    monkeypatch.setattr(owner_module, "create_toolbox_application", create_application)
    owner = owner_module.create_toolbox_runtime_owner(config, state_path=state_path)

    assert owner.application is None
    owner.start()
    try:
        assert owner.application is application
        assert calls[0][0] == "create"
        assert calls[0][1] is config
        assert calls[0][2]["conversation_database_provider"] is not None
        assert owner.paths.identity_file.exists()
    finally:
        owner.close()

    assert calls[-1] == "shutdown"


def test_toolbox_runtime_owner_uses_installation_manager_default_state_path(monkeypatch, tmp_path):
    expected = tmp_path / "canonical" / "installation_manager.json"
    monkeypatch.setattr(
        owner_module,
        "default_installation_manager_state_path",
        lambda: expected,
    )
    config = SimpleNamespace(conversation_database_file=tmp_path / "conversations.sqlite3")
    monkeypatch.setattr(
        owner_module,
        "create_toolbox_application",
        lambda *_args, **_kwargs: SimpleNamespace(shutdown=lambda: None),
    )

    owner = owner_module.create_toolbox_runtime_owner(config)
    assert owner.paths.directory == expected.parent / ".runtime-owner"


def test_conversation_database_provider_opens_one_shared_database(monkeypatch, tmp_path):
    created = []

    class Database:
        def __init__(self, path):
            self.path = Path(path)
            created.append(self)

    monkeypatch.setattr(owner_module, "ConversationDatabase", Database)
    provider = owner_module._ConversationDatabaseProvider(tmp_path / "conversations.sqlite3")

    first = provider()
    second = provider()

    assert first is second
    assert created == [first]
    assert first.path == tmp_path / "conversations.sqlite3"


def test_toolbox_runtime_owner_uses_application_dispatcher_for_authenticated_requests(
    monkeypatch, tmp_path
):
    import threading

    from vramd.plugins.runtime_owner import RuntimeOwnerClient

    class Application:
        def dispatch(self, operation, payload):
            return {"operation": operation, "payload": payload}

        def shutdown(self):
            return None

    application = Application()
    monkeypatch.setattr(
        owner_module,
        "create_toolbox_application",
        lambda *_args, **_kwargs: application,
    )
    config = SimpleNamespace(
        conversation_database_file=tmp_path / "conversations.sqlite3"
    )
    state_path = tmp_path / "installation_manager.json"
    owner = owner_module.create_toolbox_runtime_owner(config, state_path=state_path)
    owner.start()
    server = threading.Thread(target=owner.serve_forever, daemon=True)
    server.start()
    try:
        result = RuntimeOwnerClient(state_path).call(
            "toolbox.runtime.snapshot", {"scope": "all"}
        )
        assert result == {
            "operation": "toolbox.runtime.snapshot",
            "payload": {"scope": "all"},
        }
    finally:
        try:
            RuntimeOwnerClient(state_path).call("owner.shutdown")
        except Exception:
            owner.close()
        server.join(timeout=2)
    assert not server.is_alive()


def test_toolbox_runtime_owner_transfers_tool_invocation_over_authenticated_ipc(
    tmp_path,
):
    from types import SimpleNamespace
    import threading

    from vramd.plugins.action_authorization import ActionExecutionContext
    from vramd.plugins.runtime_owner import RuntimeOwner
    from vramd.plugins.toolbox_application import ToolboxApplication
    from vramd.plugins.toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient

    calls = []

    class Invocation:
        def invoke(self, *args, **kwargs):
            calls.append((args, kwargs))
            assert isinstance(args[4], ActionExecutionContext)
            return {
                "ok": False,
                "approval_request": {
                    "request_id": "approval-1",
                    "permissions": ["network"],
                },
                "tool_event_id": "c" * 32,
            }

    application = ToolboxApplication(
        context=SimpleNamespace(tool_invocation_service=Invocation()),
        runtime_graph=object(),
    )
    state_path = tmp_path / "installation_manager.json"
    owner = RuntimeOwner(
        state_path,
        application_factory=lambda: application,
        dispatcher=lambda app, operation, payload: app.dispatch(operation, payload),
        shutdown_callback=lambda app: None,
    ).start()
    server = threading.Thread(target=owner.serve_forever, daemon=True)
    server.start()
    try:
        result = ToolboxRuntimeOwnerClient(state_path).invoke_tool_action(
            "sample.plugin",
            "web-search",
            "search",
            {"query": "hello"},
            "chat-1",
            request_id=41,
            tool_call_id="call-1",
            tool_name="web_search",
        )
        assert result == {
            "ok": False,
            "approval_request": {
                "request_id": "approval-1",
                "permissions": ["network"],
            },
            "tool_event_id": "c" * 32,
        }
        assert calls[0][0][4].tools_enabled is True
        assert calls[0][0][4].tool_active is True
    finally:
        ToolboxRuntimeOwnerClient(state_path)._client.call("owner.shutdown")
        server.join(timeout=3)
    assert not server.is_alive()


def test_authenticated_owner_ipc_resolves_tool_approval_inside_owner(tmp_path):
    import threading

    from vramd.plugins.action_authorization import ActionExecutionContext
    from vramd.plugins.runtime_owner import RuntimeOwner
    from vramd.plugins.toolbox_application import ToolboxApplication
    from vramd.plugins.toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient

    event = {
        "id": "d" * 32,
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
            assert (conversation_id, event_id) == ("chat-1", event["id"])
            event["status"] = status
            if error is not None:
                event["error"] = error
            return dict(event)
    class Authorization:
        def approve_once_for_context(self, request_id, *args):
            assert request_id == "approval-1"
            return "owner-secret"
    class Availability:
        def require_available(self, *args):
            assert args == ("sample.plugin", "tool", "chat-1")
    class Invocation:
        def invoke(self, *args, **kwargs):
            assert isinstance(args[4], ActionExecutionContext)
            assert kwargs["approval_token"] == "owner-secret"
            assert kwargs["tool_event_id"] == "d" * 32
            event["status"] = "completed"
            return {"ok": True, "result": {"text": "finished"}}

    context = SimpleNamespace(
        conversation_database_provider=lambda: Database(),
        action_authorization=Authorization(),
        tool_availability=Availability(),
        tool_invocation_service=Invocation(),
    )
    application = ToolboxApplication(context=context, runtime_graph=object())
    state_path = tmp_path / "installation_manager.json"
    owner = RuntimeOwner(
        state_path,
        application_factory=lambda: application,
        dispatcher=lambda app, operation, payload: app.dispatch(operation, payload),
        shutdown_callback=lambda _app: None,
    ).start()
    server = threading.Thread(target=owner.serve_forever, daemon=True)
    server.start()
    try:
        result = ToolboxRuntimeOwnerClient(state_path).resolve_tool_approval(
            "approval-1", "d" * 32, "allow_once"
        )
        assert result["status"] == "completed"
        assert result["outcome"]["result"] == {"text": "finished"}
        assert event["status"] == "completed"
    finally:
        ToolboxRuntimeOwnerClient(state_path)._client.call("owner.shutdown")
        server.join(timeout=3)
    assert not server.is_alive()


def test_authenticated_owner_ipc_controls_exact_running_tool_operations(tmp_path):
    from types import SimpleNamespace

    from vramd.plugins.runtime_owner import RuntimeOwner
    from vramd.plugins.toolbox_application import ToolboxApplication
    from vramd.plugins.toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient
    from vramd.plugins.toolbox_tool_operation_control import ToolboxToolOperationControl
    from vramd.plugins.toolbox_tool_operation_state import ToolboxToolOperationState

    cancel_id = "e" * 32
    force_id = "f" * 32
    events = {
        cancel_id: {
            "conversation_id": "chat-1", "status": "running",
            "plugin_id": "sample.plugin", "component_id": "tool",
            "action_id": "read", "request_id": None, "tool_call_id": None,
        },
        force_id: {
            "conversation_id": "chat-1", "status": "running",
            "plugin_id": "sample.plugin", "component_id": "tool",
            "action_id": "read", "request_id": None, "tool_call_id": None,
        },
    }

    class Database:
        def get_tool_event(self, event_id):
            return dict(events[event_id])

    state = ToolboxToolOperationState()
    calls = []
    state.active_operations[cancel_id] = {
        **events[cancel_id], "cancel": lambda: calls.append(("cancel", cancel_id)),
    }
    state.active_operations[force_id] = {
        **events[force_id], "force_quit": lambda: calls.append(("force-quit", force_id)),
    }
    control = ToolboxToolOperationControl(database=Database(), state=state)
    application = ToolboxApplication(
        context=SimpleNamespace(tool_operation_control=control),
        runtime_graph=object(),
    )
    state_path = tmp_path / "installation_manager.json"
    owner = RuntimeOwner(
        state_path,
        application_factory=lambda: application,
        dispatcher=lambda app, operation, payload: app.dispatch(operation, payload),
        shutdown_callback=lambda _app: None,
    ).start()
    server = threading.Thread(target=owner.serve_forever, daemon=True)
    server.start()
    try:
        client = ToolboxRuntimeOwnerClient(state_path)
        assert client.cancel_tool_action("chat-1", cancel_id) == {
            "tool_event_id": cancel_id,
            "conversation_id": "chat-1",
            "cancel_requested": True,
        }
        assert client.force_quit_tool_action("chat-1", force_id) == {
            "tool_event_id": force_id,
            "conversation_id": "chat-1",
            "force_quit": True,
        }
        assert calls == [
            ("cancel", cancel_id),
            ("force-quit", force_id),
        ]
        assert cancel_id in state.cancel_requested
        assert force_id in state.force_quit_requested
    finally:
        ToolboxRuntimeOwnerClient(state_path)._client.call("owner.shutdown")
        server.join(timeout=3)
    assert not server.is_alive()


def test_authenticated_owner_ipc_reads_bounded_durable_tool_event(tmp_path):
    import threading
    from types import SimpleNamespace

    from vramd.plugins.runtime_owner import RuntimeOwner
    from vramd.plugins.toolbox_application import ToolboxApplication
    from vramd.plugins.toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient

    event_id = "9" * 32
    event = {
        "id": event_id,
        "conversation_id": "chat-1",
        "plugin_id": "sample.plugin",
        "component_id": "tool",
        "action_id": "read",
        "request_id": 41,
        "tool_call_id": "call-1",
        "tool_name": "read",
        "status": "running",
        "arguments": {"secret": "not-exposed"},
        "result": {"large": "not-exposed"},
        "error": None,
        "created_at": 1.0,
        "updated_at": 2.0,
    }

    class Database:
        def get_tool_event(self, requested_id):
            assert requested_id == event_id
            return dict(event)

    application = ToolboxApplication(
        context=SimpleNamespace(
            conversation_database_provider=lambda: Database()
        ),
        runtime_graph=object(),
    )
    state_path = tmp_path / "installation_manager.json"
    owner = RuntimeOwner(
        state_path,
        application_factory=lambda: application,
        dispatcher=lambda app, operation, payload: app.dispatch(operation, payload),
        shutdown_callback=lambda _app: None,
    ).start()
    server = threading.Thread(target=owner.serve_forever, daemon=True)
    server.start()
    try:
        snapshot = ToolboxRuntimeOwnerClient(state_path).get_tool_event(event_id)
        assert snapshot == {
            key: event[key]
            for key in (
                "id", "conversation_id", "plugin_id", "component_id",
                "action_id", "request_id", "tool_call_id", "tool_name",
                "status", "error", "created_at", "updated_at",
            )
        }
        assert "arguments" not in snapshot
        assert "result" not in snapshot
    finally:
        ToolboxRuntimeOwnerClient(state_path)._client.call("owner.shutdown")
        server.join(timeout=3)
    assert not server.is_alive()


def test_authenticated_owner_ipc_runs_package_update_under_owner_guards(monkeypatch, tmp_path):
    from contextlib import contextmanager
    import threading

    from vramd.plugins import toolbox_application as application_module
    from vramd.plugins.runtime_owner import RuntimeOwner
    from vramd.plugins.toolbox_application import ToolboxApplication
    from vramd.plugins.toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient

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
            calls.append(("service", kwargs["registry"], kwargs["plugin_root"]))

        def update_package(self, plugin_id, package_path, **kwargs):
            calls.append(("update", plugin_id, package_path, kwargs["active_references"]))
            return SimpleNamespace(
                plugin_id=plugin_id,
                plugin_version="2.0.0",
                installed_at="2026-12-31T00:00:00Z",
            )

    monkeypatch.setattr(application_module, "PackageManagementService", PackageService)
    monkeypatch.setattr(application_module, "PythonArtifactCache", lambda: None)
    application = ToolboxApplication(
        context=SimpleNamespace(
            registry="registry", plugin_root=Path("/plugins"),
            installation_state_store=object(), plugin_config_store="config",
        ),
        runtime_graph=SimpleNamespace(
            plugin_runtime_service=PluginRuntime(),
            integration_process_runtime=IntegrationRuntime(),
            managed_component_runtime=SimpleNamespace(service_runtime=ServiceRuntime()),
        ),
    )
    state_path = tmp_path / "installation_manager.json"
    owner = RuntimeOwner(
        state_path,
        application_factory=lambda: application,
        dispatcher=lambda app, operation, payload: app.dispatch(operation, payload),
        shutdown_callback=lambda _app: None,
    ).start()
    server = threading.Thread(target=owner.serve_forever, daemon=True)
    server.start()
    try:
        result = ToolboxRuntimeOwnerClient(state_path).update_package(
            "sample.plugin", "/tmp/package.bvrplugin"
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
            "service", "update", "integration-end", "plugin-exit",
        ]
        assert calls[0] == ("plugin-enter", "sample.plugin", True)
        assert calls[4] == (
            "update", "sample.plugin", "/tmp/package.bvrplugin",
            [{"provider_installation_id": "service-1"}],
        )
    finally:
        ToolboxRuntimeOwnerClient(state_path)._client.call("owner.shutdown")
        server.join(timeout=3)
    assert not server.is_alive()


def test_authenticated_owner_ipc_runs_package_uninstall_under_owner_guards(monkeypatch, tmp_path):
    from contextlib import contextmanager
    from vramd.plugins import toolbox_application as application_module
    from vramd.plugins.runtime_owner import RuntimeOwner
    from vramd.plugins.toolbox_application import ToolboxApplication
    from vramd.plugins.toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient

    calls = []

    class PluginRuntime:
        @contextmanager
        def mutation_guard(self, plugin_id):
            calls.append(("plugin-enter", plugin_id))
            try:
                yield
            finally:
                calls.append(("plugin-exit", plugin_id))

    class IntegrationRuntime:
        def begin_package_mutation(self, plugin_id):
            calls.append(("integration-begin", plugin_id))

        def end_package_mutation(self, plugin_id):
            calls.append(("integration-end", plugin_id))

    class ManagedComponentRuntime:
        service_runtime = None

        def stop_service_dependencies(self, plugin_id, component_id):
            calls.append(("release-service", plugin_id, component_id))

    class PackageService:
        def __init__(self, **kwargs):
            calls.append(("service", kwargs["registry"], kwargs["plugin_root"]))

        def uninstall_package(self, plugin_id, **kwargs):
            calls.append(("uninstall", plugin_id, kwargs["data_policy"]))
            return {
                "result": SimpleNamespace(
                    plugin_id=plugin_id, status="removed", cleanup_path=None,
                    data_policy=kwargs["data_policy"],
                    configuration_cleanup="retained", credentials_cleanup="retained",
                ),
                "cleanup_pending": False,
                "service_cleanup_failed": False,
                "operation_id": "operation-ipc",
            }

    monkeypatch.setattr(application_module, "PackageManagementService", PackageService)
    monkeypatch.setattr(application_module, "PythonArtifactCache", lambda: None)
    application = ToolboxApplication(
        context=SimpleNamespace(
            registry="registry", plugin_root=Path("/plugins"),
            installation_state_store=object(), plugin_config_store="config",
            credential_store_state=SimpleNamespace(value=None),
        ),
        runtime_graph=SimpleNamespace(
            plugin_runtime_service=PluginRuntime(),
            integration_process_runtime=IntegrationRuntime(),
            managed_component_runtime=ManagedComponentRuntime(),
        ),
    )
    state_path = tmp_path / "installation_manager.json"
    owner = RuntimeOwner(
        state_path,
        application_factory=lambda: application,
        dispatcher=lambda app, operation, payload: app.dispatch(operation, payload),
        shutdown_callback=lambda _app: None,
    ).start()
    server = threading.Thread(target=owner.serve_forever, daemon=True)
    server.start()
    try:
        result = ToolboxRuntimeOwnerClient(state_path).uninstall_package(
            "sample.plugin", data_policy="retain"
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
            "operation_id": "operation-ipc",
        }
        assert [item[0] for item in calls] == [
            "plugin-enter", "integration-begin", "service",
            "uninstall", "integration-end", "plugin-exit",
        ]
    finally:
        ToolboxRuntimeOwnerClient(state_path)._client.call("owner.shutdown")
        server.join(timeout=3)
    assert not server.is_alive()


def test_authenticated_owner_ipc_streams_package_install_progress_concurrently(
    tmp_path, monkeypatch
):
    from vramd.plugins import toolbox_application as application_module
    from vramd.plugins.runtime_owner import RuntimeOwner
    from vramd.plugins.toolbox_application import ToolboxApplication
    from vramd.plugins.toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient

    entered = threading.Event()
    release = threading.Event()

    class PackageService:
        def __init__(self, **_kwargs):
            pass

        def install_package(self, package_path, *, progress_callback):
            assert package_path == "/tmp/upload.bvrplugin"
            progress_callback("Inspecting package")
            entered.set()
            assert release.wait(3)
            progress_callback("Committing installation")
            return {
                "id": "sample.plugin",
                "version": "1.0.0",
                "installed_at": "2026-12-31T00:00:00Z",
                "status": "installed",
            }

    monkeypatch.setattr(application_module, "PackageManagementService", PackageService)
    application = ToolboxApplication(
        context=SimpleNamespace(
            registry=object(),
            plugin_root=tmp_path / "plugins",
            installation_state_store=SimpleNamespace(
                path=tmp_path / "installation_manager.json"
            ),
            plugin_config_store=object(),
        ),
        runtime_graph=object(),
    )
    state_path = tmp_path / "installation_manager.json"
    owner = RuntimeOwner(
        state_path,
        application_factory=lambda: application,
        dispatcher=lambda app, operation, payload: app.dispatch(operation, payload),
        shutdown_callback=lambda _app: None,
    ).start()
    server = threading.Thread(target=owner.serve_forever, daemon=True)
    server.start()
    client = ToolboxRuntimeOwnerClient(state_path)
    operation_id = "c" * 32
    outcome = {}

    def install():
        try:
            outcome["result"] = client.install_package(
                "/tmp/upload.bvrplugin", operation_id
            )
        except Exception as exc:
            outcome["error"] = exc

    install_thread = threading.Thread(target=install, daemon=True)
    install_thread.start()
    try:
        assert entered.wait(3)
        first = client.get_package_install_progress(operation_id)
        assert first["started"] is True
        assert first["finished"] is False
        assert first["events"] == [
            {"sequence": 1, "message": "Inspecting package"}
        ]
        release.set()
        install_thread.join(timeout=3)
        assert not install_thread.is_alive()
        assert "error" not in outcome
        assert outcome["result"]["id"] == "sample.plugin"
        final = client.get_package_install_progress(
            operation_id, after_sequence=1
        )
        assert final["finished"] is True
        assert final["events"] == [
            {"sequence": 2, "message": "Committing installation"}
        ]
        assert client.close_package_install_progress(operation_id) == {
            "closed": True
        }
    finally:
        release.set()
        install_thread.join(timeout=3)
        client._client.call("owner.shutdown")
        server.join(timeout=3)
    assert not server.is_alive()
