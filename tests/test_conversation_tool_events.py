from __future__ import annotations

import json
import sqlite3

import pytest

from vramd.context.summarization import active_tool_result_source_identity
from vramd.db import (
    ConversationDatabase,
    ConversationDatabaseError,
    ConversationNotFoundError,
    ConversationOperationConflictError,
)


def _database(tmp_path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation("Tool events")
    return database, conversation["id"]


def _create(database, conversation_id, **kwargs):
    arguments = kwargs.pop("arguments", {"path": "README.md"})
    return database.create_tool_event(
        conversation_id,
        "sample.plugin",
        "sample_tool",
        "read",
        arguments=arguments,
        **kwargs,
    )


def test_tool_event_schema_migrates_and_conversation_history_includes_events(tmp_path):
    database, conversation_id = _database(tmp_path)
    event = _create(database, conversation_id)

    restored = ConversationDatabase(database.database_file).get_conversation(conversation_id)
    assert restored["tool_events"] == [event]
    assert restored["backup_tool_events"] == []
    with sqlite3.connect(database.database_file) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == database.SCHEMA_VERSION
        columns = {
            row[1] for row in connection.execute("PRAGMA table_info(tool_events)")
        }
        assert "is_backup" in columns
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='tool_events'"
        ).fetchone() is not None


def test_tool_call_json_summary_is_saved_before_tool_execution(tmp_path):
    database, conversation_id = _database(tmp_path)
    arguments = {"path": "README.md", "limit": 5}
    event = _create(
        database,
        conversation_id,
        arguments=arguments,
        tool_call_id="call-json-1",
        tool_name="lookup_readme",
    )

    listed = database.list_tool_call_summaries(conversation_id)
    assert len(listed) == 1
    assert listed[0]["tool_event_id"] == event["id"]
    assert listed[0]["tool_call_id"] == "call-json-1"
    assert listed[0]["tool_name"] == "lookup_readme"
    assert listed[0]["tool_status"] == "pending"
    assert listed[0]["call"] == {
        "id": "call-json-1",
        "type": "function",
        "function": {
            "name": "lookup_readme",
            "arguments": arguments,
        },
    }
    assert json.loads(listed[0]["summary"]) == listed[0]["call"]
    assert listed[0]["result_summary"] is None
    assert database.list_tool_result_summaries(conversation_id) == []


def test_tool_event_lifecycle_persists_result_and_rejects_terminal_replay(tmp_path):
    database, conversation_id = _database(tmp_path)
    event = _create(database, conversation_id, status="awaiting_approval")
    running = database.update_tool_event(conversation_id, event["id"], "running")
    assert running["status"] == "running"
    completed = database.update_tool_event(
        conversation_id, event["id"], "completed",
        result={"matches": [{"path": "README.md"}]},
    )
    assert completed["result"] == {"matches": [{"path": "README.md"}]}
    assert completed["error"] is None
    with pytest.raises(ConversationOperationConflictError):
        database.update_tool_event(conversation_id, event["id"], "running")


def test_tool_result_summary_is_saved_separately_and_bound_to_original_event(tmp_path):
    database, conversation_id = _database(tmp_path)
    arguments = {"path": "README.md", "limit": 5}
    result = {"matches": [{"path": "README.md", "status": "ready"}]}
    event = _create(
        database,
        conversation_id,
        status="running",
        arguments=arguments,
        tool_call_id="call-summary-db",
        tool_name="sample_tool",
    )
    completed = database.update_tool_event(
        conversation_id,
        event["id"],
        "completed",
        result=result,
    )
    source_identity = active_tool_result_source_identity(
        turn_id="turn-summary-db",
        tool_call_id="call-summary-db",
        tool_name="sample_tool",
        call_arguments=arguments,
        result_content=result,
    )
    artifact = {
        "schema_version": 1,
        "request_id": 41,
        "source_type": "active_tool_result",
        "source_identity": source_identity,
        "purpose": "active_tool_result",
        "summary": "README.md is ready.",
        "key_facts": ["README.md is ready."],
        "uncertainties": [],
    }

    assert database.publish_tool_result_summary(
        event["id"],
        conversation_id,
        "call-summary-db",
        "sample_tool",
        json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
        source_identity,
        artifact,
        call_arguments=arguments,
    ) is True

    # Saving the derived summary must not mutate either the call arguments or
    # the original Tool result stored on the canonical event.
    restored_event = database.list_tool_events(conversation_id)[0]
    assert restored_event["arguments"] == arguments
    assert restored_event["result"] == result
    assert restored_event["status"] == "completed"

    assert database.get_tool_result_summary(event["id"], source_identity) == artifact
    stale_identity = {**source_identity, "source_sha256": "0" * 64}
    assert database.get_tool_result_summary(event["id"], stale_identity) is None

    listed = database.list_tool_result_summaries(conversation_id)
    assert len(listed) == 1
    assert listed[0]["tool_event_id"] == event["id"]
    assert listed[0]["tool_call_id"] == "call-summary-db"
    assert listed[0]["tool_name"] == "sample_tool"
    assert listed[0]["summary"] == "README.md is ready."

    call_catalog = database.list_tool_call_summaries(conversation_id)
    assert len(call_catalog) == 1
    assert call_catalog[0]["call"]["function"]["arguments"] == arguments
    assert call_catalog[0]["result_summary"] == "README.md is ready."
    assert call_catalog[0]["result_artifact"] == artifact

    mismatched_arguments = {"path": "different.md", "limit": 5}
    mismatched_identity = active_tool_result_source_identity(
        turn_id="turn-summary-db",
        tool_call_id="call-summary-db",
        tool_name="sample_tool",
        call_arguments=mismatched_arguments,
        result_content=result,
    )
    mismatched_artifact = {**artifact, "source_identity": mismatched_identity}
    assert database.publish_tool_result_summary(
        event["id"], conversation_id, "call-summary-db", "sample_tool",
        json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
        mismatched_identity, mismatched_artifact,
        call_arguments=mismatched_arguments,
    ) is False
    assert len(database.list_tool_result_summaries(conversation_id)) == 1

    # Upgrade existing Slice 3 databases: result summaries already carried the
    # Tool-call identity, so migration can recover their original call JSON.
    with sqlite3.connect(database.database_file) as connection:
        connection.execute(
            "DELETE FROM conversation_tool_call_summaries WHERE tool_event_id = ?",
            (event["id"],),
        )
        connection.execute("PRAGMA user_version = 16")
    migrated = ConversationDatabase(database.database_file)
    migrated_catalog = migrated.list_tool_call_summaries(conversation_id)
    assert len(migrated_catalog) == 1
    assert migrated_catalog[0]["call"]["function"]["arguments"] == arguments
    assert migrated_catalog[0]["result_summary"] == "README.md is ready."


def test_tool_exchange_summary_persists_string_result_content(tmp_path):
    database, conversation_id = _database(tmp_path)
    arguments = {"query": "status"}
    result = "The service is ready."
    event = _create(
        database, conversation_id, status="running", arguments=arguments,
    )
    database.update_tool_event(
        conversation_id, event["id"], "completed", result=result,
    )
    identity = active_tool_result_source_identity(
        turn_id="turn-string-result",
        tool_call_id="call-string-result",
        tool_name="sample_tool",
        call_arguments=arguments,
        result_content=result,
    )
    artifact = {
        "schema_version": 1,
        "request_id": "4" * 32,
        "source_type": "active_tool_result",
        "source_identity": identity,
        "purpose": "active_tool_result",
        "summary": "The service is ready.",
    }
    assert database.publish_tool_result_summary(
        event["id"], conversation_id, "call-string-result", "sample_tool",
        json.dumps(result, ensure_ascii=False, allow_nan=False, separators=(",", ":")),
        identity, artifact, call_arguments=arguments,
    ) is True
    assert database.list_tool_events(conversation_id)[0]["result"] == result

def test_tool_event_failure_and_cancellation_are_terminal(tmp_path):
    database, conversation_id = _database(tmp_path)
    failed = _create(database, conversation_id)
    failed = database.update_tool_event(
        conversation_id, failed["id"], "failed",
        error={"code": "tool_error", "message": "Operation failed."},
    )
    assert failed["status"] == "failed"
    assert failed["error"]["code"] == "tool_error"

    cancelled = _create(database, conversation_id, status="running")
    cancelled = database.update_tool_event(conversation_id, cancelled["id"], "cancelled")
    assert cancelled["status"] == "cancelled"
    with pytest.raises(ConversationOperationConflictError):
        database.update_tool_event(conversation_id, cancelled["id"], "completed", result={})


def test_restart_recovery_marks_pending_approval_and_running_events_interrupted(tmp_path):
    database, conversation_id = _database(tmp_path)
    pending = _create(database, conversation_id, status="pending")
    approval = _create(database, conversation_id, status="awaiting_approval")
    running = _create(database, conversation_id, status="running")
    completed = _create(database, conversation_id, status="running")
    database.update_tool_event(conversation_id, completed["id"], "completed", result={"ok": True})

    assert database.mark_incomplete_tool_events_interrupted() == 3
    events = {event["id"]: event for event in database.list_tool_events(conversation_id)}
    for event_id in (pending["id"], approval["id"], running["id"]):
        assert events[event_id]["status"] == "interrupted"
        assert events[event_id]["error"]["code"] == "interrupted"
    assert events[completed["id"]]["status"] == "completed"
    assert database.mark_incomplete_tool_events_interrupted() == 0


def test_tool_event_json_payloads_are_bounded_and_valid(tmp_path):
    database, conversation_id = _database(tmp_path)
    with pytest.raises(ValueError, match="arguments"):
        _create(database, conversation_id, arguments={"blob": "x" * (256 * 1024)})
    with pytest.raises(ValueError, match="valid JSON"):
        _create(database, conversation_id, arguments={"bad": float("nan")})

    event = _create(database, conversation_id)
    with pytest.raises(ValueError, match="result"):
        database.update_tool_event(
            conversation_id, event["id"], "completed",
            result={"blob": "x" * (1024 * 1024)},
        )


def test_tool_event_rejects_invalid_identity_status_and_transitions(tmp_path):
    database, conversation_id = _database(tmp_path)
    with pytest.raises(ValueError, match="plugin_id"):
        database.create_tool_event(conversation_id, "../plugin", "sample_tool", "read")
    with pytest.raises(ValueError, match="non-terminal"):
        _create(database, conversation_id, status="completed")

    event = _create(database, conversation_id)
    with pytest.raises(ConversationOperationConflictError):
        database.update_tool_event(conversation_id, event["id"], "cancelled")


def test_tool_events_are_deleted_with_their_conversation(tmp_path):
    database, conversation_id = _database(tmp_path)
    _create(database, conversation_id)
    assert database.delete_conversation(conversation_id) is True
    with sqlite3.connect(database.database_file) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM tool_events WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()[0] == 0
    with pytest.raises(ConversationNotFoundError):
        database.list_tool_events(conversation_id)


def test_startup_repairs_legacy_tool_event_table_without_cascade(tmp_path):
    database, conversation_id = _database(tmp_path)
    event = _create(database, conversation_id)
    orphan_id = "orphan-tool-event"

    # Simulate a development database whose table predates the cascade
    # constraint, even though its schema version is already current.
    with sqlite3.connect(database.database_file) as connection:
        connection.execute("PRAGMA foreign_keys = OFF")
        connection.execute(
            """
            CREATE TABLE tool_events_legacy (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                request_id TEXT,
                plugin_id TEXT NOT NULL,
                component_id TEXT NOT NULL,
                action_id TEXT NOT NULL,
                status TEXT NOT NULL,
                arguments_json TEXT NOT NULL,
                result_json TEXT,
                error_json TEXT,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        connection.execute(
            """
            INSERT INTO tool_events_legacy (
                id, conversation_id, request_id, plugin_id, component_id,
                action_id, status, arguments_json, result_json, error_json,
                created_at, updated_at
            )
            SELECT
                id, conversation_id, request_id, plugin_id, component_id,
                action_id, status, arguments_json, result_json, error_json,
                created_at, updated_at
            FROM tool_events
            """
        )
        connection.execute(
            """
            INSERT INTO tool_events_legacy
            SELECT ?, ?, NULL, 'sample.plugin', 'sample_tool', 'read',
                   'completed', '{}', '{}', NULL, 1.0, 1.0
            """,
            (orphan_id, "deleted-conversation"),
        )
        connection.execute("DROP TABLE tool_events")
        connection.execute("ALTER TABLE tool_events_legacy RENAME TO tool_events")

    repaired = ConversationDatabase(database.database_file)
    assert repaired.list_tool_events(conversation_id) == [event]
    with sqlite3.connect(database.database_file) as connection:
        foreign_key = connection.execute(
            "PRAGMA foreign_key_list(tool_events)"
        ).fetchone()
        assert foreign_key[2] == "conversations"
        assert foreign_key[3] == "conversation_id"
        assert foreign_key[6].upper() == "CASCADE"
        assert connection.execute(
            "SELECT COUNT(*) FROM tool_events WHERE id = ?", (orphan_id,)
        ).fetchone()[0] == 0

    assert repaired.delete_conversation(conversation_id) is True
    with sqlite3.connect(database.database_file) as connection:
        assert connection.execute(
            "SELECT COUNT(*) FROM tool_events WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()[0] == 0


def test_tool_events_follow_edit_backup_and_restore_lifecycle(tmp_path):
    database, conversation_id = _database(tmp_path)
    earlier = database.append_message(
        conversation_id, "user", "Earlier prompt", request_id=1
    )
    database.append_message(
        conversation_id, "assistant", "Earlier answer", request_id=1
    )
    target = database.append_message(
        conversation_id, "user", "Original prompt", request_id=2
    )
    database.append_message(
        conversation_id, "assistant", "Original answer", request_id=2
    )
    original_event = _create(database, conversation_id, request_id=2)
    assert database.get_conversation(conversation_id)["tool_events"] == [original_event]

    database.edit_message_in_conversation(
        conversation_id,
        target["id"],
        "Replacement prompt",
        preserve_following_as_backup=True,
    )
    edited = database.get_conversation(conversation_id)
    assert edited["tool_events"] == []
    assert edited["backup_tool_events"] == [original_event]

    replacement_event = _create(database, conversation_id, request_id=3)
    database.append_message(
        conversation_id, "assistant", "Replacement answer", request_id=3
    )
    active = database.get_conversation(conversation_id)
    assert active["tool_events"] == [replacement_event]
    assert active["backup_tool_events"] == [original_event]

    restored = database.restore_conversation_backup(conversation_id)
    assert restored["tool_events"] == [original_event]
    assert restored["backup_tool_events"] == []
    assert [message["content"] for message in restored["messages"]] == [
        "Earlier prompt", "Earlier answer", "Original prompt", "Original answer"
    ]


def test_replacing_existing_backup_discards_its_tool_events(tmp_path):
    database, conversation_id = _database(tmp_path)
    first = database.append_message(
        conversation_id, "user", "First prompt", request_id=1
    )
    first_event = _create(database, conversation_id, request_id=1)
    database.append_message(
        conversation_id, "assistant", "First answer", request_id=1
    )
    database.edit_message_in_conversation(
        conversation_id, first["id"], "Second prompt",
        preserve_following_as_backup=True,
    )
    assert database.get_conversation(conversation_id)["backup_tool_events"] == [
        first_event
    ]

    second_prompt = database.get_conversation(conversation_id)["messages"][-1]
    second_event = _create(database, conversation_id, request_id=2)
    database.append_message(
        conversation_id, "assistant", "Second answer", request_id=2
    )
    database.edit_message_in_conversation(
        conversation_id, second_prompt["id"], "Third prompt",
        preserve_following_as_backup=True,
    )
    current = database.get_conversation(conversation_id)
    assert current["tool_events"] == []
    assert current["backup_tool_events"] == [second_event]


def test_tool_event_list_limit_is_bounded(tmp_path):
    database, conversation_id = _database(tmp_path)
    with pytest.raises(ValueError, match="limit"):
        database.list_tool_events(conversation_id, limit=1001)
