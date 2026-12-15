from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from vramd.plugins.chat_continuations import (
    ChatContinuationError,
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
    api._bind_chat_continuation("approval-a", "event-a", handle)
    now[0] = 310.0

    assert api._take_chat_continuation("approval-a", "event-a") is None
    with pytest.raises(ChatContinuationError):
        api._chat_continuations.claim(handle, "conversation-a")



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
