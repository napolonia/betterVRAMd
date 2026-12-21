from __future__ import annotations

from types import SimpleNamespace

import pytest

from vramd.api.server import BetterVRAMdAPI
from vramd.db.database import ConversationDatabase
from vramd.plugins.chat_continuations import ChatContinuationStore
from vramd.worker.turn_registry import LiveWorkerTurnRegistry
from vramd.plugins.action_authorization import (
    ActionApprovalStore,
    ActionAuthorizationError,
    ActionAuthorizationService,
    ActionExecutionContext,
)


class _Availability:
    def __init__(self):
        self.available = True
        self.fail_on_call = None
        self.calls = 0

    def require_available(self, *_args):
        self.calls += 1
        if not self.available or self.calls == self.fail_on_call:
            raise ActionAuthorizationError(
                "Tool is not available.", code="tool_not_available"
            )
        return {"available": True}


class _Runtime:
    def __init__(self):
        self.calls = []

    def invoke_action(self, plugin_id, component_id, action_id, arguments, **_kwargs):
        self.calls.append((plugin_id, component_id, action_id, arguments))
        return {"ok": True, "result": {"echo": arguments}}


def _manifest():
    return {
        "plugin": {"id": "sample.plugin"},
        "components": [{
            "id": "sample.tool",
            "type": "tool",
            "actions": [
                {"id": "read", "permissions": ["filesystem.read"]},
                {"id": "write", "permissions": ["filesystem.write"]},
            ],
        }],
    }


def _api(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Approval test")
    approval_store = ActionApprovalStore(tmp_path / "approvals.sqlite3")
    manifest = _manifest()
    authorization = ActionAuthorizationService(
        approval_store=approval_store,
        manifest_resolver=lambda _plugin_id: manifest,
    )
    availability = _Availability()
    runtime = _Runtime()
    api = object.__new__(BetterVRAMdAPI)
    api._chat_continuations = ChatContinuationStore()
    api._live_worker_turns = LiveWorkerTurnRegistry()
    api._chat_continuation_bindings = {}
    import threading
    api._chat_continuation_bindings_lock = threading.RLock()
    api.manager = SimpleNamespace(conversation_database=database)
    api.plugin_tool_availability = availability
    api.plugin_action_authorization = authorization
    api.plugin_runtime_service = runtime
    # These tests exercise durable approval/event behavior with a declared
    # in-memory manifest, not the installed-plugin registry/discovery layer.
    api._resolve_installed_plugin_manifest = lambda _plugin_id: manifest
    context = ActionExecutionContext("chat", conversation["id"], True, True)
    return api, database, conversation["id"], context, availability, runtime, approval_store


def _pending(api, context, action="read", arguments=None):
    response = api.invoke_plugin_action(
        "sample.plugin",
        "sample.tool",
        action,
        arguments or {"path": "notes.txt"},
        context,
    )
    assert response["approval_request"]
    return response


def test_allow_once_executes_exact_event_once(tmp_path):
    api, database, conversation_id, context, _availability, runtime, _store = _api(tmp_path)
    pending = _pending(api, context)

    result = api.resolve_plugin_approval(
        pending["approval_request"]["request_id"],
        pending["tool_event_id"],
        "allow_once",
    )

    assert result["status"] == "completed"
    assert result["tool_event"]["status"] == "completed"
    assert result["outcome"]["result"] == {"echo": {"path": "notes.txt"}}
    assert runtime.calls == [(
        "sample.plugin", "sample.tool", "read", {"path": "notes.txt"}
    )]
    with pytest.raises(ActionAuthorizationError) as error:
        api.resolve_plugin_approval(
            pending["approval_request"]["request_id"],
            pending["tool_event_id"],
            "allow_once",
        )
    assert error.value.code == "tool_event_not_pending"
    assert len(runtime.calls) == 1
    assert len(database.list_tool_events(conversation_id)) == 1


def test_remember_is_scoped_and_executes_current_event(tmp_path):
    api, database, conversation_id, context, _availability, runtime, store = _api(tmp_path)
    pending = _pending(api, context, arguments={"path": "one.txt"})

    result = api.resolve_plugin_approval(
        pending["approval_request"]["request_id"],
        pending["tool_event_id"],
        "remember",
    )

    assert result["status"] == "completed"
    assert len(store.list_for_scope("chat", conversation_id)) == 1
    assert runtime.calls == [(
        "sample.plugin", "sample.tool", "read", {"path": "one.txt"}
    )]
    assert database.list_tool_events(conversation_id)[0]["status"] == "completed"


def test_deny_cancels_event_without_runtime_invocation(tmp_path):
    api, database, conversation_id, context, _availability, runtime, _store = _api(tmp_path)
    pending = _pending(api, context)

    result = api.resolve_plugin_approval(
        pending["approval_request"]["request_id"],
        pending["tool_event_id"],
        "deny",
    )

    assert result["status"] == "cancelled"
    assert result["tool_event"]["status"] == "cancelled"
    assert result["tool_event"]["error"]["code"] == "user_denied"
    assert runtime.calls == []
    with pytest.raises(ActionAuthorizationError):
        api.resolve_plugin_approval(
            pending["approval_request"]["request_id"],
            pending["tool_event_id"],
            "deny",
        )
    assert database.list_tool_events(conversation_id)[0]["status"] == "cancelled"


def test_approval_request_cannot_be_paired_with_another_event(tmp_path):
    api, database, conversation_id, context, _availability, runtime, _store = _api(tmp_path)
    first = _pending(api, context, arguments={"path": "first.txt"})
    second = _pending(api, context, arguments={"path": "second.txt"})

    with pytest.raises(ActionAuthorizationError) as error:
        api.resolve_plugin_approval(
            first["approval_request"]["request_id"],
            second["tool_event_id"],
            "allow_once",
        )

    assert error.value.code == "approval_request_mismatch"
    assert runtime.calls == []
    assert database.get_tool_event(first["tool_event_id"])["status"] == "awaiting_approval"
    assert database.get_tool_event(second["tool_event_id"])["status"] == "awaiting_approval"

    resolved = api.resolve_plugin_approval(
        first["approval_request"]["request_id"],
        first["tool_event_id"],
        "allow_once",
    )
    assert resolved["status"] == "completed"
    assert len(runtime.calls) == 1


def test_unavailable_tool_does_not_consume_approval_or_execute(tmp_path):
    api, database, _conversation_id, context, availability, runtime, _store = _api(tmp_path)
    pending = _pending(api, context)
    availability.available = False

    with pytest.raises(ActionAuthorizationError) as error:
        api.resolve_plugin_approval(
            pending["approval_request"]["request_id"],
            pending["tool_event_id"],
            "allow_once",
        )

    assert error.value.code == "tool_not_available"
    assert database.get_tool_event(pending["tool_event_id"])["status"] == "awaiting_approval"
    assert runtime.calls == []



def test_availability_change_at_invocation_gate_closes_event(tmp_path):
    api, database, _conversation_id, context, availability, runtime, _store = _api(tmp_path)
    pending = _pending(api, context)
    availability.fail_on_call = availability.calls + 2

    resolved = api.resolve_plugin_approval(
        pending["approval_request"]["request_id"],
        pending["tool_event_id"],
        "allow_once",
    )

    assert resolved["status"] == "failed"
    assert resolved["outcome"]["error"]["code"] == "tool_not_available"
    assert database.get_tool_event(pending["tool_event_id"])["status"] == "failed"
    assert runtime.calls == []


@pytest.mark.parametrize("decision", ["allow_once", "remember", "deny"])
def test_mismatched_event_does_not_consume_any_approval_decision(tmp_path, decision):
    api, database, _conversation_id, context, _availability, runtime, store = _api(tmp_path)
    first = _pending(api, context, arguments={"path": "first.txt"})
    second = _pending(api, context, arguments={"path": "second.txt"})

    with pytest.raises(ActionAuthorizationError) as error:
        api.resolve_plugin_approval(
            first["approval_request"]["request_id"],
            second["tool_event_id"],
            decision,
        )

    assert error.value.code == "approval_request_mismatch"
    assert database.get_tool_event(first["tool_event_id"])["status"] == "awaiting_approval"
    assert database.get_tool_event(second["tool_event_id"])["status"] == "awaiting_approval"
    assert runtime.calls == []
    assert store.list_for_scope("chat", context.scope_id) == []

    result = api.resolve_plugin_approval(
        first["approval_request"]["request_id"],
        first["tool_event_id"],
        decision,
    )
    assert result["status"] in {"completed", "cancelled"}
    assert len(runtime.calls) == (0 if decision == "deny" else 1)



def test_plugin_failure_is_returned_without_untrusted_error_text(tmp_path):
    api, database, _conversation_id, context, _availability, runtime, _store = _api(tmp_path)
    pending = _pending(api, context)
    runtime.invoke_action = lambda *_args, **_kwargs: {
        "ok": False,
        "error": {"code": "plugin_denied", "message": "secret internal detail"},
    }

    result = api.resolve_plugin_approval(
        pending["approval_request"]["request_id"],
        pending["tool_event_id"],
        "allow_once",
    )

    assert result["status"] == "failed"
    assert result["outcome"]["error"] == {
        "code": "plugin_denied",
        "message": "Tool action failed.",
    }
    assert "secret internal detail" not in str(result)
    assert database.get_tool_event(pending["tool_event_id"])["status"] == "failed"
