"""Tests for safe, non-destructive conversation branches."""

import sqlite3

from vramd.db import ConversationDatabase, ConversationOperationConflictError


def test_schema_v2_database_migrates_without_losing_conversations(tmp_path):
    path = tmp_path / "v2.sqlite3"
    connection = sqlite3.connect(path)
    connection.executescript(
        """
        CREATE TABLE conversations (
            id TEXT PRIMARY KEY,
            title TEXT NOT NULL,
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );
        CREATE TABLE messages (
            id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            position INTEGER NOT NULL CHECK(position >= 0),
            role TEXT NOT NULL CHECK(role IN ('system', 'developer', 'user', 'assistant')),
            content_json TEXT NOT NULL,
            created_at REAL NOT NULL,
            request_id TEXT,
            client_message_id TEXT,
            UNIQUE(conversation_id, position),
            UNIQUE(conversation_id, client_message_id)
        );
        CREATE INDEX messages_conversation_order ON messages(conversation_id, position);
        CREATE INDEX conversations_updated ON conversations(updated_at DESC, id);
        CREATE TABLE attachments (
            id TEXT PRIMARY KEY,
            conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
            storage_key TEXT NOT NULL UNIQUE,
            mime_type TEXT NOT NULL CHECK(mime_type IN ('image/jpeg', 'image/png', 'image/webp')),
            size_bytes INTEGER NOT NULL CHECK(size_bytes > 0 AND size_bytes <= 8388608),
            sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
            created_at REAL NOT NULL
        );
        CREATE INDEX attachments_conversation ON attachments(conversation_id, created_at, id);
        INSERT INTO conversations(id, title, created_at, updated_at)
        VALUES ('legacy-conversation', 'Legacy conversation', 1, 1);
        INSERT INTO messages(
            id, conversation_id, position, role, content_json, created_at
        ) VALUES (
            'legacy-message', 'legacy-conversation', 0, 'user', '"Legacy prompt"', 1
        );
        PRAGMA user_version = 2;
        """
    )
    connection.close()

    database = ConversationDatabase(path)
    restored = database.get_conversation("legacy-conversation")

    with sqlite3.connect(path) as migrated:
        assert migrated.execute("PRAGMA user_version").fetchone()[0] == ConversationDatabase.SCHEMA_VERSION
        columns = {
            row[1] for row in migrated.execute("PRAGMA table_info(messages)")
        }
        assert "generation_options_json" in columns
        assert migrated.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='conversation_fork_operations'"
        ).fetchone() is not None
        operation_columns = {
            row[1] for row in migrated.execute("PRAGMA table_info(conversation_fork_operations)")
        }
        assert "request_fingerprint" in operation_columns

    assert restored["title"] == "Legacy conversation"
    assert restored["parent_conversation_id"] is None
    assert restored["messages"][0]["content"] == "Legacy prompt"
    assert restored["messages"][0]["generation_options"] is None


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


def test_assistant_answer_branch_copies_through_selected_answer_without_modifying_source(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation("Long project")
    first = database.append_message(source["id"], "user", "Earlier question")
    first_answer = database.append_message(
        source["id"], "assistant", "Earlier answer",
        generation_metadata={
            "version": 1, "elapsed_seconds": 1.0,
            "completion_tokens": 12, "tokens_per_second": 12.0,
        },
    )
    selected_user = database.append_message(source["id"], "user", "Selected question")
    selected_answer = database.append_message(
        source["id"], "assistant", "Selected answer",
        request_id=71,
        generation_metadata={
            "version": 1, "elapsed_seconds": 2.0,
            "completion_tokens": 24, "tokens_per_second": 12.0,
        },
    )
    database.append_message(source["id"], "user", "Later question")
    original_before = database.get_conversation(source["id"])

    branch = database.create_conversation_branch(
        source["id"], selected_answer["id"],
        operation="assistant",
        operation_id="assistant-branch-001",
    )

    assert database.get_conversation(source["id"]) == original_before
    assert branch["parent_conversation_id"] == source["id"]
    assert branch["forked_from_message_id"] == selected_answer["id"]
    assert branch["title"] == "Long project (branch)"
    assert [message["content"] for message in branch["messages"]] == [
        "Earlier question", "Earlier answer", "Selected question", "Selected answer"
    ]
    assert [message["role"] for message in branch["messages"]] == [
        "user", "assistant", "user", "assistant"
    ]
    assert branch["messages"][-1]["generation_metadata"] == {
        "version": 1, "elapsed_seconds": 2.0,
        "completion_tokens": 24, "tokens_per_second": 12.0,
    }
    assert all(message["request_id"] is None for message in branch["messages"])
    assert all(
        message["id"] not in {
            first["id"], first_answer["id"], selected_user["id"], selected_answer["id"]
        }
        for message in branch["messages"]
    )


def test_regenerate_is_not_a_branch_operation(tmp_path):
    import pytest

    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation("Retry")
    selected = database.append_message(source["id"], "user", "Ask again")
    with pytest.raises(ValueError, match="Branch operation must be edit or assistant"):
        database.create_conversation_branch(
            source["id"], selected["id"], operation="regenerate",
            operation_id="regen-op-001",
        )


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
        source["id"], selected["id"], operation="edit",
        operation_id="edit-recovery-001", replacement_content="Edited next prompt",
    )

    assert [message["content"] for message in branch["messages"]] == [
        "Failed with useful partial",
        "Useful partial answer",
        "Edited next prompt",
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
        source["id"], selected["id"], operation="edit",
        operation_id="edit-settings-update-001", replacement_content="Prompt",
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


def test_branch_rejects_reused_operation_id_for_different_source(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation()
    first = database.append_message(source["id"], "user", "First prompt")
    second = database.append_message(source["id"], "user", "Second prompt")
    database.create_conversation_branch(
        source["id"], first["id"], operation="edit",
        operation_id="same-operation-id", replacement_content="Edited first",
    )

    import pytest
    with pytest.raises(ConversationOperationConflictError, match="different source"):
        database.create_conversation_branch(
            source["id"], second["id"], operation="edit",
            operation_id="same-operation-id", replacement_content="Edited second",
        )



def test_branch_rejects_reused_operation_id_for_different_request_fingerprint(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation()
    selected = database.append_message(source["id"], "user", "Prompt")
    fingerprint = "a" * 64

    first = database.create_conversation_branch(
        source["id"], selected["id"], operation="edit",
        operation_id="same-payload-operation", replacement_content="Edited prompt",
        request_fingerprint=fingerprint,
    )
    retry = database.create_conversation_branch(
        source["id"], selected["id"], operation="edit",
        operation_id="same-payload-operation", replacement_content="Edited prompt",
        request_fingerprint=fingerprint,
    )

    assert retry["duplicate"] is True
    assert retry["id"] == first["id"]

    import pytest
    with pytest.raises(ConversationOperationConflictError, match="different request content or settings"):
        database.create_conversation_branch(
            source["id"], selected["id"], operation="edit",
            operation_id="same-payload-operation", replacement_content="Different edit",
            request_fingerprint="b" * 64,
        )



def test_edit_latest_prompt_replaces_answer_in_same_conversation_without_backup(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Latest edit")
    user = database.append_message(
        conversation["id"], "user", "Original prompt",
        request_id=41,
        generation_options={"model": "coder", "max_tokens": 128, "temperature": 0.4, "top_p": 0.9},
    )
    database.append_assistant_response(
        conversation["id"], "Original answer", request_id=41
    )
    database.append_message(
        conversation["id"], "assistant", "Second original answer", request_id=42
    )

    edited = database.edit_message_in_conversation(
        conversation["id"], user["id"], "Corrected prompt"
    )
    restored = database.get_conversation(conversation["id"])

    assert edited["id"] == user["id"]
    assert edited["content"] == "Corrected prompt"
    assert edited["request_id"] is None
    assert edited["client_message_id"].startswith("edit-")
    assert [message["role"] for message in restored["messages"]] == ["user"]
    assert restored["messages"][0]["content"] == "Corrected prompt"
    assert restored["has_backup"] is False
    assert restored["backup_marker_message_id"] is None


def test_edit_earlier_prompt_keeps_one_backup_and_restore_replaces_new_continuation(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Earlier edit")
    first = database.append_message(conversation["id"], "user", "First question", request_id=51)
    first_answer = database.append_message(
        conversation["id"], "assistant", "First answer", request_id=51
    )
    selected = database.append_message(
        conversation["id"], "user", "Original second question", request_id=52
    )
    old_answer = database.append_message(
        conversation["id"], "assistant", "Original second answer", request_id=52
    )
    later = database.append_message(conversation["id"], "user", "Later question", request_id=53)
    later_answer = database.append_message(
        conversation["id"], "assistant", "Later answer", request_id=53
    )

    edited = database.edit_message_in_conversation(
        conversation["id"], selected["id"], "Corrected second question",
        preserve_following_as_backup=True,
    )
    active = database.get_conversation(conversation["id"])

    assert [message["content"] for message in active["messages"]] == [
        "First question", "First answer", "Corrected second question"
    ]
    assert active["has_backup"] is True
    assert active["backup_marker_message_id"] == edited["id"]
    assert edited["id"] != selected["id"]

    with database._connection() as connection:
        backup_rows = connection.execute(
            "SELECT id, position, is_backup FROM messages WHERE conversation_id = ? ORDER BY position",
            (conversation["id"],),
        ).fetchall()
    archived = [row for row in backup_rows if row["is_backup"]]
    assert {row["id"] for row in archived} == {
        selected["id"], old_answer["id"], later["id"], later_answer["id"]
    }
    assert all(row["position"] > 5 for row in archived)

    database.link_message_to_request(
        conversation["id"], first["id"], 51, expected_request_id=51
    )
    database.link_message_to_request(conversation["id"], first["id"], 57)
    prefix_attempt = database.append_assistant_response(
        conversation["id"], "New prefix attempt", request_id=57
    )
    database.link_message_to_request(conversation["id"], edited["id"], 56)
    database.append_assistant_response(
        conversation["id"], "Edited continuation answer", request_id=56
    )
    database.link_message_to_request(conversation["id"], edited["id"], 58)
    database.append_assistant_response(
        conversation["id"], "Regenerated continuation answer", request_id=58
    )
    new_turn = database.append_message(
        conversation["id"], "user", "New edited continuation", request_id=54
    )
    database.append_assistant_response(
        conversation["id"], "New edited answer", request_id=54
    )
    assert new_turn["id"] != selected["id"]

    restored = database.restore_conversation_backup(conversation["id"])
    assert [message["content"] for message in restored["messages"]] == [
        "First question", "First answer", "New prefix attempt",
        "Original second question", "Original second answer",
        "Later question", "Later answer",
    ]
    assert [message["id"] for message in restored["messages"]] == [
        first["id"], first_answer["id"], prefix_attempt["id"], selected["id"],
        old_answer["id"], later["id"], later_answer["id"],
    ]
    assert restored["has_backup"] is False
    assert restored["backup_marker_message_id"] is None


def test_second_clear_replaces_existing_backup_with_current_continuation(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Replace backup")
    first = database.append_message(conversation["id"], "user", "First")
    first_answer = database.append_message(conversation["id"], "assistant", "First answer")
    selected = database.append_message(conversation["id"], "user", "Second")
    old_answer = database.append_message(conversation["id"], "assistant", "Second answer")

    edited_second = database.edit_message_in_conversation(
        conversation["id"], selected["id"], "Edited second",
        preserve_following_as_backup=True,
    )
    database.append_assistant_response(
        conversation["id"], "Edited second answer", request_id=71
    )
    database.append_message(conversation["id"], "user", "New continuation question")
    database.append_message(conversation["id"], "assistant", "New continuation answer")

    edited_first = database.edit_message_in_conversation(
        conversation["id"], first["id"], "Edited first",
        preserve_following_as_backup=True,
    )
    active = database.get_conversation(conversation["id"])
    assert [message["content"] for message in active["messages"]] == ["Edited first"]
    assert active["has_backup"] is True
    assert active["backup_marker_message_id"] == edited_first["id"]

    restored = database.restore_conversation_backup(conversation["id"])
    assert [message["content"] for message in restored["messages"]] == [
        "First", "First answer", "Edited second", "Edited second answer",
        "New continuation question", "New continuation answer",
    ]
    assert [message["id"] for message in restored["messages"]][0] == first["id"]
    assert edited_second["id"] != selected["id"]
    assert old_answer["id"] not in [message["id"] for message in restored["messages"]]
    assert restored["has_backup"] is False


def test_restore_without_backup_is_rejected(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("No backup")
    import pytest
    with pytest.raises(Exception, match="No conversation backup"):
        database.restore_conversation_backup(conversation["id"])



def test_clear_and_restore_keep_original_managed_attachment_references(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Attachment backup")
    attachment_id = "a" * 32
    database.create_attachment(
        attachment_id=attachment_id,
        conversation_id=conversation["id"],
        storage_key=f"{attachment_id[:2]}/{attachment_id}.bin",
        mime_type="image/png",
        size_bytes=100,
        sha256="d" * 64,
    )
    original_content = [
        {"type": "text", "text": "Describe this image"},
        {
            "type": "image_attachment",
            "attachment_id": attachment_id,
            "mime_type": "image/png",
            "size_bytes": 100,
            "sha256": "d" * 64,
        },
    ]
    selected = database.append_message(
        conversation["id"], "user", original_content, request_id=61
    )
    database.append_assistant_response(
        conversation["id"], "Original image answer", request_id=61
    )
    database.append_message(conversation["id"], "user", "Later question")

    edited_content = database.replace_message_text(original_content, "Corrected image prompt")
    database.edit_message_in_conversation(
        conversation["id"], selected["id"], edited_content,
        preserve_following_as_backup=True,
    )
    active = database.get_conversation(conversation["id"])
    active_image = next(
        part for part in active["messages"][-1]["content"]
        if part.get("type") == "image_attachment"
    )
    assert active_image["attachment_id"] == attachment_id

    restored = database.restore_conversation_backup(conversation["id"])
    restored_image = next(
        part for part in restored["messages"][0]["content"]
        if part.get("type") == "image_attachment"
    )
    assert restored_image["attachment_id"] == attachment_id
    assert restored["messages"][0]["content"] == original_content
