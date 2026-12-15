from __future__ import annotations

import sqlite3

import pytest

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
    with sqlite3.connect(database.database_file) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == 11
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='tool_events'"
        ).fetchone() is not None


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
    with pytest.raises(ConversationNotFoundError):
        database.list_tool_events(conversation_id)


def test_tool_event_list_limit_is_bounded(tmp_path):
    database, conversation_id = _database(tmp_path)
    with pytest.raises(ValueError, match="limit"):
        database.list_tool_events(conversation_id, limit=1001)
