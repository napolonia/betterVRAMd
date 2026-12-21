from threading import RLock
from types import SimpleNamespace

from vramd.api.server import BetterVRAMdAPI
from vramd.inference.base import InferenceCancelledError, InferenceResult, InferenceToolCall
from vramd.plugins.model_tool_catalog import ModelToolBinding, ModelToolCatalog
from vramd.plugins.chat_continuations import ChatContinuationStore


class _Catalog:
    def __init__(self, name):
        self.definitions = ({"type": "function", "function": {"name": name}},)


def _api():
    api = object.__new__(BetterVRAMdAPI)
    api._queued_conversation_contexts_lock = RLock()
    api._chat_continuations = ChatContinuationStore()
    api._chat_continuation_bindings_lock = RLock()
    api._chat_continuation_bindings = {}
    api._bind_chat_continuation = BetterVRAMdAPI._bind_chat_continuation.__get__(
        api, BetterVRAMdAPI
    )
    return api


def _call(call_id="call-1", name="tool_lookup"):
    return InferenceToolCall(id=call_id, name=name, arguments={"query": "hello"})


def _run_loop(api, initial, *, dispatch, followup_results):
    active = {"request_id": 81}
    submissions = []
    catalogs = iter(_Catalog(f"tool_round_{index}") for index in range(1, 8))

    api.dispatch_model_tool_calls = dispatch
    api._build_chat_tool_catalog = lambda _conversation_id: next(catalogs)

    def run_queued_stream(**kwargs):
        submissions.append(kwargs)
        kwargs["on_request_started"](81 + len(submissions))
        return followup_results.pop(0)

    api._run_queued_stream = run_queued_stream
    result = api._run_chat_tool_loop(
        result=initial,
        messages=[{"role": "user", "content": "Please look this up."}],
        model_name="test-model",
        options={"temperature": 0.2, "tools": [{"stale": True}]},
        priority=0,
        conversation_context={"conversation_id": "chat-123"},
        on_request_started=lambda request_id: active.update(request_id=request_id),
        get_request_id=lambda: active["request_id"],
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )
    return result, submissions


def test_tool_result_is_returned_to_model_before_final_answer():
    initial = InferenceResult(
        text="",
        prompt_tokens=3,
        completion_tokens=1,
        tool_calls=(_call(),),
    )
    final = InferenceResult(text="The answer is 42.", prompt_tokens=5, completion_tokens=2)
    dispatched = []

    def dispatch(request_id, calls):
        dispatched.append((request_id, calls))
        return [{
            "tool_call_id": calls[0].id,
            "status": "completed",
            "result": {"value": 42},
        }]

    api = _api()
    result, submissions = _run_loop(api, initial, dispatch=dispatch, followup_results=[final])

    assert result[0].text == "The answer is 42."
    assert result[1][0]["tool_calls"][0]["id"] == "call-1"
    assert result[1][0]["tool_results"][0]["status"] == "completed"
    assert result[2] == "completed"
    assert result[3] == {
        "prompt_tokens": 8,
        "completion_tokens": 3,
        "reasoning_tokens": None,
    }
    assert dispatched[0][0] == 81
    assert len(submissions) == 1
    messages = submissions[0]["messages"]
    assert messages[-2]["role"] == "assistant"
    assert messages[-2]["tool_calls"][0]["id"] == "call-1"
    assert messages[-1]["role"] == "tool"
    assert messages[-1]["tool_call_id"] == "call-1"
    assert '"value":42' in messages[-1]["content"]
    assert submissions[0]["tool_catalog"].definitions[0]["function"]["name"] == "tool_round_1"
    assert "tools" not in submissions[0]["options"]


def test_approval_pauses_without_followup_inference():
    initial = InferenceResult(text="", tool_calls=(_call(),))
    api = _api()

    def dispatch(request_id, calls):
        return [{
            "tool_call_id": calls[0].id,
            "status": "awaiting_approval",
            "tool_event_id": "a" * 32,
            "approval_request": {"request_id": "approval-1"},
        }]

    result, submissions = _run_loop(
        api,
        initial,
        dispatch=dispatch,
        followup_results=[],
    )

    assert result[1][0]["tool_results"][0]["status"] == "awaiting_approval"
    assert result[2] == "awaiting_approval"
    assert submissions == []


def test_tool_round_limit_stops_after_four_dispatched_rounds():
    call_results = [
        InferenceResult(text="", tool_calls=(_call(f"call-{index}"),))
        for index in range(2, 6)
    ]
    dispatched = []
    api = _api()

    def dispatch(request_id, calls):
        dispatched.append(request_id)
        return [{
            "tool_call_id": calls[0].id,
            "status": "completed",
            "result": {"round": len(dispatched)},
        }]

    initial = InferenceResult(text="", tool_calls=(_call("call-1"),))
    result, submissions = _run_loop(
        api,
        initial,
        dispatch=dispatch,
        followup_results=call_results,
    )

    assert result[2] == "limit_reached"
    assert len(result[1]) == 4
    assert len(dispatched) == 4
    assert len(submissions) == 4



def test_multiple_rounds_use_fresh_request_ids_and_catalogs():
    initial = InferenceResult(text="", tool_calls=(_call("call-1"),))
    second = InferenceResult(text="", tool_calls=(_call("call-2", "tool_round_1"),))
    final = InferenceResult(text="Finished.", prompt_tokens=2, completion_tokens=1)
    dispatched = []
    api = _api()

    def dispatch(request_id, calls):
        dispatched.append((request_id, calls[0].id))
        return [{
            "tool_call_id": calls[0].id,
            "status": "completed",
            "result": {"value": calls[0].id},
        }]

    result, submissions = _run_loop(
        api,
        initial,
        dispatch=dispatch,
        followup_results=[second, final],
    )

    assert result[0].text == "Finished."
    assert dispatched == [(81, "call-1"), (82, "call-2")]
    assert len(submissions) == 2
    assert submissions[0]["tool_catalog"].definitions[0]["function"]["name"] == "tool_round_1"
    assert submissions[1]["tool_catalog"].definitions[0]["function"]["name"] == "tool_round_2"
    assert submissions[1]["messages"][-2]["tool_calls"][0]["id"] == "call-2"
    assert submissions[1]["messages"][-1]["tool_call_id"] == "call-2"
    assert result[2] == "completed"


def test_oversized_tool_result_stops_before_followup():
    initial = InferenceResult(text="", tool_calls=(_call(),))
    api = _api()
    result, submissions = _run_loop(
        api,
        initial,
        dispatch=lambda _request_id, calls: [{
            "tool_call_id": calls[0].id,
            "status": "completed",
            "result": {"large": "x" * (300 * 1024)},
        }],
        followup_results=[],
    )

    assert result[2] == "limit_reached"
    assert result[1][0]["tool_results"][0]["result"]["omitted"] is True
    assert submissions == []



def test_process_kill_failure_is_returned_to_model_and_followup_runs():
    initial = InferenceResult(text="", tool_calls=(_call(),))
    final = InferenceResult(text="The Tool process stopped unexpectedly. I can continue.")
    api = _api()
    followup_results = [final]
    submissions = []

    def dispatch(_request_id, calls):
        return [{
            "tool_call_id": calls[0].id,
            "status": "failed",
            "error": {
                "code": "plugin_action_failed",
                "message": "Plugin process exited during action invocation (exit code -9).",
            },
        }]

    result, submissions = _run_loop(
        api, initial, dispatch=dispatch, followup_results=followup_results
    )

    assert result[0].text == final.text
    assert result[2] == "completed"
    tool_message = submissions[0]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert '"status":"failed"' in tool_message["content"]
    assert '"plugin_action_failed"' in tool_message["content"]


def test_failed_tool_outcome_is_returned_as_a_tool_message():
    initial = InferenceResult(text="", tool_calls=(_call(),))
    final = InferenceResult(text="The lookup failed, so I cannot confirm it.")
    api = _api()

    result, submissions = _run_loop(
        api,
        initial,
        dispatch=lambda _request_id, calls: [{
            "tool_call_id": calls[0].id,
            "status": "failed",
            "error": {"code": "lookup_failed", "message": "Lookup unavailable."},
        }],
        followup_results=[final],
    )

    assert result[0].text.startswith("The lookup failed")
    tool_message = submissions[0]["messages"][-1]
    assert tool_message["role"] == "tool"
    assert '"status":"failed"' in tool_message["content"]
    assert '"code":"lookup_failed"' in tool_message["content"]


def test_disconnect_after_tool_execution_prevents_followup_submission():
    initial = InferenceResult(text="", tool_calls=(_call(),))
    api = _api()
    disconnected = {"value": False}

    def dispatch(_request_id, calls):
        disconnected["value"] = True
        return [{
            "tool_call_id": calls[0].id,
            "status": "completed",
            "result": {"value": 1},
        }]

    api.dispatch_model_tool_calls = dispatch
    api._build_chat_tool_catalog = lambda _conversation_id: _Catalog("fresh_tool")
    submissions = []

    def run_queued_stream(**kwargs):
        submissions.append(kwargs)
        return InferenceResult(text="Should not run.")

    api._run_queued_stream = run_queued_stream

    import pytest

    with pytest.raises(InferenceCancelledError):
        api._run_chat_tool_loop(
            result=initial,
            messages=[{"role": "user", "content": "Go."}],
            model_name="test-model",
            options={},
            priority=0,
            conversation_context={"conversation_id": "chat-123"},
            on_request_started=lambda _request_id: None,
            get_request_id=lambda: 81,
            on_event=lambda *_args: None,
            on_progress=lambda *_args: None,
            is_disconnected=lambda: disconnected["value"],
            write_keepalive=lambda: True,
            write_submitted=lambda _request_id: True,
        )

    assert submissions == []

def test_demo_dispatch_uses_installed_runtime_without_saved_chat_or_approval():
    api = _api()
    api._queued_tool_catalogs = {
        81: ModelToolCatalog(
            definitions=(),
            _bindings={"tool_lookup": ModelToolBinding(
                plugin_id="sample-plugin",
                component_id="sample-tool",
                action_id="lookup",
            )},
        )
    }
    api._queued_conversation_contexts = {
        81: {"functional_test_mode": True}
    }
    calls = []
    api.plugin_runtime_service = SimpleNamespace(
        invoke_action=lambda *args, **kwargs: (
            calls.append((args, kwargs)) or {"ok": True, "result": {"value": 42}}
        )
    )
    api.invoke_plugin_action = lambda *_args, **_kwargs: (_ for _ in ()).throw(
        AssertionError("Demo dispatch must not enter chat authorization or approval.")
    )

    outcomes = api.dispatch_model_tool_calls(81, (_call(),))

    assert calls == [(
        ("sample-plugin", "sample-tool", "lookup", {"query": "hello"}),
        {},
    )]
    assert outcomes == [{
        "tool_call_id": "call-1",
        "status": "completed",
        "result": {"value": 42},
        "tool_event_id": None,
    }]



def test_paused_real_model_continuation_carries_awake_lease_ownership():
    class Continuations:
        def __init__(self):
            self.snapshot = None

        def create(self, conversation_id, snapshot):
            assert conversation_id == "chat-123"
            self.snapshot = snapshot
            return "opaque-continuation-handle"

        def _clock(self):
            return 100.0

        def discard(self, _handle):
            return None

    api = _api()
    api._chat_continuations = Continuations()
    api._chat_continuation_bindings_lock = RLock()
    api._chat_continuation_bindings = {}
    api._queued_tool_catalogs = {}
    api._bind_chat_continuation = BetterVRAMdAPI._bind_chat_continuation.__get__(
        api, BetterVRAMdAPI
    )
    api.dispatch_model_tool_calls = lambda _request_id, calls: [{
        "tool_call_id": calls[0].id,
        "status": "awaiting_approval",
        "tool_event_id": "event-123",
        "approval_request": {"request_id": "approval-123"},
    }]
    api._build_chat_tool_catalog = lambda _conversation_id: _Catalog("fresh_tool")

    result = InferenceResult(text="", tool_calls=(_call(),))
    _result, _rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=result,
        messages=[{"role": "user", "content": "Use the Tool."}],
        model_name="real-model",
        options={},
        priority=0,
        conversation_context={
            "conversation_id": "chat-123",
            "base_message_count": 1,
        },
        on_request_started=lambda _request_id: None,
        get_request_id=lambda: 81,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert status == "awaiting_approval"
    assert api._chat_continuations.snapshot["model_turn_lease"] is True
    assert api._chat_continuation_bindings[("approval-123", "event-123")] == (
        "opaque-continuation-handle"
    )


def test_failed_continuation_storage_does_not_leave_model_lease_retained():
    class Continuations:
        def create(self, _conversation_id, _snapshot):
            raise RuntimeError("continuation store unavailable")

    api = _api()
    api._chat_continuations = Continuations()
    api._queued_tool_catalogs = {}
    api._build_chat_tool_catalog = lambda _conversation_id: _Catalog("fresh_tool")
    api.dispatch_model_tool_calls = lambda _request_id, calls: [{
        "tool_call_id": calls[0].id,
        "status": "awaiting_approval",
        "tool_event_id": "event-123",
        "approval_request": {"request_id": "approval-123"},
    }]

    _result, _rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=InferenceResult(text="", tool_calls=(_call(),)),
        messages=[{"role": "user", "content": "Use the Tool."}],
        model_name="real-model",
        options={},
        priority=0,
        conversation_context={"conversation_id": "chat-123", "base_message_count": 1},
        on_request_started=lambda _request_id: None,
        get_request_id=lambda: 81,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert status == "rejected"


def test_paused_demo_continuation_does_not_claim_a_model_lease():
    class Continuations:
        def __init__(self):
            self.snapshot = None

        def create(self, conversation_id, snapshot):
            self.snapshot = snapshot
            return "opaque-demo-continuation"

        def _clock(self):
            return 100.0

        def discard(self, _handle):
            return None

    api = _api()
    api._chat_continuations = Continuations()
    api._chat_continuation_bindings_lock = RLock()
    api._chat_continuation_bindings = {}
    api._bind_chat_continuation = BetterVRAMdAPI._bind_chat_continuation.__get__(
        api, BetterVRAMdAPI
    )
    api.dispatch_model_tool_calls = lambda _request_id, calls: [{
        "tool_call_id": calls[0].id,
        "status": "awaiting_approval",
        "tool_event_id": "event-demo",
        "approval_request": {"request_id": "approval-demo"},
    }]
    api._build_chat_tool_catalog = lambda _conversation_id: _Catalog("fresh_tool")

    _result, _rounds, status, _usage, _elapsed = api._run_chat_tool_loop(
        result=InferenceResult(text="", tool_calls=(_call(),)),
        messages=[{"role": "user", "content": "Use the Tool."}],
        model_name="bettervramd-demo",
        options={},
        priority=0,
        conversation_context={
            "conversation_id": "chat-123",
            "base_message_count": 1,
        },
        on_request_started=lambda _request_id: None,
        get_request_id=lambda: 81,
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
    )

    assert status == "awaiting_approval"
    assert api._chat_continuations.snapshot["model_turn_lease"] is False
