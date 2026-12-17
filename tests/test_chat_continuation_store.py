from vramd.plugins.chat_continuations import ChatContinuationStore, ChatContinuationError


def test_continuation_remains_available_until_claimed():
    store = ChatContinuationStore()
    handle = store.create("conversation-a", {"messages": [{"role": "assistant", "content": "paused"}]})

    assert len(store) == 1
    assert store.claim(handle, "conversation-a") == {
        "messages": [{"role": "assistant", "content": "paused"}]
    }
    assert len(store) == 0


def test_continuation_is_single_use_and_scoped_to_conversation():
    store = ChatContinuationStore()
    handle = store.create("conversation-a", {"messages": []})

    try:
        store.claim(handle, "conversation-b")
    except ChatContinuationError:
        pass
    else:
        raise AssertionError("A continuation must not be claimable from another conversation.")

    assert store.claim(handle, "conversation-a") == {"messages": []}
    try:
        store.claim(handle, "conversation-a")
    except ChatContinuationError:
        pass
    else:
        raise AssertionError("A continuation must be consumed by its first successful claim.")
