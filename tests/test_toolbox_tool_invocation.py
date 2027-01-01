from __future__ import annotations

import pytest

from vramd.db import ConversationDatabase
from vramd.plugins.action_authorization import (
    ActionApprovalStore,
    ActionAuthorizationError,
    ActionAuthorizationService,
    ActionExecutionContext,
)
from vramd.plugins.toolbox_tool_invocation import ToolboxToolInvocationService


class _Availability:
    def require_available(self, *_args):
        return None


class _Authorization:
    def invoke(self, runtime, plugin_id, component_id, action_id, arguments, context, **kwargs):
        return runtime.invoke_action(
            plugin_id, component_id, action_id, arguments, context, **kwargs
        )


def _service(tmp_path, dispatch):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Tool invocation")
    service = ToolboxToolInvocationService(
        database_provider=lambda: database,
        availability=_Availability(),
        authorization=_Authorization(),
        dispatch=dispatch,
        consume_cancel_request=lambda _event_id: False,
        consume_force_quit_request=lambda _event_id: False,
    )
    context = ActionExecutionContext("chat", conversation["id"], True, True)
    return service, database, conversation, context


def test_invocation_service_persists_running_then_completed_event(tmp_path):
    dispatch_calls = []

    def dispatch(*args, **kwargs):
        dispatch_calls.append((args, kwargs))
        return {"ok": True, "result": {"records": [1, 2]}}

    service, database, conversation, context = _service(tmp_path, dispatch)
    response = service.invoke(
        "sample.plugin", "sample-tool", "search", {"query": "hello"}, context,
        request_id="17", tool_call_id="call-17", tool_name="search",
        new_tool_event_id="c" * 32,
    )

    assert response["ok"] is True
    assert response["tool_event_id"] == "c" * 32
    event = database.get_tool_event(response["tool_event_id"])
    assert event["conversation_id"] == conversation["id"]
    assert event["status"] == "completed"
    assert event["result"] == {"records": [1, 2]}
    assert len(dispatch_calls) == 1
    assert dispatch_calls[0][1]["operation_id"] == response["tool_event_id"]


def test_invocation_service_persists_safe_failure_without_plugin_error_text(tmp_path):
    def dispatch(*_args, **_kwargs):
        error = RuntimeError("private integration detail")
        error.code = "integration_invocation_failed"
        raise error

    service, database, _conversation, context = _service(tmp_path, dispatch)
    with pytest.raises(RuntimeError, match="private integration detail") as raised:
        service.invoke(
            "sample.plugin", "sample-tool", "search", {"query": "hello"}, context
        )

    event = database.get_tool_event(raised.value.tool_event_id)
    assert event["status"] == "failed"
    assert event["error"] == {
        "code": "integration_invocation_failed",
        "message": "Tool action failed during execution.",
    }


def test_invocation_service_marks_unauthorized_event_failed_before_dispatch(tmp_path):
    dispatch_calls = []

    class Deny:
        def invoke(self, *_args, **_kwargs):
            raise ActionAuthorizationError(
                "Not authorized.", code="action_not_authorized"
            )

    service, database, _conversation, context = _service(
        tmp_path, lambda *args, **kwargs: dispatch_calls.append((args, kwargs))
    )
    service.authorization = Deny()
    with pytest.raises(ActionAuthorizationError) as raised:
        service.invoke(
            "sample.plugin", "sample-tool", "search", {"query": "hello"}, context
        )

    event = database.get_tool_event(raised.value.tool_event_id)
    assert event["status"] == "failed"
    assert event["error"]["code"] == "action_not_authorized"
    assert dispatch_calls == []


def test_cli_invocation_and_approval_continuation_use_only_session_memory(tmp_path):
    scope_id = "cli-session-ephemeral"
    manifest = {
        "plugin": {"id": "sample.plugin"},
        "components": [{
            "id": "sample-tool",
            "type": "tool",
            "actions": [{"id": "search", "permissions": ["network.read"]}],
        }],
    }
    authorization = ActionAuthorizationService(
        approval_store=ActionApprovalStore(tmp_path / "approvals.sqlite3"),
        manifest_resolver=lambda _plugin_id: manifest,
    )
    dispatch_calls = []

    def dispatch(*args, **kwargs):
        dispatch_calls.append((args, kwargs))
        return {"ok": True, "result": {"items": ["one", "two"]}}

    def no_database():
        raise AssertionError("CLI invocation must not access ConversationDatabase")

    service = ToolboxToolInvocationService(
        database_provider=no_database,
        availability=_Availability(),
        authorization=authorization,
        dispatch=dispatch,
        consume_cancel_request=lambda _event_id: False,
        consume_force_quit_request=lambda _event_id: False,
    )
    context = ActionExecutionContext("cli", scope_id, True, True)

    pending = service.invoke(
        "sample.plugin", "sample-tool", "search", {"query": "hello"}, context,
        request_id=41, tool_call_id="call-41", tool_name="tool_search",
    )
    event_id = pending["tool_event_id"]
    approval = pending["approval_request"]

    assert pending["ok"] is False
    assert approval["scope_type"] == "cli"
    assert service.get_tool_event(event_id)["status"] == "awaiting_approval"
    cli_event = service.get_cli_tool_event(scope_id, event_id)
    assert cli_event == {
        "tool_event_id": event_id,
        "session_id": scope_id,
        "status": "awaiting_approval",
        "approval_request": approval,
    }
    assert dispatch_calls == []

    completed = service.resolve_cli_approval(
        scope_id, approval["request_id"], event_id, "allow_once"
    )

    assert completed["ok"] is True
    assert completed["result"] == {"items": ["one", "two"]}
    event = service.get_tool_event(event_id)
    assert event["status"] == "completed"
    assert event["result"] == {"items": ["one", "two"]}
    assert dispatch_calls[0][1]["conversation_id"] == scope_id
    assert dispatch_calls[0][1]["operation_id"] == event_id

    assert service.clear_cli_scope(scope_id) == 1
