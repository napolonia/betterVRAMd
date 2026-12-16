from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from vramd.plugins.chat_continuations import (
    ChatContinuationError,
    ChatContinuationStore,
)


def test_create_claim_is_single_use_and_returns_isolated_snapshot():
    store = ChatContinuationStore()
    snapshot = {"messages": [{"role": "user", "content": "hello"}], "rounds": 2}

    handle = store.create("conversation-a", snapshot)
    snapshot["messages"][0]["content"] = "mutated by caller"

    claimed = store.claim(handle, "conversation-a")
    assert claimed == {
        "messages": [{"role": "user", "content": "hello"}],
        "rounds": 2,
    }
    with pytest.raises(ChatContinuationError):
        store.claim(handle, "conversation-a")
    assert len(store) == 0


def test_wrong_conversation_scope_does_not_consume_valid_handle():
    store = ChatContinuationStore()
    handle = store.create("conversation-a", {"safe": True})

    with pytest.raises(ChatContinuationError):
        store.claim(handle, "conversation-b")

    assert store.claim(handle, "conversation-a") == {"safe": True}


def test_expired_continuation_cannot_be_claimed():
    now = [100.0]
    store = ChatContinuationStore(clock=lambda: now[0], ttl_seconds=5)
    handle = store.create("conversation-a", {"safe": True})
    now[0] = 105.0

    with pytest.raises(ChatContinuationError):
        store.claim(handle, "conversation-a")
    assert len(store) == 0


def test_expire_reports_removed_entries():
    now = [1.0]
    store = ChatContinuationStore(clock=lambda: now[0], ttl_seconds=2)
    store.create("conversation-a", {"one": 1})
    store.create("conversation-b", {"two": 2})
    now[0] = 3.0

    assert store.expire() == 2
    assert len(store) == 0


def test_concurrent_claims_have_exactly_one_winner():
    store = ChatContinuationStore()
    handle = store.create("conversation-a", {"approved": True})

    def claim():
        try:
            return store.claim(handle, "conversation-a")
        except ChatContinuationError:
            return None

    with ThreadPoolExecutor(max_workers=12) as pool:
        results = list(pool.map(lambda _index: claim(), range(12)))

    winners = [item for item in results if item is not None]
    assert winners == [{"approved": True}]
    assert len(store) == 0


def test_capacity_is_bounded_and_expired_entries_free_capacity():
    now = [10.0]
    store = ChatContinuationStore(
        clock=lambda: now[0], max_entries=1, ttl_seconds=2
    )
    store.create("conversation-a", {"one": 1})

    with pytest.raises(ChatContinuationError) as error:
        store.create("conversation-b", {"two": 2})
    assert error.value.code == "continuation_capacity"

    now[0] = 12.0
    assert store.create("conversation-b", {"two": 2})


@pytest.mark.parametrize("snapshot", [
    {"not_json": object()},
    {"not_finite": float("nan")},
])
def test_snapshot_rejects_non_json_values(snapshot):
    store = ChatContinuationStore()
    with pytest.raises(ValueError):
        store.create("conversation-a", snapshot)


def test_snapshot_size_limit_is_enforced():
    store = ChatContinuationStore(max_snapshot_bytes=16)
    with pytest.raises(ValueError):
        store.create("conversation-a", {"payload": "x" * 100})


def test_invalid_scope_and_handle_fail_closed():
    store = ChatContinuationStore()
    with pytest.raises(ValueError):
        store.create("", {"safe": True})
    with pytest.raises(ChatContinuationError):
        store.claim("", "conversation-a")


def test_discard_invalidates_handle():
    store = ChatContinuationStore()
    handle = store.create("conversation-a", {"safe": True})

    assert store.discard(handle) is True
    assert store.discard(handle) is False
    with pytest.raises(ChatContinuationError):
        store.claim(handle, "conversation-a")



def _api_with_bindings(clock):
    from vramd.api.server import BetterVRAMdAPI

    api = object.__new__(BetterVRAMdAPI)
    api._chat_continuations = ChatContinuationStore(clock=clock)
    api._chat_continuation_bindings = {}
    api._released_awake_holds = []
    from types import SimpleNamespace
    api.manager = SimpleNamespace(
        release_model_awake_hold=api._released_awake_holds.append
    )
    import threading
    api._chat_continuation_bindings_lock = threading.RLock()
    return api


def test_api_binding_is_specific_to_approval_and_event_pair():
    now = [10.0]
    api = _api_with_bindings(lambda: now[0])
    handle = api._chat_continuations.create("conversation-a", {"messages": []})
    api._bind_chat_continuation("approval-a", "event-a", handle)

    assert api._take_chat_continuation("approval-b", "event-a") is None
    assert api._take_chat_continuation("approval-a", "event-b") is None
    assert api._take_chat_continuation("approval-a", "event-a") == handle
    assert api._take_chat_continuation("approval-a", "event-a") is None


def test_api_binding_expiry_discards_underlying_continuation():
    now = [10.0]
    api = _api_with_bindings(lambda: now[0])
    handle = api._chat_continuations.create(
        "conversation-a", {"messages": []}
    )
    api._bind_chat_continuation(
        "approval-a", "event-a", handle, awake_hold_id="tool-hold-expired"
    )
    now[0] = 310.0

    assert api._take_chat_continuation("approval-a", "event-a") is None
    with pytest.raises(ChatContinuationError):
        api._chat_continuations.claim(handle, "conversation-a")
    assert api._released_awake_holds == ["tool-hold-expired"]


def test_denied_approval_discards_continuation_and_releases_model_hold():
    api = _api_with_bindings(lambda: 10.0)
    handle = api._chat_continuations.create("conversation-a", {"messages": []})
    api._bind_chat_continuation(
        "approval-a", "event-a", handle, awake_hold_id="tool-hold-denied"
    )

    api._discard_chat_continuation("approval-a", "event-a")

    assert api._released_awake_holds == ["tool-hold-denied"]
    with pytest.raises(ChatContinuationError):
        api._chat_continuations.claim(handle, "conversation-a")


def test_claiming_approval_continuation_keeps_model_hold_for_resumed_turn():
    api = _api_with_bindings(lambda: 10.0)
    handle = api._chat_continuations.create("conversation-a", {"messages": []})
    api._bind_chat_continuation(
        "approval-a", "event-a", handle, awake_hold_id="tool-hold-resume"
    )

    assert api._take_chat_continuation("approval-a", "event-a") == handle
    assert api._released_awake_holds == []



def test_claim_reconstructs_approved_tool_result_without_reexecution():
    from types import SimpleNamespace

    api = _api_with_bindings(lambda: 10.0)
    conversation_id = "conversation-a"
    event_id = "a" * 32
    call_payloads = [
        {
            "id": "call-approved",
            "type": "function",
            "function": {"name": "sample.read", "arguments": "{\"path\":\"one.txt\"}"},
        },
        {
            "id": "call-not-run",
            "type": "function",
            "function": {"name": "sample.write", "arguments": "{\"path\":\"two.txt\"}"},
        },
    ]
    snapshot = {
        "version": 1,
        "conversation_id": conversation_id,
        "tool_event_id": event_id,
        "pending_tool_call_id": "call-approved",
        "base_message_count": 1,
        "messages": [{"role": "user", "content": "do the work"}],
        "tool_calls": call_payloads,
        "tool_outcomes": [{
            "tool_call_id": "call-approved",
            "tool_event_id": event_id,
            "status": "awaiting_approval",
        }],
        "tool_rounds": [{
            "tool_calls": call_payloads,
            "tool_results": [],
        }],
        "limits": {
            "max_tool_rounds": 4,
            "max_tool_calls": 32,
            "max_tool_result_bytes": 1024 * 1024,
            "max_single_tool_result_bytes": 256 * 1024,
            "total_calls": 2,
            "total_call_payload_bytes": 64,
            "total_outcome_bytes": 10000,
            "total_result_bytes": 0,
        },
    }
    api.manager = SimpleNamespace(conversation_database=SimpleNamespace(
        get_tool_event=lambda _event_id: {
            "conversation_id": conversation_id,
            "status": "completed",
            "result": {"contents": "approved result"},
        }
    ))
    handle = api._chat_continuations.create(conversation_id, snapshot)

    resumed = api.claim_chat_continuation(handle, conversation_id)

    assert resumed["messages"][1]["role"] == "assistant"
    assert resumed["messages"][1]["tool_calls"] == call_payloads
    assert resumed["messages"][2] == {
        "role": "tool",
        "tool_call_id": "call-approved",
        "content": "{\"status\":\"completed\",\"result\":{\"contents\":\"approved result\"}}",
    }
    assert resumed["resumed_tool_outcomes"][0]["status"] == "completed"
    assert resumed["resumed_tool_outcomes"][1]["status"] == "not_executed"
    with pytest.raises(ChatContinuationError):
        api.claim_chat_continuation(handle, conversation_id)


def test_claim_rejects_uncompleted_or_cross_conversation_tool_event():
    from types import SimpleNamespace

    api = _api_with_bindings(lambda: 10.0)
    conversation_id = "conversation-a"
    event_id = "b" * 32
    snapshot = {
        "version": 1,
        "conversation_id": conversation_id,
        "tool_event_id": event_id,
        "pending_tool_call_id": "call-approved",
        "messages": [],
        "tool_calls": [{"id": "call-approved"}],
        "tool_outcomes": [{
            "tool_call_id": "call-approved",
            "tool_event_id": event_id,
            "status": "awaiting_approval",
        }],
        "tool_rounds": [{"tool_calls": [], "tool_results": []}],
    }
    api.manager = SimpleNamespace(conversation_database=SimpleNamespace(
        get_tool_event=lambda _event_id: {
            "conversation_id": "another-conversation",
            "status": "completed",
            "result": {"ok": True},
        }
    ))
    handle = api._chat_continuations.create(conversation_id, snapshot)

    with pytest.raises(ChatContinuationError):
        api.claim_chat_continuation(handle, conversation_id)



def test_resumed_tool_loop_preserves_prior_rounds_usage_and_budgets():
    from types import SimpleNamespace

    api = _api_with_bindings(lambda: 10.0)
    prior_round = {
        "tool_calls": [{"id": "call-approved"}],
        "tool_results": [{
            "tool_call_id": "call-approved",
            "status": "completed",
            "result": {"ok": True},
        }],
    }
    snapshot = {
        "tool_rounds": [prior_round],
        "usage_totals": {"prompt_tokens": 11, "completion_tokens": 7},
        "limits": {
            "max_tool_rounds": 4,
            "max_tool_calls": 32,
            "max_tool_result_bytes": 1024 * 1024,
            "max_single_tool_result_bytes": 256 * 1024,
            "total_calls": 1,
            "total_call_payload_bytes": 12,
            "total_outcome_bytes": 34,
            "total_result_bytes": 56,
        },
    }

    result, rounds, status, usage, _elapsed = api._run_chat_tool_loop(
        result=SimpleNamespace(
            tool_calls=(),
            prompt_tokens=3,
            completion_tokens=2,
        ),
        messages=[{"role": "user", "content": "continue"}],
        model_name="test-model",
        options={},
        priority=0,
        conversation_context=None,
        on_request_started=lambda _request_id: None,
        get_request_id=lambda: 1,
        on_event=lambda _channel, _token: None,
        on_progress=lambda _stage, _message: None,
        is_disconnected=lambda: False,
        write_keepalive=lambda: True,
        write_submitted=lambda _request_id: True,
        continuation_state=snapshot,
    )

    assert result.tool_calls == ()
    assert rounds == [prior_round]
    assert status == "completed"
    assert usage == {"prompt_tokens": 14, "completion_tokens": 9}
