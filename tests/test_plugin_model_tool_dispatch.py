from threading import RLock
from types import SimpleNamespace

import pytest

from vramd.api.server import BetterVRAMdAPI
from vramd.inference.base import InferenceToolCall
from vramd.plugins.action_authorization import ActionExecutionContext
from vramd.plugins.action_authorization import ActionAuthorizationError
from vramd.plugins.model_tool_catalog import ModelToolBinding, ModelToolCatalog


class _Database:
    def get_conversation(self, conversation_id):
        assert conversation_id == "chat-123"
        return {"id": conversation_id}


def _api():
    api = object.__new__(BetterVRAMdAPI)
    api.manager = SimpleNamespace(conversation_database=_Database())
    api._queued_conversation_contexts_lock = RLock()
    api._queued_conversation_contexts = {
        81: {"conversation_id": "chat-123"}
    }
    api._queued_tool_catalogs = {
        81: ModelToolCatalog(
            definitions=(),
            _bindings={
                "tool_first": ModelToolBinding("sample.plugin", "lookup", "read"),
                "tool_second": ModelToolBinding("sample.plugin", "lookup", "write"),
            },
        )
    }
    return api


def _call(call_id, name, arguments=None):
    return InferenceToolCall(
        id=call_id,
        name=name,
        arguments=arguments or {},
    )


def test_dispatch_resolves_request_owned_names_and_preserves_order():
    api = _api()
    invocations = []

    def invoke(plugin_id, component_id, action_id, arguments, context, **kwargs):
        invocations.append((plugin_id, component_id, action_id, arguments, context, kwargs))
        return {"ok": True, "result": {"action": action_id}, "tool_event_id": action_id * 32}

    api.invoke_plugin_action = invoke

    results = api.dispatch_model_tool_calls(
        81,
        (_call("call-1", "tool_first", {"x": 1}), _call("call-2", "tool_second")),
    )

    assert [item[2] for item in invocations] == ["read", "write"]
    assert all(item[0] == "sample.plugin" and item[1] == "lookup" for item in invocations)
    assert all(item[4] == ActionExecutionContext("chat", "chat-123", True, True) for item in invocations)
    assert [item[5] for item in invocations] == [
        {"request_id": 81, "tool_call_id": "call-1", "tool_name": "tool_first"},
        {"request_id": 81, "tool_call_id": "call-2", "tool_name": "tool_second"},
    ]
    assert [item["status"] for item in results] == ["completed", "completed"]
    assert [item["tool_call_id"] for item in results] == ["call-1", "call-2"]


def test_unknown_name_rejects_entire_batch_before_any_invocation():
    api = _api()
    invocations = []
    api.invoke_plugin_action = lambda *args, **kwargs: invocations.append(args)

    with pytest.raises(ActionAuthorizationError) as error:
        api.dispatch_model_tool_calls(
            81,
            (_call("call-1", "tool_first"), _call("call-2", "tool_forged")),
        )

    assert error.value.code == "tool_name_unrecognized"
    assert invocations == []


def test_approval_required_stops_remaining_calls():
    api = _api()
    invocations = []

    def invoke(plugin_id, component_id, action_id, arguments, context, **kwargs):
        invocations.append(action_id)
        if action_id == "read":
            return {
                "ok": False,
                "approval_request": {"request_id": "approval-1"},
                "tool_event_id": "a" * 32,
            }
        return {"ok": True, "result": {}}

    api.invoke_plugin_action = invoke
    results = api.dispatch_model_tool_calls(
        81,
        (_call("call-1", "tool_first"), _call("call-2", "tool_second")),
    )

    assert invocations == ["read"]
    assert len(results) == 1
    assert results[0]["status"] == "awaiting_approval"
    assert results[0]["approval_request"]["request_id"] == "approval-1"


def test_duplicate_call_ids_reject_batch_before_any_invocation():
    api = _api()
    invocations = []
    api.invoke_plugin_action = lambda *args, **kwargs: invocations.append(args)

    with pytest.raises(ActionAuthorizationError) as error:
        api.dispatch_model_tool_calls(
            81,
            (_call("duplicate", "tool_first"), _call("duplicate", "tool_second")),
        )

    assert error.value.code == "tool_call_invalid"
    assert invocations == []


def test_missing_request_snapshot_fails_closed():
    api = _api()
    api._queued_tool_catalogs.clear()

    with pytest.raises(ActionAuthorizationError) as error:
        api.dispatch_model_tool_calls(81, (_call("call-1", "tool_first"),))

    assert error.value.code == "tool_request_context_unavailable"
