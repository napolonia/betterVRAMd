from __future__ import annotations

from pathlib import Path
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
