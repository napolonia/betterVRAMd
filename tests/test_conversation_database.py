"""Tests for durable SQLite conversation and message storage."""

import hashlib
import json
import sqlite3
import time
from pathlib import Path

import pytest

from vramd.db import (
    ConversationDatabase,
    ConversationDatabaseError,
    ConversationNotFoundError,
)
from vramd.core.config import DEFAULT_CONFIG, VRAMdConfig, load_config
from vramd.core.scheduler import InferenceScheduler
from vramd.context.source_manifest import build_context_source_snapshot, _message_fingerprint


def test_database_creates_parent_directory_and_versioned_schema(tmp_path: Path):
    database_file = tmp_path / "state" / "db" / "conversations.sqlite3"

    database = ConversationDatabase(database_file)

    assert database.database_file == database_file
    assert database_file.is_file()
    with sqlite3.connect(database_file) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == database.SCHEMA_VERSION
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }
    assert {"conversations", "messages", "attachments", "message_requests", "tool_events", "conversation_context_summaries", "conversation_message_summaries", "conversation_tool_call_summaries"} <= tables



def test_per_message_summaries_are_source_bound_and_do_not_change_messages(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Message summaries")
    user = database.append_message(
        conversation["id"], "user", "Original user prompt",
        request_id=71,
        client_message_id="summary-user",
    )
    assistant = database.append_assistant_response(
        conversation["id"], "Original assistant answer",
        request_id=71,
    )

    user_fingerprint = _message_fingerprint(user)
    assert database.publish_message_summary(
        user["id"],
        "Summary of the user prompt.",
        expected_source_fingerprint=user_fingerprint,
    )
    assert database.get_message_summary(user["id"], user_fingerprint) == (
        "Summary of the user prompt."
    )

    # Assistant summaries can be attached after the final message row is created.
    assert database.publish_message_summary(
        assistant["id"], "Summary of the assistant answer."
    )
    assistant_fingerprint = _message_fingerprint(assistant)
    assert database.get_message_summary(
        assistant["id"], assistant_fingerprint
    ) == "Summary of the assistant answer."

    # A stale worker cannot publish against a changed canonical message.
    assert not database.publish_message_summary(
        user["id"],
        "Stale summary.",
        expected_source_fingerprint="0" * 64,
    )
    with sqlite3.connect(database.database_file) as connection:
        connection.execute(
            "UPDATE messages SET content_json = ? WHERE id = ?",
            (json.dumps("Edited user prompt"), user["id"]),
        )
    assert database.get_message_summary(user["id"], user_fingerprint) is None

    restored = database.get_conversation(conversation["id"])
    assert restored["messages"][0]["content"] == "Edited user prompt"
    assert restored["messages"][1]["content"] == "Original assistant answer"


def test_list_message_summaries_reports_saved_missing_and_stale_entries(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Inspect message summaries")
    saved = database.append_message(conversation["id"], "user", "Saved source")
    missing = database.append_message(conversation["id"], "assistant", "No summary yet")
    stale = database.append_message(conversation["id"], "user", "Will be edited")

    assert database.publish_message_summary(
        saved["id"], "Persisted user summary.",
        expected_source_fingerprint=_message_fingerprint(saved),
    )
    assert database.publish_message_summary(stale["id"], "Summary before edit.")
    with sqlite3.connect(database.database_file) as connection:
        connection.execute(
            "UPDATE messages SET content_json = ? WHERE id = ?",
            (json.dumps("Edited after summary"), stale["id"]),
        )

    result = database.list_message_summaries(conversation["id"])
    assert result["total_count"] == 3
    assert result["saved_count"] == 1
    assert result["missing_count"] == 1
    assert result["stale_count"] == 1
    assert [item["status"] for item in result["messages"]] == [
        "saved", "missing", "stale"
    ]
    assert result["messages"][0]["summary"] == "Persisted user summary."
    assert result["messages"][1]["summary"] is None
    assert result["messages"][2]["summary"] is None
    assert result["messages"][2]["content"] == "Edited after summary"


def test_conversation_and_messages_survive_database_reopen(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    first = ConversationDatabase(database_file)
    conversation = first.create_conversation("Persistent chat")
    user_message = first.append_message(
        conversation["id"],
        "user",
        "Hello",
        client_message_id="client-1",
    )
    first.append_message(
        conversation["id"],
        "assistant",
        {"text": "Hello back", "reasoning": "A short greeting."},
        request_id=42,
    )

    restored = ConversationDatabase(database_file).get_conversation(
        conversation["id"]
    )

    assert restored["title"] == "Persistent chat"
    assert [message["role"] for message in restored["messages"]] == [
        "user",
        "assistant",
    ]
    assert restored["messages"][0]["id"] == user_message["id"]
    assert restored["messages"][1]["content"] == {"text": "Hello back"}
    assert restored["messages"][1]["request_id"] == "42"
    assert restored["messages"][1]["generation_metadata"] is None


def test_assistant_generation_metadata_round_trips_and_is_validated(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    database = ConversationDatabase(database_file)
    conversation = database.create_conversation("Generation metrics")
    metadata = {
        "version": 1,
        "elapsed_seconds": 12.5,
        "completion_tokens": 64,
        "tokens_per_second": 5.12,
    }
    user = database.append_message(
        conversation["id"], "user", "Prompt", client_message_id="generation-metrics-turn"
    )
    database.link_message_to_request(conversation["id"], user["id"], 812)
    assistant = database.append_assistant_response(
        conversation["id"],
        "A completed response",
        request_id=812,
        generation_metadata=metadata,
    )

    restored = ConversationDatabase(database_file).get_conversation(conversation["id"])
    saved = restored["messages"][1]
    assert saved["id"] == assistant["id"]
    assert saved["request_id"] == "812"
    assert saved["generation_metadata"] == metadata


@pytest.mark.parametrize("metadata", [
    {"version": 2, "elapsed_seconds": 1.0, "completion_tokens": 2, "tokens_per_second": 2.0},
    {"version": 1, "elapsed_seconds": -1.0, "completion_tokens": 2, "tokens_per_second": 2.0},
    {"version": 1, "elapsed_seconds": 1.0, "completion_tokens": True, "tokens_per_second": 2.0},
    {"version": 1, "elapsed_seconds": 1.0, "completion_tokens": 2, "tokens_per_second": float("nan")},
    {"version": 1, "elapsed_seconds": None, "completion_tokens": None, "tokens_per_second": None},
    {"version": 1, "elapsed_seconds": 1.0, "completion_tokens": 2, "tokens_per_second": 2.0, "extra": 1},
])
def test_generation_metadata_rejects_invalid_shapes(tmp_path: Path, metadata):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    with pytest.raises((TypeError, ValueError)):
        database.append_message(
            conversation["id"], "assistant", "Answer",
            generation_metadata=metadata,
        )


def test_generation_metadata_is_only_allowed_on_completed_assistant_messages(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    metadata = {
        "version": 1,
        "elapsed_seconds": 1.0,
        "completion_tokens": 2,
        "tokens_per_second": 2.0,
    }
    with pytest.raises(ValueError, match="assistant messages"):
        database.append_message(
            conversation["id"], "user", "Prompt",
            generation_metadata=metadata,
        )
    with pytest.raises(ValueError, match="completed assistant"):
        database.append_message(
            conversation["id"], "assistant",
            {"status": "failed", "error": "failed", "partial_text": ""},
            generation_metadata=metadata,
        )


def test_renaming_conversation_does_not_change_recency(tmp_path: Path, monkeypatch):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Original title")
    original_updated_at = conversation["updated_at"]

    # A title-only update must not consult the clock or move the conversation
    # in Current, Recent, or History ordering.
    monkeypatch.setattr(
        "vramd.db.database.time.time",
        lambda: original_updated_at + 3600,
    )
    renamed = database.update_title(conversation["id"], "Renamed title")

    assert renamed["title"] == "Renamed title"
    assert renamed["updated_at"] == original_updated_at
    assert database.get_conversation(conversation["id"])["updated_at"] == original_updated_at


def test_messages_keep_structured_multimodal_content_as_json(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    attachment_id = "a" * 32
    database.create_attachment(
        attachment_id=attachment_id,
        conversation_id=conversation["id"],
        storage_key="aa/" + attachment_id + ".bin",
        mime_type="image/png",
        size_bytes=45,
        sha256="b" * 64,
    )
    content = [
        {"type": "text", "text": "Describe this image"},
        {
            "type": "image_attachment",
            "attachment_id": attachment_id,
            "mime_type": "image/png",
            "size_bytes": 45,
            "sha256": "b" * 64,
        },
    ]

    saved = database.append_message(conversation["id"], "user", content)
    restored = database.get_conversation(conversation["id"])

    assert saved["content"] == content
    assert restored["messages"][0]["content"] == content


def test_message_positions_are_monotonic_and_conversation_order_is_stable(
    tmp_path: Path,
):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()

    first = database.append_message(conversation["id"], "user", "First")
    second = database.append_message(conversation["id"], "assistant", "Second")
    third = database.append_message(conversation["id"], "user", "Third")

    assert [first["position"], second["position"], third["position"]] == [0, 1, 2]
    assert [
        message["id"]
        for message in database.get_conversation(conversation["id"])["messages"]
    ] == [first["id"], second["id"], third["id"]]


def test_client_message_id_makes_append_idempotent(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()

    first = database.append_message(
        conversation["id"], "user", "Same message", client_message_id="send-1"
    )
    retry = database.append_message(
        conversation["id"], "user", "Same message", client_message_id="send-1"
    )

    assert retry["id"] == first["id"]
    assert len(database.get_conversation(conversation["id"])["messages"]) == 1


def test_reusing_client_message_id_for_different_content_is_rejected(
    tmp_path: Path,
):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    database.append_message(
        conversation["id"], "user", "Original", client_message_id="send-1"
    )

    with pytest.raises(ValueError, match="different content"):
        database.append_message(
            conversation["id"], "user", "Changed", client_message_id="send-1"
        )


def test_link_message_to_request_survives_reopen(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    database = ConversationDatabase(database_file)
    conversation = database.create_conversation()
    message = database.append_message(conversation["id"], "user", "Prompt")

    linked = database.link_message_to_request(
        conversation["id"], message["id"], 123
    )
    restored = ConversationDatabase(database_file).get_conversation(
        conversation["id"]
    )

    assert linked["request_id"] == "123"
    assert restored["messages"][0]["request_id"] == "123"


def test_assistant_outcomes_remain_distinct_across_scheduler_restarts(
    tmp_path: Path, monkeypatch
):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Persistent request identity")
    prefixes = iter((0x12345678, 0x12345679))
    monkeypatch.setattr(
        "vramd.core.scheduler.secrets.randbits",
        lambda bits: next(prefixes),
    )

    first_scheduler = InferenceScheduler(VRAMdConfig())
    first_request = first_scheduler.submit("model", "First prompt")
    first_user = database.append_message(
        conversation["id"],
        "user",
        "First prompt",
        client_message_id="first-turn",
    )
    database.link_message_to_request(
        conversation["id"], first_user["id"], first_request.request_id
    )
    database.append_assistant_response(
        conversation["id"],
        "First answer",
        request_id=first_request.request_id,
    )

    second_scheduler = InferenceScheduler(VRAMdConfig())
    second_request = second_scheduler.submit("model", "Second prompt")
    second_user = database.append_message(
        conversation["id"],
        "user",
        "Second prompt",
        client_message_id="second-turn",
    )
    database.link_message_to_request(
        conversation["id"], second_user["id"], second_request.request_id
    )
    database.append_assistant_response(
        conversation["id"],
        "Second answer",
        request_id=second_request.request_id,
    )

    restored = database.get_conversation(conversation["id"])
    assert first_request.request_id != second_request.request_id
    assert database.get_message_by_request(first_request.request_id)["id"] == first_user["id"]
    assert database.get_message_by_request(second_request.request_id)["id"] == second_user["id"]
    assert [message["content"] for message in restored["messages"]] == [
        "First prompt",
        "First answer",
        "Second prompt",
        "Second answer",
    ]


def test_edit_branch_copies_assistant_generation_metadata(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    source = database.create_conversation("Source")
    first_user = database.append_message(
        source["id"], "user", "First prompt", client_message_id="first",
    )
    database.link_message_to_request(source["id"], first_user["id"], 51)
    metadata = {
        "version": 1,
        "elapsed_seconds": 3.25,
        "completion_tokens": 17,
        "tokens_per_second": 5.23,
    }
    assistant = database.append_assistant_response(
        source["id"], "First answer", request_id=51,
        generation_metadata=metadata,
    )
    second_user = database.append_message(
        source["id"], "user", "Regenerate this", client_message_id="second",
    )

    branch = database.create_conversation_branch(
        source["id"],
        second_user["id"],
        operation="edit",
        operation_id="metadata-branch-001",
        replacement_content="Edited prompt",
        include_target_message=False,
    )

    cloned = branch["messages"][1]
    assert cloned["id"] != assistant["id"]
    assert cloned["generation_metadata"] == metadata


def test_retry_generation_metadata_stays_with_its_assistant_attempt(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Retry metrics")
    user = database.append_message(
        conversation["id"], "user", "Retry this prompt",
        client_message_id="retry-metrics-turn",
    )
    first_metadata = {
        "version": 1,
        "elapsed_seconds": 4.0,
        "completion_tokens": 20,
        "tokens_per_second": 5.0,
    }
    second_metadata = {
        "version": 1,
        "elapsed_seconds": 2.5,
        "completion_tokens": 15,
        "tokens_per_second": 6.0,
    }

    database.link_message_to_request(conversation["id"], user["id"], 61)
    database.append_assistant_response(
        conversation["id"], "First attempt", request_id=61,
        generation_metadata=first_metadata,
    )
    database.link_message_to_request(conversation["id"], user["id"], 62)
    database.append_assistant_response(
        conversation["id"], "Retried answer", request_id=62,
        generation_metadata=second_metadata,
    )

    assistants = [
        message for message in database.get_conversation(conversation["id"])["messages"]
        if message["role"] == "assistant"
    ]
    assert [(message["request_id"], message["generation_metadata"]) for message in assistants] == [
        ("61", first_metadata),
        ("62", second_metadata),
    ]


def test_retry_assistant_outcome_is_appended_after_previous_attempt(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Retry ordering")
    user = database.append_message(
        conversation["id"],
        "user",
        "Original prompt",
        client_message_id="retry-turn",
    )
    database.link_message_to_request(conversation["id"], user["id"], 41)
    database.append_assistant_response(
        conversation["id"],
        {"status": "failed", "error": "temporary failure", "partial_text": ""},
        request_id=41,
    )

    database.link_message_to_request(conversation["id"], user["id"], 42)
    database.append_assistant_response(
        conversation["id"],
        "Recovered answer",
        request_id=42,
    )

    assert database.get_message_by_request(41)["id"] == user["id"]
    assert database.get_message_by_request(42)["id"] == user["id"]
    messages = database.get_conversation(conversation["id"])["messages"]
    assert [message["role"] for message in messages] == [
        "user", "assistant", "assistant",
    ]
    assert messages[1]["content"]["status"] == "failed"
    assert messages[2]["content"] == "Recovered answer"

    followup = database.append_message(
        conversation["id"],
        "user",
        "Follow-up",
        client_message_id="followup-turn",
    )
    context = database.get_context_messages_for_turn(
        conversation["id"],
        ["retry-turn", "followup-turn"],
        "followup-turn",
    )
    assert [message["role"] for message in context] == [
        "user", "assistant", "user",
    ]
    assert context[1]["content"] == "Recovered answer"
    assert context[2]["id"] == followup["id"]


def test_conversation_list_is_updated_and_paginated(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    first = database.create_conversation("First")
    time.sleep(0.002)
    second = database.create_conversation("Second")
    database.append_message(second["id"], "user", "A message")

    page = database.list_conversations(limit=1, offset=0)

    assert page["pagination"] == {
        "limit": 1,
        "offset": 0,
        "total": 2,
        "has_more": True,
    }
    assert page["data"][0]["id"] == second["id"]
    assert page["data"][0]["message_count"] == 1
    assert first["id"] != second["id"]


def test_title_update_persists(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    database = ConversationDatabase(database_file)
    conversation = database.create_conversation()

    updated = database.update_title(conversation["id"], "Renamed")
    restored = ConversationDatabase(database_file).get_conversation(
        conversation["id"]
    )

    assert updated["title"] == "Renamed"
    assert restored["title"] == "Renamed"


def test_pinned_state_persists_and_does_not_change_conversation_recency(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    database = ConversationDatabase(database_file)
    pinned = database.create_conversation("Pinned")
    database.append_message(pinned["id"], "user", "Keep this message")
    original_updated_at = database.get_conversation(pinned["id"])["updated_at"]
    time.sleep(0.002)
    recent = database.create_conversation("Recent")

    updated = database.set_pinned(pinned["id"], True)
    restored_database = ConversationDatabase(database_file)
    restored = restored_database.get_conversation(pinned["id"])
    page = restored_database.list_conversations()

    assert updated["pinned"] is True
    assert restored["pinned"] is True
    assert restored["updated_at"] == original_updated_at
    assert restored["messages"][0]["content"] == "Keep this message"
    assert [item["id"] for item in page["data"][:2]] == [pinned["id"], recent["id"]]

    unpinned = restored_database.set_pinned(pinned["id"], False)
    assert unpinned["pinned"] is False


def test_existing_schema_migrates_to_unpinned_conversations_and_request_links(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    database = ConversationDatabase(database_file)
    conversation = database.create_conversation("Existing chat")
    user = database.append_message(
        conversation["id"], "user", "Existing prompt"
    )
    database.link_message_to_request(conversation["id"], user["id"], 17)

    with sqlite3.connect(database_file) as connection:
        connection.execute("DROP TABLE message_requests")
        connection.execute("ALTER TABLE conversations DROP COLUMN pinned")
        connection.execute("ALTER TABLE messages DROP COLUMN generation_metadata_json")
        connection.execute("DROP TABLE conversation_backups")
        connection.execute("ALTER TABLE messages DROP COLUMN is_backup")
        connection.execute("ALTER TABLE messages DROP COLUMN retry_context_json")
        connection.execute("PRAGMA user_version = 4")

    migrated = ConversationDatabase(database_file)
    restored = migrated.get_conversation(conversation["id"])

    assert restored["pinned"] is False
    assert migrated.get_message_by_request(17)["id"] == user["id"]
    assert restored["messages"][0]["generation_metadata"] is None
    with sqlite3.connect(database_file) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == migrated.SCHEMA_VERSION


def test_schema_v11_migration_preserves_existing_conversation_backups(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    database = ConversationDatabase(database_file)
    conversation = database.create_conversation("Existing backup")
    with sqlite3.connect(database_file) as connection:
        connection.execute(
            """
            INSERT INTO conversation_backups(
                conversation_id, marker_message_id, start_position,
                position_offset, created_at
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (conversation["id"], "marker-message", 2, 3, 123.0),
        )
        # Schema 9 already has backups; schema 10 adds retry context and schema 11 adds Tool events.
        connection.execute("ALTER TABLE messages DROP COLUMN retry_context_json")
        connection.execute("PRAGMA user_version = 9")

    migrated = ConversationDatabase(database_file)
    with sqlite3.connect(database_file) as connection:
        backup = connection.execute(
            "SELECT conversation_id, marker_message_id, start_position, "
            "position_offset, created_at FROM conversation_backups"
        ).fetchone()
        version = connection.execute("PRAGMA user_version").fetchone()[0]

    assert backup == (conversation["id"], "marker-message", 2, 3, 123.0)
    assert version == migrated.SCHEMA_VERSION
    assert migrated.get_conversation(conversation["id"])["title"] == "Existing backup"


def test_schema_v14_migration_keeps_message_summaries_and_drops_tool_result_storage(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    database = ConversationDatabase(database_file)
    conversation = database.create_conversation("Message summaries")

    with sqlite3.connect(database_file) as connection:
        connection.execute("DROP TABLE conversation_message_summaries")
        connection.execute("PRAGMA user_version = 14")

    migrated = ConversationDatabase(database_file)
    with sqlite3.connect(database_file) as connection:
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        tables = {
            row[0]
            for row in connection.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
        }

    assert version == migrated.SCHEMA_VERSION == 18
    assert "conversation_message_summaries" in tables
    assert "conversation_tool_result_summaries" not in tables
    assert migrated.get_conversation(conversation["id"])["title"] == "Message summaries"

    # Reopening an already migrated database leaves the new table available.
    reopened = ConversationDatabase(database_file)
    with sqlite3.connect(database_file) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == reopened.SCHEMA_VERSION
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type = 'table' "
            "AND name = 'conversation_message_summaries'"
        ).fetchone() is not None


def test_set_pinned_rejects_invalid_values_and_missing_conversations(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()

    with pytest.raises(TypeError, match="boolean"):
        database.set_pinned(conversation["id"], "true")
    with pytest.raises(ConversationNotFoundError):
        database.set_pinned("missing", True)


def test_deleting_conversation_cascades_to_messages(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    database = ConversationDatabase(database_file)
    conversation = database.create_conversation()
    database.append_message(conversation["id"], "user", "Will be deleted")

    assert database.delete_conversation(conversation["id"]) is True
    assert database.delete_conversation(conversation["id"]) is False
    with pytest.raises(ConversationNotFoundError):
        ConversationDatabase(database_file).get_conversation(conversation["id"])


def test_missing_conversation_and_message_links_raise_not_found(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")

    with pytest.raises(ConversationNotFoundError):
        database.get_conversation("missing")
    with pytest.raises(ConversationNotFoundError):
        database.update_title("missing", "Title")
    with pytest.raises(ConversationNotFoundError):
        database.append_message("missing", "user", "Prompt")
    with pytest.raises(ConversationNotFoundError):
        database.link_message_to_request("missing", "missing", 1)


@pytest.mark.parametrize(
    ("role", "content"),
    [
        ("tool", "Not supported"),
        ("user", object()),
        ("user", {"value": float("nan")}),
    ],
)
def test_invalid_message_role_or_content_is_rejected(
    tmp_path: Path, role, content
):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()

    with pytest.raises((TypeError, ValueError)):
        database.append_message(conversation["id"], role, content)


@pytest.mark.parametrize(
    "content",
    [
        [{"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}],
        [{"type": "image_attachment", "base64": "AAAA"}],
        [{"type": "image", "path": "/tmp/vramd/request-1/image.upload"}],
        [{"type": "image_url", "url": "https://example.invalid/image.png"}],
    ],
)
def test_ephemeral_image_payloads_and_paths_are_not_persisted(
    tmp_path: Path, content
):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()

    with pytest.raises(ValueError, match="(Inline image payloads|Image data URLs|managed attachments)"):
        database.append_message(conversation["id"], "user", content)


def test_invalid_titles_and_pagination_are_rejected(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()

    with pytest.raises(ValueError):
        database.create_conversation(" " * 2)
    with pytest.raises(ValueError):
        database.update_title(conversation["id"], "x" * 201)
    with pytest.raises(ValueError):
        database.list_conversations(limit=0)
    with pytest.raises(ValueError):
        database.list_conversations(offset=-1)


def test_newer_unknown_schema_is_not_opened_for_writes(tmp_path: Path):
    database_file = tmp_path / "conversations.sqlite3"
    with sqlite3.connect(database_file) as connection:
        connection.execute("PRAGMA user_version = 999")

    with pytest.raises(ConversationDatabaseError, match="newer than this application"):
        ConversationDatabase(database_file)

    with sqlite3.connect(database_file) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 999


def test_default_database_path_is_in_application_data_directory(monkeypatch):
    monkeypatch.delenv("VRAMD_CONVERSATION_DATABASE_FILE", raising=False)
    config = VRAMdConfig()
    loaded = load_config(DEFAULT_CONFIG)

    expected = Path.home() / ".local/share/vramd/conversations.sqlite3"
    assert config.conversation_database_file == expected
    assert loaded.conversation_database_file == expected


def test_manager_owns_database_lazily_without_touching_gpu(tmp_path: Path):
    from vramd.core.manager import VRAMdManager

    database_file = tmp_path / "state" / "conversations.sqlite3"
    config = VRAMdConfig(
        model_directory=tmp_path / "models",
        registry_file=tmp_path / "state" / "models.json",
        conversation_database_file=database_file,
        log_directory=tmp_path / "logs",
        gpu_enabled=False,
    )
    manager = VRAMdManager(config)

    assert not database_file.exists()
    store = manager.conversation_database

    assert store.database_file == database_file
    assert database_file.is_file()


def test_message_submission_claim_is_exclusive_and_can_be_linked(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Claim test")
    message = database.append_message(
        conversation["id"],
        "user",
        "Run once",
        client_message_id="client-claim-1",
    )

    first = database.claim_message_for_request(
        conversation["id"], message["id"], "pending:first"
    )
    second = database.claim_message_for_request(
        conversation["id"], message["id"], "pending:second"
    )

    assert first is not None
    assert first["request_id"] == "pending:first"
    assert second is None

    linked = database.link_message_to_request(
        conversation["id"],
        message["id"],
        42,
        expected_request_id="pending:first",
    )
    assert linked["request_id"] == "42"
    assert database.get_message_by_request(42)["id"] == message["id"]


def test_message_submission_claim_cannot_overwrite_another_request(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Claim test")
    message = database.append_message(
        conversation["id"],
        "user",
        "Run once",
        client_message_id="client-claim-2",
    )
    database.claim_message_for_request(
        conversation["id"], message["id"], "pending:first"
    )

    with pytest.raises(ConversationNotFoundError, match="claim is no longer active"):
        database.link_message_to_request(
            conversation["id"],
            message["id"],
            99,
            expected_request_id="pending:second",
        )
    assert database.get_conversation(conversation["id"])["messages"][0]["request_id"] == "pending:first"


def test_link_message_to_request_preserves_missing_message_error(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()

    with pytest.raises(ConversationNotFoundError, match="message not found"):
        database.link_message_to_request(conversation["id"], "missing", 123)


def test_assistant_responses_are_inserted_after_their_own_user_turn(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Queued turns")
    first = database.append_message(conversation["id"], "user", "First prompt")
    database.link_message_to_request(conversation["id"], first["id"], 101)
    second = database.append_message(conversation["id"], "user", "Second prompt")
    database.link_message_to_request(conversation["id"], second["id"], 102)

    database.append_assistant_response(
        conversation["id"], "First answer", request_id=101
    )
    database.append_assistant_response(
        conversation["id"], "Second answer", request_id=102
    )

    messages = database.get_conversation(conversation["id"])["messages"]
    assert [(item["role"], item["content"]) for item in messages] == [
        ("user", "First prompt"),
        ("assistant", "First answer"),
        ("user", "Second prompt"),
        ("assistant", "Second answer"),
    ]
    assert [item["position"] for item in messages] == [0, 1, 2, 3]


def test_queued_turn_context_includes_completed_answers_and_skips_pending_turns(
    tmp_path: Path,
):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Queued context")
    first = database.append_message(
        conversation["id"], "user", "First prompt", client_message_id="client-first"
    )
    database.link_message_to_request(conversation["id"], first["id"], 101)
    pending = database.append_message(
        conversation["id"], "user", "Pending prompt", client_message_id="client-pending"
    )
    database.link_message_to_request(conversation["id"], pending["id"], 102)
    current = database.append_message(
        conversation["id"], "user", "Current prompt", client_message_id="client-current"
    )
    database.link_message_to_request(conversation["id"], current["id"], 103)
    database.append_assistant_response(
        conversation["id"], "First answer", request_id=101
    )

    context = database.get_context_messages_for_turn(
        conversation["id"],
        ["client-first", "client-pending", "client-current"],
        "client-current",
    )

    assert [(item["role"], item["content"]) for item in context] == [
        ("user", "First prompt"),
        ("assistant", "First answer"),
        ("user", "Current prompt"),
    ]


def test_context_source_snapshot_keeps_raw_rows_and_selected_inference_rows_together(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "context-source-snapshot.sqlite3")
    conversation = database.create_conversation("Context source snapshot")
    first = database.append_message(
        conversation["id"], "user", "First prompt", client_message_id="snapshot-first"
    )
    database.link_message_to_request(conversation["id"], first["id"], 701)
    partial = database.append_assistant_response(
        conversation["id"],
        {
            "status": "failed",
            "error": "temporary failure",
            "partial_text": "Partial answer",
        },
        request_id=701,
        tool_protocol=[
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [{
                    "id": "call-701",
                    "type": "function",
                    "function": {
                        "name": "echo",
                        "arguments": "{}",
                    },
                }],
            },
            {"role": "tool", "tool_call_id": "call-701", "content": "result"},
        ],
    )
    pending = database.append_message(
        conversation["id"], "user", "Pending prompt", client_message_id="snapshot-pending"
    )
    current = database.append_message(
        conversation["id"], "user", "Current prompt", client_message_id="snapshot-current"
    )

    snapshot = database.get_context_source_snapshot(conversation["id"])
    selected = database.select_context_messages_from_snapshot(
        snapshot,
        ["snapshot-first", "snapshot-pending", "snapshot-current"],
        "snapshot-current",
    )

    assert [message["id"] for message in snapshot["all_messages"]] == [
        first["id"], partial["id"], pending["id"], current["id"]
    ]
    assert [message["id"] for message in selected["selected_messages"]] == [
        first["id"], partial["id"], current["id"]
    ]
    assert selected["selected_messages"][1]["content"] == "Partial answer"
    assert selected["source_messages"][1]["content"] == {
        "status": "failed",
        "error": "temporary failure",
        "partial_text": "Partial answer",
    }
    assert selected["source_messages"][1]["tool_protocol"] == partial["tool_protocol"]
    assert selected["source_messages"][-1]["id"] == current["id"]
    assert snapshot["linked_requests_by_message"][first["id"]] == {"701"}


def test_tool_protocol_is_restored_with_its_completed_assistant_turn(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "tool-protocol.sqlite3")
    conversation = database.create_conversation("Tool protocol history")
    first = database.append_message(
        conversation["id"], "user", "Call Echo", client_message_id="tool-first"
    )
    database.link_message_to_request(conversation["id"], first["id"], 71)
    protocol = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "call-71",
                "type": "function",
                "function": {
                    "name": "tool_ephemeral_name",
                    "arguments": '{"message":"hello"}',
                },
            }],
        },
        {
            "role": "tool",
            "tool_call_id": "call-71",
            "content": '{"message":"hello"}',
        },
    ]
    database.append_assistant_response(
        conversation["id"],
        "Echo returned hello.",
        request_id=71,
        tool_protocol=protocol,
    )
    current = database.append_message(
        conversation["id"], "user", "Call Echo again", client_message_id="tool-current"
    )

    context = database.get_context_messages_for_turn(
        conversation["id"],
        ["tool-first", "tool-current"],
        "tool-current",
    )

    assert [item["role"] for item in context] == ["user", "assistant", "user"]
    assert context[1]["tool_protocol"] == protocol
    assert context[1]["content"] == "Echo returned hello."
    assert context[-1]["id"] == current["id"]
    restored = ConversationDatabase(
        tmp_path / "tool-protocol.sqlite3"
    ).get_conversation(conversation["id"])
    assert restored["messages"][1]["tool_protocol"] == protocol


def test_queued_turn_context_rejects_ids_outside_conversation_order(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Queued context")
    first = database.append_message(
        conversation["id"], "user", "First prompt", client_message_id="client-first"
    )
    current = database.append_message(
        conversation["id"], "user", "Current prompt", client_message_id="client-current"
    )

    with pytest.raises(ValueError, match="conversation order"):
        database.get_context_messages_for_turn(
            conversation["id"],
            ["client-current", "client-first"],
            "client-first",
        )



def test_retry_inputs_survive_database_reopen(tmp_path):
    database_path = tmp_path / "retry-inputs.sqlite3"
    database = ConversationDatabase(database_path)
    conversation = database.create_conversation("Durable retry inputs")
    context = {
        "client_message_ids": ["client-first", "client-current"],
        "image_context_attachment_ids": ["a" * 32],
    }
    options = {
        "model": "qwen-test",
        "max_tokens": 777,
        "temperature": 0.4,
        "top_p": 0.85,
        "thinking": True,
        "reasoning_budget_tokens": 192,
        "stop": ["END"],
        "timeout": 42.5,
        "force": True,
    }
    saved = database.append_message(
        conversation["id"],
        "user",
        "Original prompt",
        client_message_id="client-current",
        generation_options=options,
        retry_context=context,
    )

    reopened = ConversationDatabase(database_path)
    restored = reopened.get_conversation(conversation["id"])["messages"][0]

    assert reopened.SCHEMA_VERSION == 18
    assert saved["retry_context"] == context
    assert restored["retry_context"] == context
    assert restored["generation_options"] == options


def test_retry_context_is_restricted_to_valid_user_turn_metadata(tmp_path):
    database = ConversationDatabase(tmp_path / "retry-context-validation.sqlite3")
    conversation = database.create_conversation("Retry context validation")

    with pytest.raises(ValueError, match="valid attachment IDs"):
        database.append_message(
            conversation["id"],
            "user",
            "Prompt",
            retry_context={
                "client_message_ids": ["client-current"],
                "image_context_attachment_ids": ["not-an-attachment-id"],
            },
        )

    with pytest.raises(ValueError, match="only on user messages"):
        database.append_message(
            conversation["id"],
            "assistant",
            "Answer",
            retry_context={
                "client_message_ids": ["client-current"],
                "image_context_attachment_ids": None,
            },
        )


def _summary_coverage(database, conversation_id, message_count, dependencies=None):
    snapshot = database.get_context_source_snapshot(conversation_id)
    selected = snapshot["all_messages"][:message_count]
    manifest = build_context_source_snapshot(
        selected + [snapshot["all_messages"][-1]],
        dependencies or [],
        current_client_message_id=snapshot["all_messages"][-1]["client_message_id"],
    )
    manifest["messages"] = manifest["messages"][:-1]
    return manifest


def test_build_context_summary_source_manifest_partitions_historical_dependencies(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    historical_image_id = "a" * 32
    current_image_id = "b" * 32
    database.create_attachment(
        attachment_id=historical_image_id,
        conversation_id=conversation["id"],
        storage_key="aa/" + historical_image_id + ".bin",
        mime_type="image/png",
        size_bytes=64,
        sha256="c" * 64,
    )
    database.create_attachment(
        attachment_id=current_image_id,
        conversation_id=conversation["id"],
        storage_key="bb/" + current_image_id + ".bin",
        mime_type="image/jpeg",
        size_bytes=96,
        sha256="d" * 64,
    )
    document_text = "Canonical document snapshot."
    document_data = document_text.encode("utf-8")
    document_id = "e" * 32
    document_digest = hashlib.sha256(document_data).hexdigest()
    database.append_message(
        conversation["id"],
        "user",
        [
            {"type": "text", "text": "Historical material"},
            {
                "type": "image_attachment",
                "attachment_id": historical_image_id,
                "mime_type": "image/png",
                "size_bytes": 64,
                "sha256": "c" * 64,
            },
            {
                "type": "library_document",
                "library_file_id": document_id,
                "filename": "notes.txt",
                "mime_type": "text/plain",
                "size_bytes": len(document_data),
                "sha256": document_digest,
                "content_text": document_text,
            },
        ],
        client_message_id="user-historical",
    )
    database.append_message(
        conversation["id"], "assistant", "Historical answer",
        client_message_id="assistant-user-historical",
    )
    database.append_message(
        conversation["id"],
        "user",
        [{
            "type": "image_attachment",
            "attachment_id": current_image_id,
            "mime_type": "image/jpeg",
            "size_bytes": 96,
            "sha256": "d" * 64,
        }],
        client_message_id="user-current",
    )
    snapshot = database.get_context_source_snapshot(conversation["id"])
    request_manifest = build_context_source_snapshot(
        snapshot["all_messages"],
        [],
        current_client_message_id="user-current",
    )

    historical = database.build_context_summary_source_manifest(
        conversation["id"],
        request_manifest,
        expected_timeline_generation=snapshot["timeline_generation"],
    )

    assert historical is not None
    assert len(historical["messages"]) == 2
    assert all(
        entry["selection_kind"] == "eligible_historical_turn_member"
        for entry in historical["messages"]
    )
    assert {
        (item["kind"], item["source_id"])
        for item in historical["dependencies"]
    } == {
        ("image_attachment", historical_image_id),
        ("library_document", document_id),
    }
    assert current_image_id not in {
        item["source_id"] for item in historical["dependencies"]
    }



def test_build_context_summary_source_manifest_preserves_configured_recent_turns(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    for index in range(3):
        database.append_message(
            conversation["id"], "user", f"Prompt {index}",
            client_message_id=f"user-{index}",
        )
        database.append_message(
            conversation["id"], "assistant", f"Answer {index}",
            client_message_id=f"assistant-user-{index}",
        )
    database.append_message(
        conversation["id"], "user", "Current",
        client_message_id="user-current",
    )
    snapshot = database.get_context_source_snapshot(conversation["id"])
    request_manifest = build_context_source_snapshot(
        snapshot["all_messages"],
        [],
        current_client_message_id="user-current",
    )

    historical = database.build_context_summary_source_manifest(
        conversation["id"],
        request_manifest,
        expected_timeline_generation=snapshot["timeline_generation"],
        protected_recent_turns=1,
    )

    assert historical is not None
    assert [entry["message_id"] for entry in historical["messages"]] == [
        snapshot["all_messages"][0]["id"],
        snapshot["all_messages"][1]["id"],
        snapshot["all_messages"][2]["id"],
        snapshot["all_messages"][3]["id"],
    ]



def test_build_context_summary_source_manifest_stops_at_first_history_gap(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    for index in range(3):
        database.append_message(
            conversation["id"], "user", f"Prompt {index}",
            client_message_id=f"user-{index}",
        )
        database.append_message(
            conversation["id"], "assistant", f"Answer {index}",
            client_message_id=f"assistant-user-{index}",
        )
    database.append_message(
        conversation["id"], "user", "Current",
        client_message_id="user-current",
    )
    messages = database.get_context_source_snapshot(conversation["id"])["all_messages"]
    request_manifest = build_context_source_snapshot(
        [*messages[:2], *messages[4:6], messages[-1]],
        [],
        current_client_message_id="user-current",
    )

    historical = database.build_context_summary_source_manifest(
        conversation["id"],
        request_manifest,
        expected_timeline_generation=0,
    )

    assert historical is not None
    assert [entry["message_id"] for entry in historical["messages"]] == [
        messages[0]["id"], messages[1]["id"]
    ]
    assert database.build_context_summary_source_manifest(
        conversation["id"],
        request_manifest,
        expected_timeline_generation=1,
    ) is None


def test_context_summary_persistence_verifies_coverage_and_round_trips(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    database.append_message(
        conversation["id"], "user", "First prompt", client_message_id="user-1"
    )
    database.append_message(conversation["id"], "assistant", "First answer", client_message_id="assistant-user-1")
    database.append_message(
        conversation["id"], "user", "Current prompt", client_message_id="user-current"
    )
    manifest = _summary_coverage(database, conversation["id"], 2)

    assert database.publish_context_summary(
        conversation["id"],
        {"summary": "First turn", "key_facts": ["fact"]},
        manifest,
        expected_timeline_generation=0,
    )
    saved = database.get_context_summary(
        conversation["id"], expected_timeline_generation=0
    )
    assert saved is not None
    assert saved["artifact"]["summary"] == "First turn"
    assert saved["source_manifest"] == manifest
    assert saved["coverage_message_count"] == 2

    # Appending a later turn does not invalidate a summary of an unchanged
    # earlier contiguous coverage segment.
    database.append_message(conversation["id"], "assistant", "Current answer")
    assert database.get_context_summary(conversation["id"]) is not None


def test_context_summary_rejects_incomplete_or_changed_source_coverage(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    user = database.append_message(
        conversation["id"], "user", "Prompt", client_message_id="user-1"
    )
    database.append_message(conversation["id"], "assistant", "Answer", client_message_id="assistant-user-1")
    current = database.append_message(
        conversation["id"], "user", "Current", client_message_id="user-current"
    )
    manifest = _summary_coverage(database, conversation["id"], 2)
    incomplete = {**manifest, "messages": manifest["messages"][:1]}

    assert not database.publish_context_summary(
        conversation["id"], {"summary": "bad"}, incomplete,
        expected_timeline_generation=0,
    )
    assert database.publish_context_summary(
        conversation["id"], {"summary": "valid"}, manifest,
        expected_timeline_generation=0,
    )

    with sqlite3.connect(database.database_file) as connection:
        connection.execute(
            "UPDATE messages SET content_json = ? WHERE id = ?",
            ('"Edited prompt"', user["id"]),
        )
    assert database.get_context_summary(conversation["id"]) is None


def test_newer_summary_coverage_cannot_be_overwritten_by_older_writer(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    database.append_message(
        conversation["id"], "user", "First", client_message_id="user-1"
    )
    database.append_message(conversation["id"], "assistant", "First answer", client_message_id="assistant-user-1")
    database.append_message(
        conversation["id"], "user", "Second", client_message_id="user-2"
    )
    database.append_message(conversation["id"], "assistant", "Second answer", client_message_id="assistant-user-2")
    database.append_message(
        conversation["id"], "user", "Current", client_message_id="user-current"
    )
    older = _summary_coverage(database, conversation["id"], 2)
    newer = _summary_coverage(database, conversation["id"], 4)

    assert database.publish_context_summary(
        conversation["id"], {"summary": "newer"}, newer,
        expected_timeline_generation=0,
    )
    assert not database.publish_context_summary(
        conversation["id"], {"summary": "older"}, older,
        expected_timeline_generation=0,
    )
    assert database.get_context_summary(conversation["id"])["artifact"]["summary"] == "newer"


def test_backup_and_restore_advance_timeline_generation_and_invalidate_summary(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    user = database.append_message(
        conversation["id"], "user", "Original", client_message_id="user-1"
    )
    database.append_message(conversation["id"], "assistant", "Original answer", client_message_id="assistant-user-1")
    database.append_message(
        conversation["id"], "user", "Current", client_message_id="user-current"
    )
    manifest = _summary_coverage(database, conversation["id"], 2)
    assert database.publish_context_summary(
        conversation["id"], {"summary": "old"}, manifest,
        expected_timeline_generation=0,
    )

    database.edit_message_in_conversation(
        conversation["id"], user["id"], "Edited", preserve_following_as_backup=True
    )
    after_edit = database.get_context_source_snapshot(conversation["id"])
    assert after_edit["timeline_generation"] == 1
    assert database.get_context_summary(conversation["id"]) is None
    assert not database.publish_context_summary(
        conversation["id"], {"summary": "stale"}, manifest,
        expected_timeline_generation=0,
    )

    database.restore_conversation_backup(conversation["id"])
    after_restore = database.get_context_source_snapshot(conversation["id"])
    assert after_restore["timeline_generation"] == 2
    assert database.get_context_summary(conversation["id"]) is None


def test_context_summary_verifies_managed_image_dependency_revision(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    attachment_id = "a" * 32
    database.create_attachment(
        attachment_id=attachment_id,
        conversation_id=conversation["id"],
        storage_key="aa/" + attachment_id + ".bin",
        mime_type="image/png",
        size_bytes=64,
        sha256="b" * 64,
    )
    database.append_message(
        conversation["id"],
        "user",
        [
            {"type": "text", "text": "Describe this"},
            {
                "type": "image_attachment",
                "attachment_id": attachment_id,
                "mime_type": "image/png",
                "size_bytes": 64,
                "sha256": "b" * 64,
            },
        ],
        client_message_id="user-image",
    )
    database.append_message(conversation["id"], "assistant", "A description", client_message_id="assistant-user-image")
    database.append_message(
        conversation["id"], "user", "Next", client_message_id="user-current"
    )
    dependency = {
        "kind": "image_attachment",
        "source_id": attachment_id,
        "sha256": "b" * 64,
        "size_bytes": 64,
        "mime_type": "image/png",
    }
    manifest = _summary_coverage(
        database, conversation["id"], 2, dependencies=[dependency]
    )

    assert database.publish_context_summary(
        conversation["id"], {"summary": "Image described"}, manifest,
        expected_timeline_generation=0,
    )
    with sqlite3.connect(database.database_file) as connection:
        connection.execute(
            "UPDATE attachments SET sha256 = ? WHERE id = ?",
            ("c" * 64, attachment_id),
        )
    assert database.get_context_summary(conversation["id"]) is None


def test_context_summary_rejects_non_contiguous_coverage(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    database.append_message(
        conversation["id"], "user", "First", client_message_id="user-1"
    )
    database.append_message(
        conversation["id"], "assistant", "First answer",
        client_message_id="assistant-user-1",
    )
    database.append_message(
        conversation["id"], "user", "Skipped turn", client_message_id="user-2"
    )
    database.append_message(
        conversation["id"], "assistant", "Skipped answer",
        client_message_id="assistant-user-2",
    )
    database.append_message(
        conversation["id"], "user", "Later", client_message_id="user-3"
    )
    database.append_message(
        conversation["id"], "assistant", "Later answer",
        client_message_id="assistant-user-3",
    )
    database.append_message(
        conversation["id"], "user", "Current", client_message_id="user-current"
    )
    messages = database.get_context_source_snapshot(
        conversation["id"]
    )["all_messages"]
    manifest = build_context_source_snapshot(
        [*messages[:2], *messages[4:6], messages[-1]],
        [],
        current_client_message_id="user-current",
    )
    manifest["messages"] = manifest["messages"][:-1]

    assert not database.publish_context_summary(
        conversation["id"],
        {"summary": "Must not bridge skipped history"},
        manifest,
        expected_timeline_generation=0,
    )


def test_context_summary_verifies_library_document_snapshot_dependency(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    document_text = "Canonical saved document text."
    document_data = document_text.encode("utf-8")
    document_id = "d" * 32
    document_digest = hashlib.sha256(document_data).hexdigest()
    database.append_message(
        conversation["id"],
        "user",
        [
            {"type": "text", "text": "Review this document"},
            {
                "type": "library_document",
                "library_file_id": document_id,
                "filename": "notes.txt",
                "mime_type": "text/plain",
                "size_bytes": len(document_data),
                "sha256": document_digest,
                "content_text": document_text,
            },
        ],
        client_message_id="user-document",
    )
    database.append_message(
        conversation["id"], "assistant", "Reviewed",
        client_message_id="assistant-user-document",
    )
    database.append_message(
        conversation["id"], "user", "Next", client_message_id="user-next"
    )
    dependency = {
        "kind": "library_document",
        "source_id": document_id,
        "sha256": document_digest,
        "size_bytes": len(document_data),
        "mime_type": "text/plain",
        "materialized_text_sha256": document_digest,
        "materialized_text_size_bytes": len(document_data),
    }
    manifest = _summary_coverage(
        database, conversation["id"], 2, dependencies=[dependency]
    )
    mismatched = {
        **manifest,
        "dependencies": [{
            **dependency,
            "materialized_text_sha256": "e" * 64,
        }],
    }

    assert not database.publish_context_summary(
        conversation["id"], {"summary": "Invalid dependency"},
        mismatched, expected_timeline_generation=0,
    )
    assert database.publish_context_summary(
        conversation["id"], {"summary": "Verified dependency"},
        manifest, expected_timeline_generation=0,
    )



def test_manual_summary_generation_can_explicitly_replace_same_coverage(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    database.append_message(
        conversation["id"], "user", "First prompt", client_message_id="user-1"
    )
    database.append_message(
        conversation["id"], "assistant", "First answer",
        client_message_id="assistant-user-1",
    )
    database.append_message(
        conversation["id"], "user", "Current prompt",
        client_message_id="user-current",
    )
    manifest = _summary_coverage(database, conversation["id"], 2)

    assert database.publish_context_summary(
        conversation["id"],
        {"summary": "Automatic summary"},
        manifest,
        expected_timeline_generation=0,
    )
    assert not database.publish_context_summary(
        conversation["id"],
        {"summary": "Unrequested replacement"},
        manifest,
        expected_timeline_generation=0,
    )
    assert database.publish_context_summary(
        conversation["id"],
        {"summary": "Explicitly regenerated summary"},
        manifest,
        expected_timeline_generation=0,
        allow_replace_same_coverage=True,
    )
    assert database.get_context_summary(conversation["id"])["artifact"]["summary"] == (
        "Explicitly regenerated summary"
    )



def test_canonical_history_summary_source_is_independent_of_inference_selection(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Unfiltered history")
    database.append_message(conversation["id"], "system", "Persisted system context")
    database.append_message(
        conversation["id"], "user", "Question without a paired answer",
        client_message_id="client-unanswered",
    )
    protocol = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "call-1",
                "type": "function",
                "function": {"name": "lookup", "arguments": "{}"},
            }],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": "tool result payload"},
    ]
    database.append_message(
        conversation["id"],
        "assistant",
        {"status": "failed", "partial_text": "Partial output"},
        tool_protocol=protocol,
    )
    database.append_message(conversation["id"], "developer", {"note": "later persisted row"})

    with sqlite3.connect(database.database_file) as connection:
        connection.execute(
            "UPDATE messages SET position = 8 WHERE conversation_id = ? AND role = 'assistant'",
            (conversation["id"],),
        )
        connection.execute(
            "UPDATE messages SET position = 13 WHERE conversation_id = ? AND role = 'developer'",
            (conversation["id"],),
        )

    snapshot = database.get_context_source_snapshot(conversation["id"])
    manifest = database.build_canonical_history_summary_source(
        conversation["id"],
        snapshot,
        expected_timeline_generation=snapshot["timeline_generation"],
    )

    assert manifest is not None
    assert [entry["position"] for entry in manifest["messages"]] == [0, 1, 8, 13]
    assert [entry["role"] for entry in manifest["messages"]] == [
        "system", "user", "assistant", "developer"
    ]
    assert manifest["messages"][2]["turn_outcome"] == "failed"
    assert all("selection_kind" not in entry for entry in manifest["messages"])
    assert snapshot["all_messages"][2]["tool_protocol"] == protocol


def test_canonical_summary_manifest_grows_by_complete_oldest_user_groups(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Progressive canonical coverage")
    database.append_message(conversation["id"], "system", "Persisted system context")
    database.append_message(
        conversation["id"], "user", "First historical request",
        client_message_id="client-first",
    )
    database.append_message(
        conversation["id"], "assistant",
        {"status": "failed", "partial_text": "Interrupted first answer"},
        tool_protocol=[{
            "role": "assistant", "content": None,
            "tool_calls": [{
                "id": "call-first", "type": "function",
                "function": {"name": "lookup", "arguments": "{}"},
            }],
        }],
    )
    database.append_message(
        conversation["id"], "user", "Second historical request",
        client_message_id="client-second",
    )
    database.append_message(conversation["id"], "developer", "Second-group detail")
    database.append_message(
        conversation["id"], "user", "Current request",
        client_message_id="client-current",
    )

    snapshot = database.get_context_source_snapshot(conversation["id"])
    canonical = database.build_canonical_history_summary_source(
        conversation["id"],
        snapshot,
        expected_timeline_generation=snapshot["timeline_generation"],
    )
    assert canonical is not None

    first_group = database.build_canonical_history_summary_manifest(
        conversation["id"],
        canonical,
        current_client_message_id="client-current",
        expected_timeline_generation=snapshot["timeline_generation"],
        user_group_count=1,
    )
    second_group = database.build_canonical_history_summary_manifest(
        conversation["id"],
        canonical,
        current_client_message_id="client-current",
        expected_timeline_generation=snapshot["timeline_generation"],
        user_group_count=2,
    )
    maximum = database.build_canonical_history_summary_manifest(
        conversation["id"],
        canonical,
        current_client_message_id="client-current",
        expected_timeline_generation=snapshot["timeline_generation"],
    )

    assert first_group is not None and second_group is not None and maximum is not None
    assert [entry["role"] for entry in first_group["messages"]] == [
        "system", "user", "assistant",
    ]
    assert first_group["messages"][-1]["turn_outcome"] == "failed"
    assert [entry["role"] for entry in second_group["messages"]] == [
        "system", "user", "assistant", "user", "developer",
    ]
    assert second_group["messages"] == maximum["messages"][:5]
    assert second_group["messages"][:len(first_group["messages"])] == first_group["messages"]


def test_canonical_history_summary_source_rejects_stale_snapshot(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Changing history")
    database.append_message(
        conversation["id"], "user", "Original", client_message_id="client-1"
    )
    snapshot = database.get_context_source_snapshot(conversation["id"])
    database.append_message(conversation["id"], "assistant", "New row")

    assert database.build_canonical_history_summary_source(
        conversation["id"],
        snapshot,
        expected_timeline_generation=snapshot["timeline_generation"],
    ) is None


def test_canonical_history_summary_manifest_preserves_unpaired_failed_and_gapped_rows(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Unfiltered summary range")
    database.append_message(conversation["id"], "system", "Persisted system context")
    database.append_message(
        conversation["id"], "user", "Question without a paired answer",
        client_message_id="client-unanswered",
    )
    protocol = [
        {
            "role": "assistant",
            "content": None,
            "tool_calls": [{
                "id": "call-1",
                "type": "function",
                "function": {"name": "lookup", "arguments": "{}"},
            }],
        },
        {"role": "tool", "tool_call_id": "call-1", "content": "tool result payload"},
    ]
    database.append_message(
        conversation["id"],
        "assistant",
        {"status": "failed", "partial_text": "Partial output"},
        tool_protocol=protocol,
    )
    database.append_message(conversation["id"], "developer", {"note": "later persisted row"})
    database.append_message(
        conversation["id"], "user", "Current request",
        client_message_id="client-current",
    )

    with sqlite3.connect(database.database_file) as connection:
        connection.execute(
            "UPDATE messages SET position = 8 WHERE conversation_id = ? AND role = 'assistant'",
            (conversation["id"],),
        )
        connection.execute(
            "UPDATE messages SET position = 13 WHERE conversation_id = ? AND role = 'developer'",
            (conversation["id"],),
        )
        connection.execute(
            "UPDATE messages SET position = 14 WHERE conversation_id = ? AND client_message_id = 'client-current'",
            (conversation["id"],),
        )

    snapshot = database.get_context_source_snapshot(conversation["id"])
    canonical = database.build_canonical_history_summary_source(
        conversation["id"],
        snapshot,
        expected_timeline_generation=snapshot["timeline_generation"],
    )
    assert canonical is not None

    summary_manifest = database.build_canonical_history_summary_manifest(
        conversation["id"],
        canonical,
        current_client_message_id="client-current",
        expected_timeline_generation=snapshot["timeline_generation"],
    )

    assert summary_manifest is not None
    assert [entry["position"] for entry in summary_manifest["messages"]] == [0, 1, 8, 13]
    assert [entry["role"] for entry in summary_manifest["messages"]] == [
        "system", "user", "assistant", "developer"
    ]
    assert summary_manifest["messages"][2]["turn_outcome"] == "failed"
    assert all("selection_kind" not in entry for entry in summary_manifest["messages"])
    assert database.publish_context_summary(
        conversation["id"],
        {"summary": "All canonical source rows were retained."},
        summary_manifest,
        expected_timeline_generation=snapshot["timeline_generation"],
    )
    saved = database.get_context_summary(
        conversation["id"],
        expected_timeline_generation=snapshot["timeline_generation"],
    )
    assert saved is not None
    assert saved["source_manifest"] == summary_manifest
    assert saved["coverage_message_count"] == 4
    assert saved["coverage_end_position"] == 13




def _canonical_history_summary_manifest_for_test(
    database: ConversationDatabase,
    conversation_id: str,
    current_client_message_id: str,
) -> dict:
    snapshot = database.get_context_source_snapshot(conversation_id)
    canonical = database.build_canonical_history_summary_source(
        conversation_id,
        snapshot,
        expected_timeline_generation=snapshot["timeline_generation"],
    )
    assert canonical is not None
    manifest = database.build_canonical_history_summary_manifest(
        conversation_id,
        canonical,
        current_client_message_id=current_client_message_id,
        expected_timeline_generation=snapshot["timeline_generation"],
    )
    assert manifest is not None
    return manifest


def test_canonical_summary_revalidates_image_dependency_on_publish_and_load(
    tmp_path: Path,
):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    attachment_id = "a" * 32
    database.create_attachment(
        attachment_id=attachment_id,
        conversation_id=conversation["id"],
        storage_key="aa/" + attachment_id + ".bin",
        mime_type="image/png",
        size_bytes=64,
        sha256="b" * 64,
    )
    database.append_message(
        conversation["id"],
        "user",
        [
            {"type": "text", "text": "Describe this image"},
            {
                "type": "image_attachment",
                "attachment_id": attachment_id,
                "mime_type": "image/png",
                "size_bytes": 64,
                "sha256": "b" * 64,
            },
        ],
        client_message_id="user-image",
    )
    database.append_message(
        conversation["id"], "assistant", "A description",
        client_message_id="assistant-user-image",
    )
    database.append_message(
        conversation["id"], "user", "Current request",
        client_message_id="user-current",
    )
    manifest = _canonical_history_summary_manifest_for_test(
        database, conversation["id"], "user-current"
    )
    assert [item["kind"] for item in manifest["dependencies"]] == [
        "image_attachment"
    ]

    mismatched = {
        **manifest,
        "dependencies": [{
            **manifest["dependencies"][0],
            "sha256": "c" * 64,
        }],
    }
    assert not database.publish_context_summary(
        conversation["id"], {"summary": "Invalid image revision"},
        mismatched, expected_timeline_generation=0,
    )
    assert database.publish_context_summary(
        conversation["id"], {"summary": "Image described"},
        manifest, expected_timeline_generation=0,
    )

    with sqlite3.connect(database.database_file) as connection:
        connection.execute(
            "UPDATE attachments SET sha256 = ? WHERE id = ?",
            ("c" * 64, attachment_id),
        )
    assert database.get_context_summary(conversation["id"]) is None


def test_canonical_summary_revalidates_library_snapshot_on_publish_and_load(
    tmp_path: Path,
):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    document_text = "Canonical saved document text."
    document_data = document_text.encode("utf-8")
    document_id = "d" * 32
    document_digest = hashlib.sha256(document_data).hexdigest()
    database.append_message(
        conversation["id"],
        "user",
        [
            {"type": "text", "text": "Review this document"},
            {
                "type": "library_document",
                "library_file_id": document_id,
                "filename": "notes.txt",
                "mime_type": "text/plain",
                "size_bytes": len(document_data),
                "sha256": document_digest,
                "content_text": document_text,
            },
        ],
        client_message_id="user-document",
    )
    database.append_message(
        conversation["id"], "assistant", "Reviewed",
        client_message_id="assistant-user-document",
    )
    database.append_message(
        conversation["id"], "user", "Current request",
        client_message_id="user-current",
    )
    manifest = _canonical_history_summary_manifest_for_test(
        database, conversation["id"], "user-current"
    )
    assert [item["kind"] for item in manifest["dependencies"]] == [
        "library_document"
    ]

    mismatched = {
        **manifest,
        "dependencies": [{
            **manifest["dependencies"][0],
            "materialized_text_sha256": "e" * 64,
        }],
    }
    assert not database.publish_context_summary(
        conversation["id"], {"summary": "Invalid Library revision"},
        mismatched, expected_timeline_generation=0,
    )
    assert database.publish_context_summary(
        conversation["id"], {"summary": "Document reviewed"},
        manifest, expected_timeline_generation=0,
    )

    changed_content = [
        {"type": "text", "text": "Review this document"},
        {
            "type": "library_document",
            "library_file_id": document_id,
            "filename": "notes.txt",
            "mime_type": "text/plain",
            "size_bytes": len(document_data),
            "sha256": document_digest,
            "content_text": "Changed saved document snapshot.",
        },
    ]
    with sqlite3.connect(database.database_file) as connection:
        connection.execute(
            "UPDATE messages SET content_json = ? WHERE client_message_id = ?",
            (json.dumps(changed_content), "user-document"),
        )
    assert database.get_context_summary(conversation["id"]) is None
