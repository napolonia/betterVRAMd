from threading import RLock
from types import SimpleNamespace

from vramd.api.server import BetterVRAMdAPI
from vramd.inference.base import InferenceCancelledError, InferenceResult, InferenceToolCall


class _Catalog:
    def __init__(self, name):
        self.definitions = ({"type": "function", "function": {"name": name}},)


def _api():
    api = object.__new__(BetterVRAMdAPI)
    api._queued_conversation_contexts_lock = RLock()
    return api


def _call(call_id="call-1", name="tool_lookup"):
    return InferenceToolCall(id=call_id, name=name, arguments={"query": "hello"})


def _run_loop(api, initial, *, dispatch, followup_results, conversation_context=None, on_token=None, awake_hold_id=None, awake_hold_state=None):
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
        conversation_context=conversation_context or {"conversation_id": "chat-123"},
        on_request_started=lambda request_id: active.update(request_id=request_id),
        get_request_id=lambda: active["request_id"],
        on_token=on_token or (lambda _token: None),
        on_event=lambda *_args: None,
        on_progress=lambda *_args: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
        awake_hold_id=awake_hold_id,
        awake_hold_state=awake_hold_state,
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
    assert result[3] == {"prompt_tokens": 8, "completion_tokens": 3}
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


def test_completed_tool_protocol_is_persisted_for_later_turns():
    initial = InferenceResult(text="", tool_calls=(_call(),))
    final = InferenceResult(text="The answer is 42.")
    saved = []

    class Database:
        def update_message_tool_protocol_messages(self, conversation_id, client_message_id, messages):
            saved.append((conversation_id, client_message_id, messages))

    api = _api()
    api.manager = SimpleNamespace(conversation_database=Database())
    context = {
        "conversation_id": "chat-123",
        "current_client_message_id": "client-turn-1",
        "base_message_count": 1,
    }
    result, _submissions = _run_loop(
        api,
        initial,
        dispatch=lambda _request_id, calls: [{
            "tool_call_id": calls[0].id,
            "status": "completed",
            "result": {"value": 42},
        }],
        followup_results=[final],
        conversation_context=context,
    )

    assert result[2] == "completed"
    assert len(saved) == 1
    assert saved[0][0:2] == ("chat-123", "client-turn-1")
    assert saved[0][2][0]["role"] == "assistant"
    assert saved[0][2][0]["tool_calls"][0]["id"] == "call-1"
    assert saved[0][2][1]["role"] == "tool"
    assert saved[0][2][1]["tool_call_id"] == "call-1"


def test_approval_pauses_without_followup_inference():
    initial = InferenceResult(text="", tool_calls=(_call(),))
    api = _api()

    def dispatch(request_id, calls):
        return [{
            "tool_call_id": calls[0].id,
            "status": "awaiting_approval",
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
            on_token=lambda _token: None,
            on_event=lambda *_args: None,
            on_progress=lambda *_args: None,
            is_disconnected=lambda: disconnected["value"],
            write_keepalive=lambda: True,
            write_submitted=lambda _request_id: True,
        )

    assert submissions == []


def test_followup_inference_tokens_are_forwarded_to_original_chat_stream():
    initial = InferenceResult(text="", tool_calls=(_call(),))
    final = InferenceResult(text="The tool returned a random message.")
    streamed = []
    api = _api()

    result, submissions = _run_loop(
        api,
        initial,
        dispatch=lambda _request_id, calls: [{
            "tool_call_id": calls[0].id,
            "status": "completed",
            "result": {"message": "random"},
        }],
        followup_results=[final],
        on_token=streamed.append,
    )

    assert result[0] is final
    assert len(submissions) == 1
    submissions[0]["on_token"]("The tool returned a random message.")
    assert streamed == ["The tool returned a random message."]



def test_approval_pause_transfers_model_awake_hold_into_continuation():
    from threading import RLock
    from types import SimpleNamespace

    from vramd.plugins.chat_continuations import ChatContinuationStore

    api = _api()
    api._chat_continuations = ChatContinuationStore()
    api._chat_continuation_bindings = {}
    api._chat_continuation_bindings_lock = RLock()
    api.manager = SimpleNamespace(release_model_awake_hold=lambda _hold_id: None)
    awake_state = {"transferred": False}
    initial = InferenceResult(text="", tool_calls=(_call(),))

    result, submissions = _run_loop(
        api,
        initial,
        dispatch=lambda _request_id, calls: [{
            "tool_call_id": calls[0].id,
            "status": "awaiting_approval",
            "approval_request": {"id": "approval-1"},
            "tool_event_id": "event-1",
        }],
        followup_results=[],
        conversation_context={
            "conversation_id": "chat-123",
            "current_client_message_id": "turn-1",
            "base_message_count": 1,
        },
        awake_hold_id="tool-turn-hold",
        awake_hold_state=awake_state,
    )

    assert result[2] == "awaiting_approval"
    assert submissions == []
    assert awake_state["transferred"] is True
    assert len(api._chat_continuation_bindings) == 1
    (_approval_id, _event_id), (_expires_at, handle, hold_id) = next(
        iter(api._chat_continuation_bindings.items())
    )
    assert hold_id == "tool-turn-hold"
    snapshot = api._chat_continuations.claim(handle, "chat-123")
    assert snapshot["awake_hold_id"] == "tool-turn-hold"
