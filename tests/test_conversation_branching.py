"""Tests for safe, non-destructive conversation branches."""

from vramd.db import ConversationDatabase


def test_edit_text_merge_preserves_server_owned_attachment_snapshots():
    original = [
        {"type": "text", "text": "Old prompt"},
        {
            "type": "library_document",
            "library_file_id": "a" * 32,
            "filename": "report.pdf",
            "content_text": "Trusted extracted text",
            "content_text_sha256": "b" * 64,
            "content_text_size_bytes": 21,
            "extraction_method": "pypdf",
        },
        {
            "type": "image_attachment",
            "attachment_id": "c" * 32,
            "mime_type": "image/png",
            "size_bytes": 100,
            "sha256": "d" * 64,
        },
    ]

    edited = ConversationDatabase.replace_message_text(original, "New prompt")
    without_text = ConversationDatabase.replace_message_text(original, "")

    assert edited[0] == {"type": "text", "text": "New prompt"}
    assert edited[1:] == original[1:]
    assert without_text == original[1:]
    assert original[0]["text"] == "Old prompt"


def test_edit_branch_preserves_original_and_only_copies_prefix(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation("Long project")
    first = database.append_message(source["id"], "user", "Earlier question")
    answer = database.append_message(source["id"], "assistant", "Earlier answer", request_id=10)
    selected = database.append_message(
        source["id"], "user", "Original prompt",
        generation_options={"model": "coder", "max_tokens": 256, "temperature": 0.3, "top_p": 0.9},
    )
    database.append_message(source["id"], "assistant", "Original answer", request_id=11)
    database.append_message(source["id"], "user", "Later question")

    original_before = database.get_conversation(source["id"])
    branch = database.create_conversation_branch(
        source["id"], selected["id"], operation="edit",
        operation_id="edit-op-001", replacement_content="Corrected prompt",
    )
    original_after = database.get_conversation(source["id"])

    assert original_after == original_before
    assert branch["parent_conversation_id"] == source["id"]
    assert branch["forked_from_message_id"] == selected["id"]
    assert branch["title"] == "Long project (edited)"
    assert [message["content"] for message in branch["messages"]] == [
        "Earlier question", "Earlier answer", "Corrected prompt"
    ]
    assert [message["role"] for message in branch["messages"]] == [
        "user", "assistant", "user"
    ]
    assert branch["messages"][-1]["generation_options"] == selected["generation_options"]
    assert all(message["request_id"] is None for message in branch["messages"])
    assert all(message["id"] not in {first["id"], answer["id"], selected["id"]} for message in branch["messages"])


def test_regenerate_branch_is_idempotent_and_excludes_selected_answer(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation("Retry")
    selected = database.append_message(source["id"], "user", "Ask again")
    database.append_message(source["id"], "assistant", "Old answer", request_id=42)
    database.append_message(source["id"], "user", "A later turn")

    first = database.create_conversation_branch(
        source["id"], selected["id"], operation="regenerate",
        operation_id="regen-op-001",
    )
    retry = database.create_conversation_branch(
        source["id"], selected["id"], operation="regenerate",
        operation_id="regen-op-001",
    )

    assert first["duplicate"] is False
    assert retry["duplicate"] is True
    assert retry["id"] == first["id"]
    assert [message["content"] for message in first["messages"]] == ["Ask again"]


def test_branch_prefix_uses_existing_failed_turn_recovery_rules(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation("Recovery")
    database.append_message(source["id"], "user", "Incomplete prompt", request_id=1)
    database.append_message(
        source["id"], "assistant",
        {"status": "incomplete", "partial_text": "thinking only"}, request_id=1,
    )
    database.append_message(source["id"], "user", "Failed without answer", request_id=2)
    database.append_message(
        source["id"], "assistant",
        {"status": "failed", "partial_text": ""}, request_id=2,
    )
    database.append_message(source["id"], "user", "Failed with useful partial", request_id=3)
    database.append_message(
        source["id"], "assistant",
        {"status": "failed", "partial_text": "Useful partial answer"}, request_id=3,
    )
    selected = database.append_message(source["id"], "user", "Next prompt")

    branch = database.create_conversation_branch(
        source["id"], selected["id"], operation="regenerate",
        operation_id="regen-recovery-001",
    )

    assert [message["content"] for message in branch["messages"]] == [
        "Failed with useful partial",
        "Useful partial answer",
        "Next prompt",
    ]


def test_branch_target_gets_submission_identity_and_selected_settings(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation("Settings")
    selected = database.append_message(
        source["id"], "user", "Original prompt",
        generation_options={
            "model": "old-model", "max_tokens": 256,
            "temperature": 0.7, "top_p": 0.95,
        },
    )

    branch = database.create_conversation_branch(
        source["id"], selected["id"], operation="edit",
        operation_id="edit-settings-001",
        replacement_content="Edited prompt",
        generation_options_override={
            "model": "new-model", "max_tokens": 384,
            "temperature": 0.0, "top_p": 0.8, "thinking": True,
        },
    )
    target = branch["messages"][-1]

    assert target["client_message_id"] == "branch-" + branch["id"]
    assert target["request_id"] is None
    assert target["generation_options"] == {
        "model": "new-model",
        "max_tokens": 384,
        "temperature": 0.0,
        "top_p": 0.8,
        "thinking": True,
    }


def test_pending_branch_prompt_settings_can_change_only_before_claim(tmp_path):
    import pytest

    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation()
    selected = database.append_message(
        source["id"], "user", "Prompt",
        generation_options={
            "model": "old-model", "max_tokens": 256,
            "temperature": 0.7, "top_p": 0.95,
        },
    )
    branch = database.create_conversation_branch(
        source["id"], selected["id"], operation="regenerate",
        operation_id="regen-settings-update-001",
    )
    target = branch["messages"][-1]
    options = {
        "model": "new-model", "max_tokens": 384,
        "temperature": 0.0, "top_p": 0.8,
    }

    updated = database.update_pending_message_generation_options(
        branch["id"], target["id"], target["client_message_id"], options
    )
    assert updated["generation_options"] == options

    database.claim_message_for_request(
        branch["id"], target["id"], "pending:test-claim"
    )
    with pytest.raises(ValueError, match="unsubmitted branch prompt"):
        database.update_pending_message_generation_options(
            branch["id"], target["id"], target["client_message_id"], options
        )


def test_branch_rejects_reused_operation_id_for_different_action(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation()
    selected = database.append_message(source["id"], "user", "Prompt")
    database.create_conversation_branch(
        source["id"], selected["id"], operation="regenerate",
        operation_id="same-operation-id",
    )

    import pytest
    with pytest.raises(ValueError, match="different source"):
        database.create_conversation_branch(
            source["id"], selected["id"], operation="edit",
            operation_id="same-operation-id", replacement_content="Edited",
        )
