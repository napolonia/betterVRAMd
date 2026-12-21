from __future__ import annotations

from types import SimpleNamespace

import pytest

from vramd.api.server import BetterVRAMdAPI
from vramd.db.database import ConversationDatabase
from vramd.plugins.action_authorization import (
    ActionApprovalRequest,
    ActionAuthorizationError,
    ActionExecutionContext,
)


class _Availability:
    def require_available(self, *_args):
        return {"available": True}


class _Runtime:
    def __init__(self, response=None, error=None):
        self.response = response or {"ok": True, "result": {"value": "done"}}
        self.error = error
        self.calls = 0

    def invoke_action(self, *_args, **_kwargs):
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.response


class _Authorization:
    def invoke(
        self, runtime, plugin_id, component_id, action_id, arguments, context,
        *, approval_token=None, timeout=30.0,
    ):
        if approval_token != "approved-once":
            raise ActionAuthorizationError(
                "Action requires approval.",
                code="action_approval_required",
                approval_request=ActionApprovalRequest(
                    request_id="approval-request",
                    plugin_id=plugin_id,
                    component_id=component_id,
                    action_id=action_id,
                    scope_type="chat",
                    scope_id=context.scope_id,
                    permissions=("filesystem.read",),
                    expires_in_seconds=60,
                ),
            )
        return runtime.invoke_action(
            plugin_id, component_id, action_id, arguments, timeout=timeout
        )


def _api(tmp_path, *, runtime=None, authorization=None):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Tool invocation")
    api = object.__new__(BetterVRAMdAPI)
    api.manager = SimpleNamespace(conversation_database=database)
    api.plugin_tool_availability = _Availability()
    api.plugin_action_authorization = authorization or _Authorization()
    api.plugin_runtime_service = runtime or _Runtime()
    manifest = {
        "components": [{
            "id": "sample_tool",
            "type": "tool",
            "actions": [{"id": "read", "permissions": ["filesystem.read"]}],
        }],
    }
    # Keep these tests focused on invocation-event persistence and use an
    # explicit manifest fixture instead of constructing installed registry state.
    api._resolve_installed_plugin_manifest = lambda _plugin_id: manifest
    return api, database, conversation["id"], ActionExecutionContext(
        "chat", conversation["id"], True, True
    )


def test_tool_invocation_persists_approval_then_continues_same_event(tmp_path):
    api, database, conversation_id, context = _api(tmp_path)

    pending = api.invoke_plugin_action(
        "sample.plugin", "sample_tool", "read", {"path": "README.md"}, context
    )
    assert pending["approval_request"]["request_id"] == "approval-request"
    event_id = pending["tool_event_id"]

    events = database.list_tool_events(conversation_id)
    assert len(events) == 1
    assert events[0]["id"] == event_id
    assert events[0]["status"] == "awaiting_approval"

    completed = api.invoke_plugin_action(
        "sample.plugin",
        "sample_tool",
        "read",
        {"path": "README.md"},
        context,
        approval_token="approved-once",
        tool_event_id=event_id,
    )
    assert completed == {
        "ok": True,
        "result": {"value": "done"},
        "tool_event_id": event_id,
    }

    events = database.list_tool_events(conversation_id)
    assert len(events) == 1
    assert events[0]["status"] == "completed"
    assert events[0]["result"] == {"value": "done"}
    assert events[0]["error"] is None
    assert api.plugin_runtime_service.calls == 1


def test_tool_invocation_records_plugin_declared_failure_safely(tmp_path):
    runtime = _Runtime(response={
        "ok": False,
        "error": {"code": "file_not_found", "message": "Untrusted plugin text"},
    })
    api, database, conversation_id, context = _api(tmp_path, runtime=runtime)

    pending = api.invoke_plugin_action(
        "sample.plugin", "sample_tool", "read", {"path": "missing.txt"}, context
    )
    event_id = pending["tool_event_id"]
    result = api.invoke_plugin_action(
        "sample.plugin",
        "sample_tool",
        "read",
        {"path": "missing.txt"},
        context,
        approval_token="approved-once",
        tool_event_id=event_id,
    )

    assert result["ok"] is False
    event = database.list_tool_events(conversation_id)[0]
    assert event["status"] == "failed"
    assert event["error"] == {
        "code": "file_not_found",
        "message": "Tool action reported failure.",
    }


def test_tool_invocation_rejects_event_identity_or_argument_substitution(tmp_path):
    api, database, conversation_id, context = _api(tmp_path)
    pending = api.invoke_plugin_action(
        "sample.plugin", "sample_tool", "read", {"path": "README.md"}, context
    )
    event_id = pending["tool_event_id"]

    with pytest.raises(ActionAuthorizationError) as error:
        api.invoke_plugin_action(
            "sample.plugin",
            "sample_tool",
            "read",
            {"path": "different.txt"},
            context,
            approval_token="approved-once",
            tool_event_id=event_id,
        )

    assert error.value.code == "tool_event_continuation_invalid"
    assert database.list_tool_events(conversation_id)[0]["status"] == "awaiting_approval"
    assert api.plugin_runtime_service.calls == 0


def test_tool_invocation_fails_event_when_runtime_raises(tmp_path):
    runtime_error = RuntimeError("private runtime detail")
    runtime_error.code = "plugin_transport_failed"
    runtime = _Runtime(error=runtime_error)
    api, database, conversation_id, context = _api(tmp_path, runtime=runtime)

    pending = api.invoke_plugin_action(
        "sample.plugin", "sample_tool", "read", {"path": "README.md"}, context
    )
    with pytest.raises(RuntimeError, match="private runtime detail"):
        api.invoke_plugin_action(
            "sample.plugin",
            "sample_tool",
            "read",
            {"path": "README.md"},
            context,
            approval_token="approved-once",
            tool_event_id=pending["tool_event_id"],
        )

    event = database.list_tool_events(conversation_id)[0]
    assert event["status"] == "failed"
    assert event["error"] == {
        "code": "plugin_transport_failed",
        "message": "Tool action failed during execution.",
    }


def test_tool_invocation_does_not_dispatch_if_event_creation_fails(tmp_path):
    api, database, conversation_id, context = _api(tmp_path)

    def fail_create(*_args, **_kwargs):
        raise OSError("database unavailable")

    database.create_tool_event = fail_create
    with pytest.raises(OSError, match="database unavailable"):
        api.invoke_plugin_action(
            "sample.plugin", "sample_tool", "read", {"path": "README.md"}, context
        )

    assert api.plugin_runtime_service.calls == 0
