"""Tests for managed, durable conversation image attachments."""

import sqlite3
from pathlib import Path

import pytest

from vramd.core.config import DEFAULT_CONFIG, VRAMdConfig, load_config
from vramd.db import (
    AttachmentNotFoundError,
    AttachmentStore,
    AttachmentStoreError,
    ConversationDatabase,
)
from vramd.inference.media import ImageInput


def _png_bytes() -> bytes:
    data = bytearray(45)
    data[:8] = b"\x89PNG\r\n\x1a\n"
    data[8:12] = (13).to_bytes(4, "big")
    data[12:16] = b"IHDR"
    data[16:20] = (1).to_bytes(4, "big")
    data[20:24] = (1).to_bytes(4, "big")
    data[-8:-4] = b"IEND"
    return bytes(data)


def _image(tmp_path: Path) -> ImageInput:
    return ImageInput(
        path=tmp_path / "temporary-upload.png",
        mime_type="image/png",
        data=_png_bytes(),
    )


def test_attachment_storage_survives_database_and_store_reopen(tmp_path: Path):
    database_file = tmp_path / "state" / "conversations.sqlite3"
    attachment_directory = tmp_path / "state" / "attachments"
    database = ConversationDatabase(database_file)
    conversation = database.create_conversation("Image chat")
    store = AttachmentStore(attachment_directory, database)

    reference = store.save_image(conversation["id"], _image(tmp_path))
    message = database.append_message(
        conversation["id"],
        "user",
        [{"type": "text", "text": "What is in this picture?"}, reference],
    )

    reopened_database = ConversationDatabase(database_file)
    reopened_store = AttachmentStore(attachment_directory, reopened_database)
    metadata, data = reopened_store.get_image(reference["attachment_id"])
    restored = reopened_database.get_conversation(conversation["id"])

    assert data == _png_bytes()
    assert metadata["conversation_id"] == conversation["id"]
    assert metadata["mime_type"] == "image/png"
    assert metadata["size_bytes"] == len(data)
    assert metadata["sha256"] == reference["sha256"]
    assert restored["messages"][0]["id"] == message["id"]
    assert restored["messages"][0]["content"][1] == reference


def test_attachment_reference_must_belong_to_same_conversation(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    first = database.create_conversation("First")
    second = database.create_conversation("Second")
    store = AttachmentStore(tmp_path / "attachments", database)
    reference = store.save_image(first["id"], _image(tmp_path))

    with pytest.raises(ValueError, match="does not belong"):
        database.append_message(second["id"], "user", [reference])


def test_attachment_reference_metadata_cannot_be_forged(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    store = AttachmentStore(tmp_path / "attachments", database)
    reference = store.save_image(conversation["id"], _image(tmp_path))
    forged = {**reference, "sha256": "0" * 64}

    with pytest.raises(ValueError, match="metadata does not match"):
        database.append_message(conversation["id"], "user", [forged])


def test_attachment_reference_must_exist(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()

    with pytest.raises(ValueError, match="does not belong"):
        database.append_message(
            conversation["id"],
            "user",
            [{"type": "image_attachment", "attachment_id": "a" * 32}],
        )


def test_delete_conversation_removes_attachment_metadata_and_file(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    store = AttachmentStore(tmp_path / "attachments", database)
    reference = store.save_image(conversation["id"], _image(tmp_path))
    metadata = database.get_attachment(reference["attachment_id"])
    file_path = tmp_path / "attachments" / metadata["storage_key"]

    assert file_path.is_file()
    assert file_path.stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "attachments" / metadata["storage_key"].split("/")[0]).stat().st_mode & 0o777 == 0o700
    assert store.delete_conversation(conversation["id"]) is True
    assert not file_path.exists()
    assert store.delete_conversation(conversation["id"]) is False
    with pytest.raises(AttachmentNotFoundError):
        store.get_image(reference["attachment_id"])


def test_delete_single_attachment_removes_file_and_metadata(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    store = AttachmentStore(tmp_path / "attachments", database)
    reference = store.save_image(conversation["id"], _image(tmp_path))
    metadata = database.get_attachment(reference["attachment_id"])
    file_path = tmp_path / "attachments" / metadata["storage_key"]

    assert store.delete_attachment(reference["attachment_id"]) is True
    assert not file_path.exists()
    assert store.delete_attachment(reference["attachment_id"]) is False


def test_attachment_integrity_is_checked_when_reading(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    conversation = database.create_conversation()
    store = AttachmentStore(tmp_path / "attachments", database)
    reference = store.save_image(conversation["id"], _image(tmp_path))
    metadata = database.get_attachment(reference["attachment_id"])
    file_path = tmp_path / "attachments" / metadata["storage_key"]
    file_path.write_bytes(b"tampered")

    with pytest.raises(AttachmentStoreError, match="metadata|integrity"):
        store.get_image(reference["attachment_id"])


def test_missing_attachment_is_reported(tmp_path: Path):
    database = ConversationDatabase(tmp_path / "conversations.sqlite3")
    store = AttachmentStore(tmp_path / "attachments", database)

    with pytest.raises(AttachmentNotFoundError):
        store.get_image("f" * 32)


def test_attachment_database_schema_migrates_from_version_one(tmp_path: Path):
    database_file = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(database_file) as connection:
        connection.execute(
            """
            CREATE TABLE conversations (
                id TEXT PRIMARY KEY, title TEXT NOT NULL,
                created_at REAL NOT NULL, updated_at REAL NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE messages (
                id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL
                    REFERENCES conversations(id) ON DELETE CASCADE,
                position INTEGER NOT NULL, role TEXT NOT NULL,
                content_json TEXT NOT NULL, created_at REAL NOT NULL,
                request_id TEXT, client_message_id TEXT,
                UNIQUE(conversation_id, position),
                UNIQUE(conversation_id, client_message_id)
            )
            """
        )
        connection.execute(
            "INSERT INTO conversations VALUES (?, ?, ?, ?)",
            ("legacy-chat", "Legacy chat", 1.0, 1.0),
        )
        connection.execute(
            "INSERT INTO messages VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            ("legacy-message", "legacy-chat", 0, "user", '"Still here"', 1.0, None, None),
        )
        connection.execute("PRAGMA user_version = 1")

    migrated = ConversationDatabase(database_file)
    restored = migrated.get_conversation("legacy-chat")

    with sqlite3.connect(database_file) as connection:
        assert connection.execute("PRAGMA user_version").fetchone()[0] == ConversationDatabase.SCHEMA_VERSION
        assert connection.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='attachments'"
        ).fetchone() is not None
    assert restored["messages"][0]["id"] == "legacy-message"
    assert restored["messages"][0]["content"] == "Still here"


def test_attachment_directory_default_is_outside_checkout(monkeypatch):
    monkeypatch.delenv("VRAMD_ATTACHMENT_DIRECTORY", raising=False)
    config = VRAMdConfig()
    loaded = load_config(DEFAULT_CONFIG)
    expected = Path.home() / ".local/share/vramd/attachments"

    assert config.attachment_directory == expected
    assert loaded.attachment_directory == expected


def test_manager_owns_attachment_store_lazily(tmp_path: Path):
    from vramd.core.manager import VRAMdManager

    attachment_directory = tmp_path / "state" / "attachments"
    config = VRAMdConfig(
        model_directory=tmp_path / "models",
        registry_file=tmp_path / "state" / "models.json",
        conversation_database_file=tmp_path / "state" / "conversations.sqlite3",
        attachment_directory=attachment_directory,
        log_directory=tmp_path / "logs",
        gpu_enabled=False,
    )
    manager = VRAMdManager(config)

    assert not attachment_directory.exists()
    store = manager.attachment_store

    assert store.directory == attachment_directory
    assert attachment_directory.is_dir()
    assert manager.conversation_database.database_file.is_file()
