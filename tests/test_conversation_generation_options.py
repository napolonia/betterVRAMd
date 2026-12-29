"""Persistence tests for retryable conversation generation settings."""

import pytest

from vramd.db.database import ConversationDatabase


def test_generation_options_round_trip_on_user_message(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Retry settings")

    message = database.append_message(
        conversation["id"],
        "user",
        "Explain CUDA VMM.",
        generation_options={
            "model": "qwen-coder",
            "max_tokens": 512,
            "temperature": 0.4,
            "top_p": 0.9,
            "top_k": 40,
            "thinking": True,
        },
    )

    restored = database.get_conversation(conversation["id"])["messages"][0]
    assert restored["id"] == message["id"]
    assert restored["generation_options"] == {
        "model": "qwen-coder",
        "max_tokens": 512,
        "temperature": 0.4,
        "top_p": 0.9,
        "top_k": 40,
        "thinking": True,
    }


@pytest.mark.parametrize(
    "options",
    [
        {"api_key": "must-not-be-persisted"},
        {"max_tokens": 0},
        {"max_tokens": True},
        {"temperature": 2.1},
        {"top_p": 0},
        {"top_k": -1},
        {"top_k": True},
        {"thinking": "yes"},
        {"model": ""},
    ],
)
def test_generation_options_reject_unsupported_or_invalid_values(tmp_path, options):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()

    with pytest.raises((TypeError, ValueError)):
        database.append_message(
            conversation["id"],
            "user",
            "Retry me",
            generation_options=options,
        )


def test_legacy_message_without_generation_options_remains_valid(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    database.append_message(conversation["id"], "user", "Legacy prompt")

    message = database.get_conversation(conversation["id"])["messages"][0]
    assert message["generation_options"] is None
