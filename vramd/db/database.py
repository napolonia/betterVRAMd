"""SQLite persistence for chat conversations and ordered messages.

The database is deliberately independent of the inference scheduler. Scheduler
request IDs are optional diagnostics and never define conversation identity.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from vramd.context.source_manifest import (
    DEPENDENCY_REVISION_VERSION,
    MESSAGE_FINGERPRINT_VERSION,
    SOURCE_SCHEMA_VERSION,
    SOURCE_SELECTION_RULES_VERSION,
    _assistant_turn_outcome,
    _canonical_json_bytes,
    _message_fingerprint,
    _validate_dependency,
    build_canonical_history_source_manifest as build_canonical_history_manifest,
)


logger = logging.getLogger(__name__)


class ConversationDatabaseError(Exception):
    """Base error for conversation database operations."""


class ConversationNotFoundError(ConversationDatabaseError):
    """Raised when a requested conversation or message does not exist."""


class ConversationOperationConflictError(ConversationDatabaseError):
    """Raised when an idempotency key is reused for a different branch request."""


class ConversationDatabase:
    """Persist conversations independently of volatile scheduler history."""

    SCHEMA_VERSION = 17
    MESSAGE_ROLES = frozenset({"system", "developer", "user", "assistant"})

    def __init__(self, database_file: Path | str):
        self.database_file = Path(database_file).expanduser()
        self._initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        self.database_file.parent.mkdir(parents=True, exist_ok=True)
        connection = sqlite3.connect(
            self.database_file,
            timeout=10.0,
            isolation_level=None,
        )
        connection.row_factory = sqlite3.Row
        try:
            connection.execute("PRAGMA foreign_keys = ON")
            connection.execute("PRAGMA busy_timeout = 10000")
            yield connection
        except sqlite3.Error as exc:
            raise ConversationDatabaseError(
                f"Conversation database operation failed: {exc}"
            ) from exc
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = FULL")
            connection.execute("BEGIN IMMEDIATE")
            try:
                version = int(
                    connection.execute("PRAGMA user_version").fetchone()[0]
                )
                if version > self.SCHEMA_VERSION:
                    raise ConversationDatabaseError(
                        "Conversation database schema is newer than this application supports."
                    )
                # Older development databases may already have a tool_events
                # table created without the conversation cascade. CREATE TABLE
                # IF NOT EXISTS cannot repair that schema, and user_version may
                # already be current, so verify it on every startup.
                self._ensure_tool_event_cascade(connection)
                if version == self.SCHEMA_VERSION:
                    connection.commit()
                    return

                if version < 1:
                    connection.execute(
                        """
                        CREATE TABLE conversations (
                            id TEXT PRIMARY KEY,
                            title TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL
                        )
                        """
                    )
                    connection.execute(
                        """
                        CREATE TABLE messages (
                            id TEXT PRIMARY KEY,
                            conversation_id TEXT NOT NULL
                                REFERENCES conversations(id) ON DELETE CASCADE,
                            position INTEGER NOT NULL CHECK(position >= 0),
                            role TEXT NOT NULL
                                CHECK(role IN ('system', 'developer', 'user', 'assistant')),
                            content_json TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            request_id TEXT,
                            client_message_id TEXT,
                            UNIQUE(conversation_id, position),
                            UNIQUE(conversation_id, client_message_id)
                        )
                        """
                    )
                    connection.execute(
                        """
                        CREATE INDEX messages_conversation_order
                        ON messages(conversation_id, position)
                        """
                    )
                    connection.execute(
                        """
                        CREATE INDEX conversations_updated
                        ON conversations(updated_at DESC, id)
                        """
                    )
                if version < 2:
                    connection.execute(
                        """
                        CREATE TABLE attachments (
                            id TEXT PRIMARY KEY,
                            conversation_id TEXT NOT NULL
                                REFERENCES conversations(id) ON DELETE CASCADE,
                            storage_key TEXT NOT NULL UNIQUE,
                            mime_type TEXT NOT NULL
                                CHECK(mime_type IN ('image/jpeg', 'image/png', 'image/webp')),
                            size_bytes INTEGER NOT NULL
                                CHECK(size_bytes > 0 AND size_bytes <= 8388608),
                            sha256 TEXT NOT NULL CHECK(length(sha256) = 64),
                            created_at REAL NOT NULL
                        )
                        """
                    )
                    connection.execute(
                        """
                        CREATE INDEX attachments_conversation
                        ON attachments(conversation_id, created_at, id)
                        """
                    )
                if version < 3:
                    connection.execute("""ALTER TABLE conversations ADD COLUMN parent_conversation_id TEXT REFERENCES conversations(id) ON DELETE SET NULL""")
                    connection.execute("""ALTER TABLE conversations ADD COLUMN forked_from_message_id TEXT""")
                    connection.execute("""CREATE INDEX conversations_parent ON conversations(parent_conversation_id, created_at, id)""")
                    connection.execute("""ALTER TABLE messages ADD COLUMN generation_options_json TEXT""")
                    connection.execute(
                        """
                        CREATE TABLE conversation_fork_operations (
                            operation_id TEXT PRIMARY KEY,
                            source_conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                            source_message_id TEXT NOT NULL,
                            branch_conversation_id TEXT NOT NULL UNIQUE REFERENCES conversations(id) ON DELETE CASCADE,
                            operation TEXT NOT NULL CHECK(operation IN ('edit', 'regenerate')),
                            created_at REAL NOT NULL
                        )
                        """
                    )
                if version < 4:
                    connection.execute(
                        "ALTER TABLE conversation_fork_operations ADD COLUMN request_fingerprint TEXT"
                    )
                if version < 5:
                    connection.execute(
                        "ALTER TABLE conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0 CHECK(pinned IN (0, 1))"
                    )
                if version < 6:
                    connection.execute(
                        """
                        CREATE TABLE message_requests (
                            request_id TEXT PRIMARY KEY,
                            message_id TEXT NOT NULL
                                REFERENCES messages(id) ON DELETE CASCADE,
                            conversation_id TEXT NOT NULL
                                REFERENCES conversations(id) ON DELETE CASCADE,
                            created_at REAL NOT NULL
                        )
                        """
                    )
                    connection.execute(
                        """
                        CREATE INDEX message_requests_message
                        ON message_requests(message_id, created_at, request_id)
                        """
                    )
                    connection.execute(
                        """
                        INSERT OR IGNORE INTO message_requests(
                            request_id, message_id, conversation_id, created_at
                        )
                        SELECT request_id, id, conversation_id, created_at
                        FROM messages
                        WHERE role = 'user' AND request_id IS NOT NULL
                        """
                    )
                if version < 7:
                    connection.execute(
                        "ALTER TABLE messages ADD COLUMN generation_metadata_json TEXT"
                    )
                if version < 8:
                    connection.execute(
                        "ALTER TABLE messages ADD COLUMN is_backup INTEGER NOT NULL DEFAULT 0 CHECK(is_backup IN (0, 1))"
                    )
                if version < 9:
                    connection.execute(
                        """
                        CREATE TABLE conversation_fork_operations_v9 (
                            operation_id TEXT PRIMARY KEY,
                            source_conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                            source_message_id TEXT NOT NULL,
                            branch_conversation_id TEXT NOT NULL UNIQUE REFERENCES conversations(id) ON DELETE CASCADE,
                            operation TEXT NOT NULL CHECK(operation IN ('edit', 'assistant', 'regenerate')),
                            created_at REAL NOT NULL,
                            request_fingerprint TEXT
                        )
                        """
                    )
                    connection.execute(
                        """
                        INSERT INTO conversation_fork_operations_v9(
                            operation_id, source_conversation_id, source_message_id,
                            branch_conversation_id, operation, created_at, request_fingerprint
                        )
                        SELECT operation_id, source_conversation_id, source_message_id,
                               branch_conversation_id, operation, created_at, request_fingerprint
                        FROM conversation_fork_operations
                        """
                    )
                    connection.execute("DROP TABLE conversation_fork_operations")
                    connection.execute(
                        "ALTER TABLE conversation_fork_operations_v9 RENAME TO conversation_fork_operations"
                    )
                    connection.execute(
                        """
                        CREATE TABLE IF NOT EXISTS conversation_backups (
                            conversation_id TEXT PRIMARY KEY
                                REFERENCES conversations(id) ON DELETE CASCADE,
                            marker_message_id TEXT NOT NULL,
                            start_position INTEGER NOT NULL CHECK(start_position >= 0),
                            position_offset INTEGER NOT NULL CHECK(position_offset > 0),
                            created_at REAL NOT NULL
                        )
                        """
                    )
                if version < 10:
                    connection.execute(
                        "ALTER TABLE messages ADD COLUMN retry_context_json TEXT"
                    )
                if version < 11:
                    connection.execute(
                        """
                        CREATE TABLE IF NOT EXISTS tool_events (
                            id TEXT PRIMARY KEY,
                            conversation_id TEXT NOT NULL
                                REFERENCES conversations(id) ON DELETE CASCADE,
                            request_id TEXT,
                            plugin_id TEXT NOT NULL,
                            component_id TEXT NOT NULL,
                            action_id TEXT NOT NULL,
                            status TEXT NOT NULL CHECK(status IN (
                                'pending', 'awaiting_approval', 'running',
                                'completed', 'failed', 'cancelled', 'interrupted'
                            )),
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
                        CREATE INDEX IF NOT EXISTS tool_events_conversation_order
                        ON tool_events(conversation_id, created_at, id)
                        """
                    )
                    connection.execute(
                        """
                        CREATE INDEX IF NOT EXISTS tool_events_request
                        ON tool_events(request_id, conversation_id)
                        """
                    )
                if version < 12:
                    # Schema 12 added optional Tool protocol metadata. Some
                    # migration fixtures and development databases can have
                    # the column already present while user_version is older.
                    # Make the additive migration safe to re-run in that case.
                    message_columns = {
                        row["name"]
                        for row in connection.execute(
                            "PRAGMA table_info(messages)"
                        ).fetchall()
                    }
                    if "tool_protocol_json" not in message_columns:
                        connection.execute(
                            "ALTER TABLE messages ADD COLUMN tool_protocol_json TEXT"
                        )
                if version < 13:
                    tool_event_columns = {
                        row["name"] for row in connection.execute(
                            "PRAGMA table_info(tool_events)"
                        ).fetchall()
                    }
                    if "is_backup" not in tool_event_columns:
                        connection.execute(
                            "ALTER TABLE tool_events ADD COLUMN is_backup INTEGER NOT NULL DEFAULT 0 CHECK(is_backup IN (0, 1))"
                        )
                if version < 14:
                    conversation_columns = {
                        row["name"] for row in connection.execute(
                            "PRAGMA table_info(conversations)"
                        ).fetchall()
                    }
                    if "context_generation" not in conversation_columns:
                        connection.execute(
                            "ALTER TABLE conversations ADD COLUMN context_generation INTEGER NOT NULL DEFAULT 0 CHECK(context_generation >= 0)"
                        )
                    connection.execute(
                        """
                        CREATE TABLE IF NOT EXISTS conversation_context_summaries (
                            conversation_id TEXT PRIMARY KEY
                                REFERENCES conversations(id) ON DELETE CASCADE,
                            artifact_json TEXT NOT NULL,
                            source_manifest_json TEXT NOT NULL,
                            source_manifest_sha256 TEXT NOT NULL
                                CHECK(length(source_manifest_sha256) = 64),
                            timeline_generation INTEGER NOT NULL CHECK(timeline_generation >= 0),
                            coverage_message_count INTEGER NOT NULL CHECK(coverage_message_count > 0),
                            coverage_end_position INTEGER NOT NULL CHECK(coverage_end_position >= 0),
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL
                        )
                        """
                    )
                if version < 15:
                    connection.execute(
                        """
                        CREATE TABLE IF NOT EXISTS conversation_message_summaries (
                            message_id TEXT PRIMARY KEY
                                REFERENCES messages(id) ON DELETE CASCADE,
                            conversation_id TEXT NOT NULL
                                REFERENCES conversations(id) ON DELETE CASCADE,
                            source_fingerprint TEXT NOT NULL
                                CHECK(length(source_fingerprint) = 64),
                            summary TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL
                        )
                        """
                    )
                    connection.execute(
                        """
                        CREATE INDEX IF NOT EXISTS conversation_message_summaries_conversation
                        ON conversation_message_summaries(conversation_id, message_id)
                        """
                    )
                if version < 16:
                    connection.execute(
                        """
                        CREATE TABLE IF NOT EXISTS conversation_tool_result_summaries (
                            tool_event_id TEXT PRIMARY KEY
                                REFERENCES tool_events(id) ON DELETE CASCADE,
                            conversation_id TEXT NOT NULL
                                REFERENCES conversations(id) ON DELETE CASCADE,
                            tool_call_id TEXT NOT NULL,
                            tool_name TEXT NOT NULL,
                            source_identity_json TEXT NOT NULL,
                            source_sha256 TEXT NOT NULL CHECK(length(source_sha256) = 64),
                            artifact_json TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL
                        )
                        """
                    )
                    connection.execute(
                        """
                        CREATE INDEX IF NOT EXISTS conversation_tool_result_summaries_order
                        ON conversation_tool_result_summaries(conversation_id, created_at, tool_event_id)
                        """
                    )
                if version < 17:
                    connection.execute(
                        """
                        CREATE TABLE IF NOT EXISTS conversation_tool_call_summaries (
                            tool_event_id TEXT PRIMARY KEY
                                REFERENCES tool_events(id) ON DELETE CASCADE,
                            conversation_id TEXT NOT NULL
                                REFERENCES conversations(id) ON DELETE CASCADE,
                            tool_call_id TEXT NOT NULL,
                            tool_name TEXT NOT NULL,
                            source_sha256 TEXT NOT NULL CHECK(length(source_sha256) = 64),
                            summary_json TEXT NOT NULL,
                            created_at REAL NOT NULL,
                            updated_at REAL NOT NULL
                        )
                        """
                    )
                    connection.execute(
                        """
                        CREATE INDEX IF NOT EXISTS conversation_tool_call_summaries_order
                        ON conversation_tool_call_summaries(conversation_id, created_at, tool_event_id)
                        """
                    )
                    # Earlier Slice 3 stored call identity only alongside a
                    # generated result summary. Recover those known Tool calls
                    # into the new call-first catalog without touching events.
                    legacy_rows = connection.execute(
                        """
                        SELECT r.tool_event_id, r.conversation_id, r.tool_call_id,
                               r.tool_name, r.created_at, r.updated_at,
                               e.arguments_json
                        FROM conversation_tool_result_summaries AS r
                        JOIN tool_events AS e ON e.id = r.tool_event_id
                        """
                    ).fetchall()
                    for legacy in legacy_rows:
                        try:
                            arguments = json.loads(legacy["arguments_json"])
                            call_summary_json = self._serialize_tool_event_json(
                                {
                                    "id": legacy["tool_call_id"],
                                    "type": "function",
                                    "function": {
                                        "name": legacy["tool_name"],
                                        "arguments": arguments,
                                    },
                                },
                                limit=512 * 1024,
                                field="legacy Tool-call summary",
                            )
                            source_identity_json = self._serialize_tool_event_json(
                                {
                                    "tool_event_id": legacy["tool_event_id"],
                                    "tool_call_id": legacy["tool_call_id"],
                                    "tool_name": legacy["tool_name"],
                                    "call_arguments": arguments,
                                },
                                limit=512 * 1024,
                                field="legacy Tool-call summary source",
                            )
                        except (TypeError, ValueError, json.JSONDecodeError):
                            logger.warning(
                                "Skipping legacy Tool-call summary backfill for event %s.",
                                legacy["tool_event_id"],
                            )
                            continue
                        connection.execute(
                            """
                            INSERT OR IGNORE INTO conversation_tool_call_summaries(
                                tool_event_id, conversation_id, tool_call_id, tool_name,
                                source_sha256, summary_json, created_at, updated_at
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                legacy["tool_event_id"],
                                legacy["conversation_id"],
                                legacy["tool_call_id"],
                                legacy["tool_name"],
                                hashlib.sha256(source_identity_json.encode("utf-8")).hexdigest(),
                                call_summary_json,
                                legacy["created_at"],
                                legacy["updated_at"],
                            ),
                        )
                connection.execute(f"PRAGMA user_version = {self.SCHEMA_VERSION}")
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    @staticmethod
    def _ensure_tool_event_cascade(connection: sqlite3.Connection) -> None:
        """Repair legacy Tool-event ownership and remove detached records."""
        table = connection.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'tool_events'"
        ).fetchone()
        if table is None:
            return

        foreign_keys = connection.execute(
            "PRAGMA foreign_key_list(tool_events)"
        ).fetchall()
        has_cascade = any(
            row["table"] == "conversations"
            and row["from"] == "conversation_id"
            and row["to"] == "id"
            and str(row["on_delete"]).upper() == "CASCADE"
            for row in foreign_keys
        )
        columns = {
            row["name"] for row in connection.execute(
                "PRAGMA table_info(tool_events)"
            ).fetchall()
        }
        has_backup_flag = "is_backup" in columns

        if not has_cascade or not has_backup_flag:
            # Rebuild instead of merely deleting orphans: an existing table's
            # foreign-key action cannot be changed with ALTER TABLE. Keep valid
            # event history and discard only rows whose conversation is gone.
            connection.execute(
                """
                CREATE TABLE tool_events_rebuilt (
                    id TEXT PRIMARY KEY,
                    conversation_id TEXT NOT NULL
                        REFERENCES conversations(id) ON DELETE CASCADE,
                    request_id TEXT,
                    plugin_id TEXT NOT NULL,
                    component_id TEXT NOT NULL,
                    action_id TEXT NOT NULL,
                    status TEXT NOT NULL CHECK(status IN (
                        'pending', 'awaiting_approval', 'running',
                        'completed', 'failed', 'cancelled', 'interrupted'
                    )),
                    arguments_json TEXT NOT NULL,
                    result_json TEXT,
                    error_json TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    is_backup INTEGER NOT NULL DEFAULT 0 CHECK(is_backup IN (0, 1))
                )
                """
            )
            backup_expression = "event.is_backup" if has_backup_flag else "0"
            connection.execute(
                f"""
                INSERT INTO tool_events_rebuilt(
                    id, conversation_id, request_id, plugin_id, component_id,
                    action_id, status, arguments_json, result_json, error_json,
                    created_at, updated_at, is_backup
                )
                SELECT event.id, event.conversation_id, event.request_id,
                       event.plugin_id, event.component_id, event.action_id,
                       event.status, event.arguments_json, event.result_json,
                       event.error_json, event.created_at, event.updated_at,
                       {backup_expression}
                FROM tool_events AS event
                INNER JOIN conversations AS conversation
                    ON conversation.id = event.conversation_id
                """
            )
            connection.execute("DROP TABLE tool_events")
            connection.execute(
                "ALTER TABLE tool_events_rebuilt RENAME TO tool_events"
            )
        else:
            # Also clean records left behind by any historical connection that
            # wrote with SQLite foreign-key enforcement disabled.
            connection.execute(
                """
                DELETE FROM tool_events
                WHERE NOT EXISTS (
                    SELECT 1 FROM conversations
                    WHERE conversations.id = tool_events.conversation_id
                )
                """
            )

        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS tool_events_conversation_order
            ON tool_events(conversation_id, created_at, id)
            """
        )
        connection.execute(
            """
            CREATE INDEX IF NOT EXISTS tool_events_request
            ON tool_events(request_id, conversation_id)
            """
        )

    @staticmethod
    def _validate_title(title: str) -> str:
        if not isinstance(title, str):
            raise TypeError("Conversation title must be a string.")
        title = title.strip()
        if not title or len(title) > 200:
            raise ValueError("Conversation title must contain 1 to 200 characters.")
        return title

    @staticmethod
    def _strip_private_reasoning(content: Any) -> Any:
        """Remove internal reasoning channels before assistant content is persisted."""
        private_fields = {
            "reasoning_content",
            "reasoning_text",
            "reasoning",
            "thinking",
        }
        if isinstance(content, dict):
            return {
                key: ConversationDatabase._strip_private_reasoning(value)
                for key, value in content.items()
                if key not in private_fields
            }
        if isinstance(content, list):
            return [
                ConversationDatabase._strip_private_reasoning(value)
                for value in content
            ]
        return content

    @staticmethod
    def _serialize_content(content: Any) -> str:
        if not isinstance(content, (str, list, dict)):
            raise TypeError("Message content must be text or a JSON object/array.")

        def reject_ephemeral_image_data(value: Any) -> None:
            if isinstance(value, dict):
                image_part = value.get("type") in {
                    "image", "image_url", "image_attachment"
                }
                for key, item in value.items():
                    normalized_key = str(key).lower()
                    if normalized_key in {"base64", "base64_data", "data_url"}:
                        raise ValueError(
                            "Inline image payloads must be stored as managed attachments."
                        )
                    if (
                        image_part
                        and normalized_key in {
                            "url", "src", "image_url", "path", "file_path", "image_path"
                        }
                        and isinstance(item, str)
                    ):
                        raise ValueError(
                            "Image messages must reference managed attachments, not URLs or filesystem paths."
                        )
                    if (
                        normalized_key in {"url", "src", "image_url"}
                        and isinstance(item, str)
                        and item.lstrip().lower().startswith("data:image/")
                    ):
                        raise ValueError(
                            "Image data URLs cannot be stored in conversation messages."
                        )
                    reject_ephemeral_image_data(item)
            elif isinstance(value, list):
                for item in value:
                    reject_ephemeral_image_data(item)

        if not isinstance(content, str):
            reject_ephemeral_image_data(content)
        try:
            return json.dumps(
                content,
                ensure_ascii=False,
                separators=(",", ":"),
                allow_nan=False,
            )
        except (TypeError, ValueError) as exc:
            raise ValueError("Message content must contain valid JSON values.") from exc

    @staticmethod
    def _serialize_generation_options(options: dict[str, Any] | None) -> str | None:
        """Validate and serialize only the public options needed to retry a turn."""
        if options is None:
            return None
        if not isinstance(options, dict):
            raise TypeError("Generation options must be an object.")
        allowed = {
            "model", "max_tokens", "temperature", "top_p", "thinking",
            "reasoning_budget_tokens", "stop", "timeout", "force",
        }
        if set(options) - allowed:
            raise ValueError("Generation options contain unsupported fields.")
        normalized: dict[str, Any] = {}
        if "model" in options:
            model = options["model"]
            if not isinstance(model, str) or not model.strip() or len(model) > 200:
                raise ValueError("Generation option model must be a non-empty name.")
            normalized["model"] = model.strip()
        if "max_tokens" in options:
            value = options["max_tokens"]
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ValueError("Generation option max_tokens must be a positive integer.")
            normalized["max_tokens"] = value
        if "temperature" in options:
            value = options["temperature"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 <= float(value) <= 2:
                raise ValueError("Generation option temperature must be a finite number between 0 and 2.")
            normalized["temperature"] = float(value)
        if "top_p" in options:
            value = options["top_p"]
            if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)) or not 0 < float(value) <= 1:
                raise ValueError("Generation option top_p must be a finite number between 0 and 1.")
            normalized["top_p"] = float(value)
        if "thinking" in options:
            if not isinstance(options["thinking"], bool):
                raise ValueError("Generation option thinking must be boolean.")
            normalized["thinking"] = options["thinking"]
        if "reasoning_budget_tokens" in options:
            value = options["reasoning_budget_tokens"]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise ValueError(
                    "Generation option reasoning_budget_tokens must be a non-negative integer."
                )
            normalized["reasoning_budget_tokens"] = value
        if "stop" in options:
            stop = options["stop"]
            if stop is not None and (
                not isinstance(stop, list)
                or not all(isinstance(item, str) and item for item in stop)
            ):
                raise ValueError("Generation option stop must be a list of non-empty strings or null.")
            normalized["stop"] = stop
        if "timeout" in options:
            timeout = options["timeout"]
            if timeout is not None and (
                isinstance(timeout, bool)
                or not isinstance(timeout, (int, float))
                or not math.isfinite(float(timeout))
                or float(timeout) <= 0
            ):
                raise ValueError("Generation option timeout must be a positive finite number or null.")
            normalized["timeout"] = float(timeout) if timeout is not None else None
        if "force" in options:
            if not isinstance(options["force"], bool):
                raise ValueError("Generation option force must be boolean.")
            normalized["force"] = options["force"]
        return json.dumps(normalized, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    @staticmethod
    def _serialize_retry_context(context: dict[str, Any] | None) -> str | None:
        """Validate the exact user-selected context needed to replay a turn."""
        if context is None:
            return None
        if not isinstance(context, dict) or set(context) != {
            "client_message_ids", "image_context_attachment_ids"
        }:
            raise ValueError("Retry context must contain selected message and image attachment IDs.")
        client_ids = context["client_message_ids"]
        image_ids = context["image_context_attachment_ids"]
        if (
            not isinstance(client_ids, list)
            or not client_ids
            or len(client_ids) > 128
            or any(
                not isinstance(item, str) or not item.strip() or len(item) > 128
                for item in client_ids
            )
            or len(set(client_ids)) != len(client_ids)
        ):
            raise ValueError("Retry context message IDs must be a non-empty unique list.")
        if image_ids is not None and (
            not isinstance(image_ids, list)
            or len(image_ids) > 20
            or any(
                not isinstance(item, str)
                or len(item) != 32
                or any(char not in "0123456789abcdef" for char in item)
                for item in image_ids
            )
            or len(set(image_ids)) != len(image_ids)
        ):
            raise ValueError("Retry context image IDs must be a unique list of valid attachment IDs.")
        return json.dumps(
            {
                "client_message_ids": list(client_ids),
                "image_context_attachment_ids": (
                    list(image_ids) if image_ids is not None else None
                ),
            },
            ensure_ascii=False,
            separators=(",", ":"),
            allow_nan=False,
        )

    @staticmethod
    def _serialize_generation_metadata(metadata: dict[str, Any] | None) -> str | None:
        """Validate and serialize versioned metrics for a completed assistant response."""
        if metadata is None:
            return None
        if not isinstance(metadata, dict):
            raise TypeError("Generation metadata must be an object.")
        legacy_fields = {
            "version", "elapsed_seconds", "completion_tokens", "tokens_per_second"
        }
        current_fields = legacy_fields | {"reasoning_tokens"}
        if set(metadata) not in (legacy_fields, current_fields):
            raise ValueError("Generation metadata contains unsupported or missing fields.")
        if isinstance(metadata.get("version"), bool) or not isinstance(metadata.get("version"), int) or metadata.get("version") != 1:
            raise ValueError("Generation metadata version must be 1.")
        normalized: dict[str, Any] = {"version": 1}
        elapsed = metadata.get("elapsed_seconds")
        if elapsed is not None:
            if (
                isinstance(elapsed, bool)
                or not isinstance(elapsed, (int, float))
                or not math.isfinite(float(elapsed))
                or float(elapsed) < 0
            ):
                raise ValueError("Generation metadata elapsed_seconds must be finite and non-negative.")
            normalized["elapsed_seconds"] = float(elapsed)
        else:
            normalized["elapsed_seconds"] = None
        tokens = metadata.get("completion_tokens")
        if tokens is not None:
            if isinstance(tokens, bool) or not isinstance(tokens, int) or tokens < 0:
                raise ValueError("Generation metadata completion_tokens must be a non-negative integer.")
        normalized["completion_tokens"] = tokens
        reasoning_tokens = metadata.get("reasoning_tokens")
        if reasoning_tokens is not None and (
            isinstance(reasoning_tokens, bool)
            or not isinstance(reasoning_tokens, int)
            or reasoning_tokens < 0
        ):
            raise ValueError("Generation metadata reasoning_tokens must be a non-negative integer.")
        if "reasoning_tokens" in metadata:
            normalized["reasoning_tokens"] = reasoning_tokens
        rate = metadata.get("tokens_per_second")
        if rate is not None:
            if (
                isinstance(rate, bool)
                or not isinstance(rate, (int, float))
                or not math.isfinite(float(rate))
                or float(rate) < 0
            ):
                raise ValueError("Generation metadata tokens_per_second must be finite and non-negative.")
            normalized["tokens_per_second"] = float(rate)
        else:
            normalized["tokens_per_second"] = None
        metric_fields = ["elapsed_seconds", "completion_tokens", "tokens_per_second"]
        if "reasoning_tokens" in normalized:
            metric_fields.append("reasoning_tokens")
        if all(normalized[field] is None for field in metric_fields):
            raise ValueError("Generation metadata must contain at least one metric.")
        return json.dumps(normalized, ensure_ascii=False, separators=(",", ":"), allow_nan=False)

    @staticmethod
    def _serialize_tool_protocol(messages: list[dict[str, Any]] | None) -> str | None:
        """Validate and serialize the native Tool-call exchange for one assistant answer."""
        if messages is None:
            return None
        if not isinstance(messages, list):
            raise TypeError("Tool protocol must be a list of messages.")
        normalized: list[dict[str, Any]] = []
        for message in messages:
            if not isinstance(message, dict) or message.get("role") not in {"assistant", "tool"}:
                raise ValueError("Tool protocol messages must have assistant or tool roles.")
            if message["role"] == "assistant":
                calls = message.get("tool_calls")
                if (
                    message.get("content") is not None
                    or not isinstance(calls, list)
                    or len(calls) != 1
                ):
                    raise ValueError("Tool protocol assistant messages must contain one native call.")
                call = calls[0]
                function = call.get("function") if isinstance(call, dict) else None
                if (
                    not isinstance(call, dict)
                    or call.get("type") != "function"
                    or not isinstance(call.get("id"), str)
                    or not call["id"]
                    or not isinstance(function, dict)
                    or not isinstance(function.get("name"), str)
                    or not function["name"]
                    or not isinstance(function.get("arguments"), str)
                ):
                    raise ValueError("Tool protocol assistant call is invalid.")
                normalized.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": [{
                        "id": call["id"],
                        "type": "function",
                        "function": {
                            "name": function["name"],
                            "arguments": function["arguments"],
                        },
                    }],
                })
            else:
                if (
                    not isinstance(message.get("tool_call_id"), str)
                    or not message["tool_call_id"]
                    or not isinstance(message.get("content"), str)
                    or not message["content"]
                ):
                    raise ValueError("Tool protocol result messages are invalid.")
                normalized.append({
                    "role": "tool",
                    "tool_call_id": message["tool_call_id"],
                    "content": message["content"],
                })
        encoded = json.dumps(
            normalized, ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
        if len(encoded.encode("utf-8")) > 1024 * 1024:
            raise ValueError("Tool protocol exceeds the 1 MiB storage limit.")
        return encoded

    @staticmethod
    def _attachment_references(content: Any, attachment_id: str) -> list[dict[str, Any]]:
        found: list[dict[str, Any]] = []

        def visit(value: Any) -> None:
            if isinstance(value, dict):
                if value.get("type") == "image_attachment" and value.get("attachment_id") == attachment_id:
                    found.append(value)
                for item in value.values():
                    visit(item)
            elif isinstance(value, list):
                for item in value:
                    visit(item)

        visit(content)
        return found

    @staticmethod
    def _attachment_ids(content: Any) -> set[str]:
        found: set[str] = set()

        def visit(value: Any) -> None:
            if isinstance(value, dict):
                if value.get("type") == "image_attachment":
                    attachment_id = value.get("attachment_id")
                    if (
                        not isinstance(attachment_id, str)
                        or len(attachment_id) != 32
                        or any(char not in "0123456789abcdef" for char in attachment_id)
                    ):
                        raise ValueError("Image attachment reference has an invalid ID.")
                    found.add(attachment_id)
                for item in value.values():
                    visit(item)
            elif isinstance(value, list):
                for item in value:
                    visit(item)

        visit(content)
        return found

    @staticmethod
    def _conversation(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "title": row["title"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "pinned": bool(row["pinned"]) if "pinned" in row.keys() else False,
            "parent_conversation_id": row["parent_conversation_id"] if "parent_conversation_id" in row.keys() else None,
            "forked_from_message_id": row["forked_from_message_id"] if "forked_from_message_id" in row.keys() else None,
            "context_generation": row["context_generation"] if "context_generation" in row.keys() else 0,
            **(
                {"message_count": row["message_count"]}
                if "message_count" in row.keys()
                else {}
            ),
        }

    @staticmethod
    def _message(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "conversation_id": row["conversation_id"],
            "position": row["position"],
            "role": row["role"],
            "content": json.loads(row["content_json"]),
            "created_at": row["created_at"],
            "request_id": row["request_id"],
            "client_message_id": row["client_message_id"],
            "generation_options": (
                json.loads(row["generation_options_json"])
                if "generation_options_json" in row.keys() and row["generation_options_json"] is not None
                else None
            ),
            "generation_metadata": (
                json.loads(row["generation_metadata_json"])
                if "generation_metadata_json" in row.keys() and row["generation_metadata_json"] is not None
                else None
            ),
            "retry_context": (
                json.loads(row["retry_context_json"])
                if "retry_context_json" in row.keys() and row["retry_context_json"] is not None
                else None
            ),
            "tool_protocol": (
                json.loads(row["tool_protocol_json"])
                if "tool_protocol_json" in row.keys() and row["tool_protocol_json"] is not None
                else None
            ),
        }

    def create_conversation(
        self,
        title: str = "New chat",
        *,
        conversation_id: str | None = None,
        pinned: bool = False,
    ) -> dict[str, Any]:
        title = self._validate_title(title)
        if not isinstance(pinned, bool):
            raise TypeError("Pinned state must be a boolean.")
        conversation_id = conversation_id or uuid.uuid4().hex
        if not isinstance(conversation_id, str) or not conversation_id.strip():
            raise ValueError("Conversation ID must be a non-empty string.")
        now = time.time()
        with self._connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    INSERT INTO conversations(id, title, created_at, updated_at, pinned)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (conversation_id, title, now, now, int(pinned)),
                )
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise ValueError("Conversation ID already exists.") from exc
        return {
            "id": conversation_id,
            "title": title,
            "created_at": now,
            "updated_at": now,
            "pinned": pinned,
        }

    def list_conversations(
        self, *, limit: int = 50, offset: int = 0,
        exclude_ids: tuple[str, ...] = (),
    ) -> dict[str, Any]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 200:
            raise ValueError("Conversation limit must be between 1 and 200.")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("Conversation offset must be a non-negative integer.")
        if not isinstance(exclude_ids, tuple) or any(
            not isinstance(value, str) or not value for value in exclude_ids
        ):
            raise ValueError("Excluded conversation IDs must be a tuple of non-empty strings.")
        exclusion = ""
        parameters: tuple[Any, ...] = ()
        if exclude_ids:
            exclusion = " WHERE id NOT IN (" + ",".join("?" for _ in exclude_ids) + ")"
            parameters = tuple(exclude_ids)
        with self._connection() as connection:
            total = connection.execute(
                "SELECT COUNT(*) FROM conversations" + exclusion,
                parameters,
            ).fetchone()[0]
            rows = connection.execute(
                """
                SELECT c.*, (
                    SELECT COUNT(*) FROM messages m
                    WHERE m.conversation_id = c.id AND m.is_backup = 0
                ) AS message_count
                FROM conversations c
                """
                + exclusion.replace("id NOT IN", "c.id NOT IN")
                + """
                ORDER BY c.pinned DESC, c.updated_at DESC, c.id
                LIMIT ? OFFSET ?
                """,
                (*parameters, limit, offset),
            ).fetchall()
        return {
            "data": [self._conversation(row) for row in rows],
            "pagination": {
                "limit": limit,
                "offset": offset,
                "total": total,
                "has_more": offset + len(rows) < total,
            },
        }

    def get_conversation(self, conversation_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if row is None:
                raise ConversationNotFoundError("Conversation not found.")
            messages = connection.execute(
                """
                SELECT * FROM messages
                WHERE conversation_id = ? AND is_backup = 0
                ORDER BY position ASC
                """,
                (conversation_id,),
            ).fetchall()
            backup = connection.execute(
                "SELECT marker_message_id FROM conversation_backups WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            tool_events = connection.execute(
                """
                SELECT * FROM tool_events
                WHERE conversation_id = ? AND is_backup = 0
                ORDER BY created_at, id
                """,
                (conversation_id,),
            ).fetchall()
            backup_tool_events = connection.execute(
                """
                SELECT * FROM tool_events
                WHERE conversation_id = ? AND is_backup = 1
                ORDER BY created_at, id
                """,
                (conversation_id,),
            ).fetchall()
        result = self._conversation(row)
        result["messages"] = [self._message(message) for message in messages]
        result["tool_events"] = [self._tool_event(event) for event in tool_events]
        result["backup_tool_events"] = [
            self._tool_event(event) for event in backup_tool_events
        ]
        result["backup_marker_message_id"] = backup["marker_message_id"] if backup else None
        result["has_backup"] = backup is not None
        return result

    def update_title(self, conversation_id: str, title: str) -> dict[str, Any]:
        title = self._validate_title(title)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE conversations
                SET title = ?
                WHERE id = ?
                """,
                (title, conversation_id),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                raise ConversationNotFoundError("Conversation not found.")
            row = connection.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            connection.commit()
        return self._conversation(row)

    def set_pinned(self, conversation_id: str, pinned: bool) -> dict[str, Any]:
        """Persist a conversation's pinned state without changing its recency."""
        if not isinstance(pinned, bool):
            raise TypeError("Pinned state must be a boolean.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "UPDATE conversations SET pinned = ? WHERE id = ?",
                (int(pinned), conversation_id),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                raise ConversationNotFoundError("Conversation not found.")
            row = connection.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            connection.commit()
        return self._conversation(row)

    def append_message(
        self,
        conversation_id: str,
        role: str,
        content: Any,
        *,
        request_id: str | int | None = None,
        client_message_id: str | None = None,
        generation_options: dict[str, Any] | None = None,
        generation_metadata: dict[str, Any] | None = None,
        retry_context: dict[str, Any] | None = None,
        tool_protocol: list[dict[str, Any]] | None = None,
        insert_after_request_id: str | int | None = None,
    ) -> dict[str, Any]:
        if not isinstance(role, str) or role not in self.MESSAGE_ROLES:
            raise ValueError("Unsupported conversation message role.")
        if role == "assistant":
            content = self._strip_private_reasoning(content)
        content_json = self._serialize_content(content)
        generation_options_json = self._serialize_generation_options(generation_options)
        generation_metadata_json = self._serialize_generation_metadata(generation_metadata)
        retry_context_json = self._serialize_retry_context(retry_context)
        tool_protocol_json = self._serialize_tool_protocol(tool_protocol)
        if tool_protocol_json is not None and role != "assistant":
            raise ValueError("Tool protocol may be stored only on assistant messages.")
        if generation_options_json is not None and role != "user":
            raise ValueError("Generation options may be stored only on user messages.")
        if generation_metadata_json is not None and role != "assistant":
            raise ValueError("Generation metadata may be stored only on assistant messages.")
        if retry_context_json is not None and role != "user":
            raise ValueError("Retry context may be stored only on user messages.")
        if generation_metadata_json is not None:
            parsed_content = json.loads(content_json)
            if isinstance(parsed_content, dict) and parsed_content.get("status") is not None:
                raise ValueError("Generation metadata may be stored only for completed assistant responses.")
        if request_id is not None:
            request_id = str(request_id)
            if not request_id:
                raise ValueError("Request ID cannot be empty.")
        if client_message_id is not None and (
            not isinstance(client_message_id, str)
            or not client_message_id.strip()
            or len(client_message_id) > 128
        ):
            raise ValueError("Client message ID must contain 1 to 128 characters.")

        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            conversation = connection.execute(
                "SELECT updated_at FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conversation is None:
                connection.rollback()
                raise ConversationNotFoundError("Conversation not found.")

            for attachment_id in self._attachment_ids(content):
                attachment = connection.execute(
                    """
                    SELECT mime_type, size_bytes, sha256 FROM attachments
                    WHERE id = ? AND conversation_id = ?
                    """,
                    (attachment_id, conversation_id),
                ).fetchone()
                if attachment is None:
                    connection.rollback()
                    raise ValueError(
                        "Message references an attachment that does not belong to this conversation."
                    )
                references = self._attachment_references(content, attachment_id)
                if not references or any(
                    reference.get(field) != attachment[field]
                    for reference in references
                    for field in ("mime_type", "size_bytes", "sha256")
                ):
                    connection.rollback()
                    raise ValueError("Message attachment metadata does not match stored metadata.")

            if client_message_id is not None:
                existing = connection.execute(
                    """
                    SELECT * FROM messages
                    WHERE conversation_id = ? AND client_message_id = ?
                    """,
                    (conversation_id, client_message_id),
                ).fetchone()
                if existing is not None:
                    if existing["is_backup"]:
                        connection.rollback()
                        raise ConversationOperationConflictError(
                            "This client message belongs to a preserved conversation backup."
                        )
                    if (
                        existing["role"] != role
                        or existing["content_json"] != content_json
                        or existing["generation_options_json"] != generation_options_json
                        or (
                            existing["retry_context_json"] is not None
                            and retry_context_json is not None
                            and existing["retry_context_json"] != retry_context_json
                        )
                    ):
                        connection.rollback()
                        raise ValueError(
                            "Client message ID was already used for different content."
                        )
                    existing_metadata = existing["generation_metadata_json"]
                    if (
                        existing_metadata is not None
                        and generation_metadata_json is not None
                        and existing_metadata != generation_metadata_json
                    ):
                        connection.rollback()
                        raise ValueError(
                            "Client message ID was already used with different generation metadata."
                        )
                    if existing["retry_context_json"] is None and retry_context_json is not None:
                        connection.execute(
                            "UPDATE messages SET retry_context_json = ? WHERE id = ?",
                            (retry_context_json, existing["id"]),
                        )
                        existing = connection.execute(
                            "SELECT * FROM messages WHERE id = ?", (existing["id"],)
                        ).fetchone()
                    if existing_metadata is None and generation_metadata_json is not None:
                        connection.execute(
                            "UPDATE messages SET generation_metadata_json = ? WHERE id = ?",
                            (generation_metadata_json, existing["id"]),
                        )
                        existing = connection.execute(
                            "SELECT * FROM messages WHERE id = ?", (existing["id"],)
                        ).fetchone()
                    existing_protocol = existing["tool_protocol_json"]
                    if (
                        existing_protocol is not None
                        and tool_protocol_json is not None
                        and existing_protocol != tool_protocol_json
                    ):
                        connection.rollback()
                        raise ValueError(
                            "Client message ID was already used with different Tool protocol."
                        )
                    if existing_protocol is None and tool_protocol_json is not None:
                        connection.execute(
                            "UPDATE messages SET tool_protocol_json = ? WHERE id = ?",
                            (tool_protocol_json, existing["id"]),
                        )
                        existing = connection.execute(
                            "SELECT * FROM messages WHERE id = ?", (existing["id"],)
                        ).fetchone()
                    connection.commit()
                    return self._message(existing)

            if insert_after_request_id is not None:
                anchor_request_id = str(insert_after_request_id)
                anchor = connection.execute(
                    """
                    SELECT message.position FROM messages AS message
                    LEFT JOIN message_requests AS request_link
                        ON request_link.message_id = message.id
                    WHERE message.conversation_id = ?
                        AND message.is_backup = 0
                        AND message.role = 'user'
                        AND (
                            message.request_id = ?
                            OR request_link.request_id = ?
                        )
                    ORDER BY message.position LIMIT 1
                    """,
                    (conversation_id, anchor_request_id, anchor_request_id),
                ).fetchone()
                if anchor is None:
                    connection.rollback()
                    raise ConversationNotFoundError(
                        "The user turn for this inference response no longer exists."
                    )
                position = int(anchor["position"]) + 1
                # A retried turn can have more than one assistant outcome.
                # Keep each later attempt after the earlier outcome(s), while
                # still placing the complete turn before the next user prompt.
                while True:
                    following = connection.execute(
                        """
                        SELECT position, role FROM messages
                        WHERE conversation_id = ? AND position = ? AND is_backup = 0
                        """,
                        (conversation_id, position),
                    ).fetchone()
                    if following is None or following["role"] != "assistant":
                        break
                    position = int(following["position"]) + 1
                # Move later rows above the current maximum first. Negative
                # temporary positions are forbidden by the schema CHECK
                # constraint, and shifting in place can collide with the
                # UNIQUE(conversation_id, position) constraint.
                max_position = connection.execute(
                    """
                    SELECT COALESCE(MAX(position), -1)
                    FROM messages WHERE conversation_id = ?
                    """,
                    (conversation_id,),
                ).fetchone()[0]
                offset = int(max_position) + 2
                connection.execute(
                    """
                    UPDATE messages SET position = position + ?
                    WHERE conversation_id = ? AND position >= ?
                    """,
                    (offset, conversation_id, position),
                )
                connection.execute(
                    """
                    UPDATE messages SET position = position - ? + 1
                    WHERE conversation_id = ? AND position >= ?
                    """,
                    (offset, conversation_id, position + offset),
                )
                backup = connection.execute(
                    "SELECT start_position, position_offset FROM conversation_backups WHERE conversation_id = ?",
                    (conversation_id,),
                ).fetchone()
                if backup is not None:
                    if position <= backup["start_position"]:
                        connection.execute(
                            "UPDATE conversation_backups SET start_position = start_position + 1 WHERE conversation_id = ?",
                            (conversation_id,),
                        )
                    elif position <= backup["start_position"] + backup["position_offset"]:
                        connection.execute(
                            "UPDATE conversation_backups SET position_offset = position_offset + 1 WHERE conversation_id = ?",
                            (conversation_id,),
                        )
            else:
                position = connection.execute(
                    """
                    SELECT COALESCE(MAX(position), -1) + 1
                    FROM messages WHERE conversation_id = ?
                    """,
                    (conversation_id,),
                ).fetchone()[0]
            message_id = uuid.uuid4().hex
            created_at = time.time()
            connection.execute(
                """
                INSERT INTO messages(
                    id, conversation_id, position, role, content_json,
                    created_at, request_id, client_message_id, generation_options_json,
                    generation_metadata_json, retry_context_json, tool_protocol_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    message_id,
                    conversation_id,
                    position,
                    role,
                    content_json,
                    created_at,
                    request_id,
                    client_message_id,
                    generation_options_json,
                    generation_metadata_json,
                    retry_context_json,
                    tool_protocol_json,
                ),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (max(created_at, conversation["updated_at"]), conversation_id),
            )
            row = connection.execute(
                "SELECT * FROM messages WHERE id = ?",
                (message_id,),
            ).fetchone()
            connection.commit()
        return self._message(row)

    def append_assistant_response(
        self,
        conversation_id: str,
        content: Any,
        *,
        request_id: str | int,
        client_message_id: str | None = None,
        generation_metadata: dict[str, Any] | None = None,
        tool_protocol: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """Insert a request outcome directly after its originating user turn."""
        return self.append_message(
            conversation_id,
            "assistant",
            content,
            request_id=request_id,
            client_message_id=client_message_id or f"assistant-request-{request_id}",
            generation_metadata=generation_metadata,
            tool_protocol=tool_protocol,
            insert_after_request_id=request_id,
        )

    @classmethod
    def _eligible_branch_prefix(
        cls, messages: list[dict[str, Any]], target_index: int
    ) -> list[dict[str, Any]]:
        """Mirror the conversation API's existing history-recovery rules."""
        prefix = messages[:target_index]
        eligible: list[dict[str, Any]] = []
        for index, original in enumerate(prefix):
            message = dict(original)
            role = message["role"]
            content = message["content"]
            if role == "user":
                if index + 1 >= len(prefix) or prefix[index + 1]["role"] != "assistant":
                    continue
                following_content = prefix[index + 1]["content"]
                if isinstance(following_content, dict):
                    outcome = following_content.get("status")
                    partial_text = following_content.get("partial_text", "")
                    unanswered = (
                        outcome in {"incomplete", "interrupted"}
                        or (
                            outcome in {"failed", "cancelled"}
                            and not (
                                isinstance(partial_text, str)
                                and partial_text.strip()
                            )
                        )
                    )
                    if unanswered:
                        continue
            if role == "assistant" and isinstance(content, dict):
                outcome = content.get("status")
                if outcome == "incomplete":
                    continue
                if outcome in {"failed", "cancelled", "interrupted"}:
                    message["content"] = content.get("partial_text", "")
                elif isinstance(content.get("text"), str):
                    message["content"] = content["text"]
            if role == "assistant" and not (
                isinstance(message["content"], str)
                and message["content"].strip()
            ):
                continue
            eligible.append(message)
        return eligible

    @staticmethod
    def replace_message_text(content: Any, text: str) -> Any:
        """Replace only prompt text while retaining trusted attachment snapshots."""
        if not isinstance(text, str):
            raise TypeError("Edited prompt text must be a string.")
        if isinstance(content, str):
            return text
        if not isinstance(content, list):
            raise ValueError("The saved prompt content cannot be edited.")
        result: list[Any] = []
        inserted_text = False
        for part in content:
            if isinstance(part, dict) and part.get("type") == "text":
                if text and not inserted_text:
                    result.append({"type": "text", "text": text})
                    inserted_text = True
                continue
            result.append(dict(part) if isinstance(part, dict) else part)
        if text and not inserted_text:
            result.insert(0, {"type": "text", "text": text})
        return result

    @staticmethod
    def _replace_attachment_references(
        content: Any, attachment_ids: dict[str, str]
    ) -> Any:
        if isinstance(content, list):
            return [
                ConversationDatabase._replace_attachment_references(item, attachment_ids)
                for item in content
            ]
        if isinstance(content, dict):
            result = {
                key: ConversationDatabase._replace_attachment_references(value, attachment_ids)
                for key, value in content.items()
            }
            if result.get("type") == "image_attachment":
                old_id = result.get("attachment_id")
                if old_id not in attachment_ids:
                    raise ValueError("A branch message references an attachment that was not cloned.")
                result["attachment_id"] = attachment_ids[old_id]
            return result
        return content

    def get_conversation_branch_by_operation(
        self,
        operation_id: str,
        source_conversation_id: str,
        source_message_id: str,
        operation: str,
        request_fingerprint: str | None = None,
    ) -> dict[str, Any] | None:
        """Return an existing idempotent branch without touching source files."""
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT branch_conversation_id, source_conversation_id,
                    source_message_id, operation, request_fingerprint
                FROM conversation_fork_operations
                WHERE operation_id = ?
                """,
                (operation_id,),
            ).fetchone()
            if row is None:
                return None
            if (
                row["source_conversation_id"] != source_conversation_id
                or row["source_message_id"] != source_message_id
                or row["operation"] != operation
            ):
                raise ConversationOperationConflictError(
                    "Branch operation ID was already used for a different source or action."
                )
            if (
                request_fingerprint is not None
                and row["request_fingerprint"] is not None
                and row["request_fingerprint"] != request_fingerprint
            ):
                raise ConversationOperationConflictError(
                    "Branch operation ID was already used for different request content or settings."
                )
            branch_row = connection.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (row["branch_conversation_id"],),
            ).fetchone()
            if branch_row is None:
                raise ConversationDatabaseError("The previously created branch is unavailable.")
            branch_messages = connection.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY position",
                (branch_row["id"],),
            ).fetchall()
        result = self._conversation(branch_row)
        result["messages"] = [self._message(message) for message in branch_messages]
        result["duplicate"] = True
        return result

    def create_conversation_branch(
        self,
        source_conversation_id: str,
        source_message_id: str,
        *,
        operation: str,
        operation_id: str,
        replacement_content: Any | None = None,
        cloned_attachments: list[dict[str, Any]] | None = None,
        include_target_message: bool = True,
        generation_options_override: dict[str, Any] | None = None,
        content_overrides: dict[str, Any] | None = None,
        request_fingerprint: str | None = None,
    ) -> dict[str, Any]:
        """Atomically create an idempotent branch from an eligible message prefix.

        Attachment files must be staged by AttachmentStore before this call.
        Each cloned attachment item contains source_id, id, storage_key,
        mime_type, size_bytes, and sha256. The caller removes staged files if
        this transaction fails or returns an existing idempotent result.
        """
        if operation not in {"edit", "assistant"}:
            raise ValueError("Branch operation must be edit or assistant.")
        if (
            not isinstance(operation_id, str)
            or not operation_id.strip()
            or len(operation_id) > 128
        ):
            raise ValueError("Branch operation ID must contain 1 to 128 characters.")
        if not isinstance(source_conversation_id, str) or not source_conversation_id:
            raise ValueError("Source conversation ID is required.")
        if not isinstance(source_message_id, str) or not source_message_id:
            raise ValueError("Source message ID is required.")
        if not isinstance(include_target_message, bool):
            raise TypeError("include_target_message must be a boolean.")
        if request_fingerprint is not None and (
            not isinstance(request_fingerprint, str)
            or len(request_fingerprint) != 64
            or any(char not in "0123456789abcdef" for char in request_fingerprint)
        ):
            raise ValueError("Branch request fingerprint must be a SHA-256 hex digest.")
        if content_overrides is not None and not isinstance(content_overrides, dict):
            raise TypeError("Branch content overrides must be an object.")
        content_overrides = content_overrides or {}
        cloned_attachments = cloned_attachments or []
        if not isinstance(cloned_attachments, list):
            raise TypeError("Cloned attachments must be a list.")

        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing_operation = connection.execute(
                "SELECT branch_conversation_id, source_conversation_id, source_message_id, operation, request_fingerprint FROM conversation_fork_operations WHERE operation_id = ?",
                (operation_id,),
            ).fetchone()
            if existing_operation is not None:
                if (
                    existing_operation["source_conversation_id"] != source_conversation_id
                    or existing_operation["source_message_id"] != source_message_id
                    or existing_operation["operation"] != operation
                ):
                    connection.rollback()
                    raise ConversationOperationConflictError(
                        "Branch operation ID was already used for a different source or action."
                    )
                if (
                    request_fingerprint is not None
                    and existing_operation["request_fingerprint"] is not None
                    and existing_operation["request_fingerprint"] != request_fingerprint
                ):
                    connection.rollback()
                    raise ConversationOperationConflictError(
                        "Branch operation ID was already used for different request content or settings."
                    )
                branch_row = connection.execute(
                    "SELECT * FROM conversations WHERE id = ?",
                    (existing_operation["branch_conversation_id"],),
                ).fetchone()
                if branch_row is None:
                    connection.rollback()
                    raise ConversationDatabaseError("The previously created branch is unavailable.")
                branch_messages = connection.execute(
                    "SELECT * FROM messages WHERE conversation_id = ? ORDER BY position",
                    (branch_row["id"],),
                ).fetchall()
                connection.commit()
                result = self._conversation(branch_row)
                result["messages"] = [self._message(row) for row in branch_messages]
                result["duplicate"] = True
                return result

            source_row = connection.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (source_conversation_id,),
            ).fetchone()
            if source_row is None:
                connection.rollback()
                raise ConversationNotFoundError("Source conversation not found.")
            source_rows = connection.execute(
                "SELECT * FROM messages WHERE conversation_id = ? AND is_backup = 0 ORDER BY position",
                (source_conversation_id,),
            ).fetchall()
            source_messages = [self._message(row) for row in source_rows]
            source_message_ids = {message["id"] for message in source_messages}
            if set(content_overrides) - source_message_ids:
                connection.rollback()
                raise ValueError("A branch content override references an unknown source message.")
            for message in source_messages:
                if message["id"] in content_overrides:
                    if message["role"] != "user":
                        connection.rollback()
                        raise ValueError("Only user-message content may be overridden in a branch.")
                    message["content"] = content_overrides[message["id"]]
            target_index = next(
                (i for i, message in enumerate(source_messages) if message["id"] == source_message_id),
                None,
            )
            expected_role = "user" if operation == "edit" else "assistant"
            if target_index is None or source_messages[target_index]["role"] != expected_role:
                connection.rollback()
                raise ConversationNotFoundError(f"Source {expected_role} message not found.")
            target_message = source_messages[target_index]
            if operation == "edit":
                if replacement_content is None:
                    connection.rollback()
                    raise ValueError("Edited content is required.")
                target_content = replacement_content
            else:
                if replacement_content is not None or not include_target_message:
                    connection.rollback()
                    raise ValueError("Assistant branches must include the selected answer without replacement.")
                target_content = target_message["content"]
            target_content_json = self._serialize_content(target_content)
            target_options_json = self._serialize_generation_options(
                generation_options_override
                if generation_options_override is not None
                else target_message.get("generation_options")
            )

            if operation == "assistant":
                messages_to_copy = self._eligible_branch_prefix(
                    source_messages, target_index + 1
                )
                if not messages_to_copy or messages_to_copy[-1]["id"] != source_message_id:
                    connection.rollback()
                    raise ValueError("The selected assistant answer is not eligible for branching.")
            else:
                prefix = self._eligible_branch_prefix(source_messages, target_index)
                messages_to_copy = (
                    [*prefix, {**target_message, "content": json.loads(target_content_json)}]
                    if include_target_message else list(prefix)
                )
            referenced_ids: set[str] = set()
            for message in messages_to_copy:
                referenced_ids.update(self._attachment_ids(message["content"]))
            attachment_map: dict[str, str] = {}
            cloned_by_source: dict[str, dict[str, Any]] = {}
            for item in cloned_attachments:
                if not isinstance(item, dict):
                    connection.rollback()
                    raise TypeError("Cloned attachment metadata must be objects.")
                source_id = item.get("source_id")
                if not isinstance(source_id, str) or source_id in cloned_by_source:
                    connection.rollback()
                    raise ValueError("Cloned attachment source IDs must be unique.")
                cloned_by_source[source_id] = item
            if referenced_ids != set(cloned_by_source):
                connection.rollback()
                raise ValueError("Cloned attachments do not match the branch message references.")

            branch_id = uuid.uuid4().hex
            now = time.time()
            title_suffix = " (edited)" if operation == "edit" else " (branch)"
            title = self._validate_title((source_row["title"][:200 - len(title_suffix)] + title_suffix))
            connection.execute(
                """
                INSERT INTO conversations(
                    id, title, created_at, updated_at,
                    parent_conversation_id, forked_from_message_id
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (branch_id, title, now, now, source_conversation_id, source_message_id),
            )
            for source_id in sorted(referenced_ids):
                item = cloned_by_source[source_id]
                attachment_id = item.get("id")
                storage_key = item.get("storage_key")
                mime_type = item.get("mime_type")
                size_bytes = item.get("size_bytes")
                sha256 = item.get("sha256")
                if (
                    not isinstance(attachment_id, str)
                    or len(attachment_id) != 32
                    or any(char not in "0123456789abcdef" for char in attachment_id)
                    or storage_key != f"{attachment_id[:2]}/{attachment_id}.bin"
                ):
                    connection.rollback()
                    raise ValueError("Cloned attachment identity or storage key is invalid.")
                source_attachment = connection.execute(
                    "SELECT mime_type, size_bytes, sha256 FROM attachments WHERE id = ? AND conversation_id = ?",
                    (source_id, source_conversation_id),
                ).fetchone()
                if source_attachment is None or any(
                    item.get(field) != source_attachment[field]
                    for field in ("mime_type", "size_bytes", "sha256")
                ):
                    connection.rollback()
                    raise ValueError("A source attachment is missing or its metadata changed.")
                if (
                    item.get("mime_type") not in {"image/jpeg", "image/png", "image/webp"}
                    or isinstance(item.get("size_bytes"), bool)
                    or not isinstance(item.get("size_bytes"), int)
                    or not 1 <= item["size_bytes"] <= 8 * 1024 * 1024
                    or not isinstance(item.get("sha256"), str)
                    or len(item["sha256"]) != 64
                    or any(char not in "0123456789abcdef" for char in item["sha256"])
                ):
                    connection.rollback()
                    raise ValueError("Cloned attachment metadata is invalid.")
                attachment_map[source_id] = attachment_id
                connection.execute(
                    """
                    INSERT INTO attachments(
                        id, conversation_id, storage_key, mime_type,
                        size_bytes, sha256, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (attachment_id, branch_id, storage_key, mime_type, size_bytes, sha256, now),
                )

            for position, message in enumerate(messages_to_copy):
                content = self._replace_attachment_references(
                    message["content"], attachment_map
                )
                content_json = self._serialize_content(content)
                is_target = message["id"] == source_message_id
                connection.execute(
                    """
                    INSERT INTO messages(
                        id, conversation_id, position, role, content_json,
                        created_at, request_id, client_message_id,
                        generation_options_json, generation_metadata_json,
                        retry_context_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uuid.uuid4().hex,
                        branch_id,
                        position,
                        message["role"],
                        content_json,
                        now,
                        None,
                        f"branch-{branch_id}" if is_target and message["role"] == "user" else None,
                        target_options_json if is_target and message["role"] == "user" else (
                            self._serialize_generation_options(message.get("generation_options"))
                            if message["role"] == "user" else None
                        ),
                        self._serialize_generation_metadata(message.get("generation_metadata"))
                        if message["role"] == "assistant" else None,
                        None,  # Branch copies receive newly selected retry context.
                    ),
                )
            connection.execute(
                """
                INSERT INTO conversation_fork_operations(
                    operation_id, source_conversation_id, source_message_id,
                    branch_conversation_id, operation, created_at, request_fingerprint
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    operation_id, source_conversation_id, source_message_id,
                    branch_id, operation, now, request_fingerprint,
                ),
            )
            branch_row = connection.execute(
                "SELECT * FROM conversations WHERE id = ?", (branch_id,)
            ).fetchone()
            branch_rows = connection.execute(
                "SELECT * FROM messages WHERE conversation_id = ? ORDER BY position",
                (branch_id,),
            ).fetchall()
            connection.commit()
        result = self._conversation(branch_row)
        result["messages"] = [self._message(row) for row in branch_rows]
        result["duplicate"] = False
        return result

    @staticmethod
    def _request_ids_for_messages(
        connection: sqlite3.Connection, messages: list[sqlite3.Row]
    ) -> set[str]:
        request_ids = {
            str(message["request_id"])
            for message in messages
            if message["request_id"] is not None
        }
        message_ids = [message["id"] for message in messages]
        if message_ids:
            placeholders = ",".join("?" for _ in message_ids)
            rows = connection.execute(
                f"SELECT request_id FROM message_requests WHERE message_id IN ({placeholders})",
                message_ids,
            ).fetchall()
            request_ids.update(str(row["request_id"]) for row in rows)
        return request_ids

    def edit_message_in_conversation(
        self,
        conversation_id: str,
        message_id: str,
        replacement_content: Any,
        *,
        generation_options: dict[str, Any] | None = None,
        preserve_following_as_backup: bool = False,
    ) -> dict[str, Any]:
        """Edit a user prompt in place, optionally replacing the saved continuation backup."""
        content_json = self._serialize_content(replacement_content)
        options_json = self._serialize_generation_options(generation_options)
        new_client_message_id = "edit-" + uuid.uuid4().hex
        new_message_id = uuid.uuid4().hex
        now = time.time()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            conversation = connection.execute(
                "SELECT id FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if conversation is None:
                connection.rollback()
                raise ConversationNotFoundError("Conversation not found.")
            target = connection.execute(
                """SELECT * FROM messages
                   WHERE id = ? AND conversation_id = ? AND role = 'user' AND is_backup = 0""",
                (message_id, conversation_id),
            ).fetchone()
            if target is None:
                connection.rollback()
                raise ConversationNotFoundError("Active user message not found.")
            following = connection.execute(
                """SELECT * FROM messages
                   WHERE conversation_id = ? AND is_backup = 0 AND position > ?
                   ORDER BY position""",
                (conversation_id, target["position"]),
            ).fetchall()
            if preserve_following_as_backup:
                moved_request_ids = self._request_ids_for_messages(
                    connection, [target, *following]
                )
                # Replacing a backup also replaces every Tool event in it.
                connection.execute(
                    "UPDATE conversations SET context_generation = context_generation + 1 WHERE id = ?",
                    (conversation_id,),
                )
                connection.execute(
                    "DELETE FROM conversation_context_summaries WHERE conversation_id = ?",
                    (conversation_id,),
                )
                connection.execute(
                    "DELETE FROM tool_events WHERE conversation_id = ? AND is_backup = 1",
                    (conversation_id,),
                )
                # The user explicitly chose to clear this continuation again.
                # Keep a single recoverable backup by replacing the previous
                # backup atomically with the currently active continuation.
                connection.execute(
                    "DELETE FROM messages WHERE conversation_id = ? AND is_backup = 1",
                    (conversation_id,),
                )
                connection.execute(
                    "DELETE FROM conversation_backups WHERE conversation_id = ?",
                    (conversation_id,),
                )
                max_position = connection.execute(
                    "SELECT COALESCE(MAX(position), -1) FROM messages WHERE conversation_id = ?",
                    (conversation_id,),
                ).fetchone()[0]
                offset = int(max_position) + 2
                connection.execute(
                    """UPDATE messages
                       SET position = position + ?, is_backup = 1
                       WHERE conversation_id = ? AND is_backup = 0 AND position >= ?""",
                    (offset, conversation_id, target["position"]),
                )
                if moved_request_ids:
                    placeholders = ",".join("?" for _ in moved_request_ids)
                    connection.execute(
                        f"UPDATE tool_events SET is_backup = 1 WHERE conversation_id = ? AND request_id IN ({placeholders})",
                        (conversation_id, *sorted(moved_request_ids)),
                    )
                connection.execute(
                    """INSERT INTO conversation_backups(
                           conversation_id, marker_message_id, start_position,
                           position_offset, created_at
                       ) VALUES (?, ?, ?, ?, ?)""",
                    (conversation_id, new_message_id, target["position"], offset, now),
                )
                connection.execute(
                    """INSERT INTO messages(
                           id, conversation_id, position, role, content_json, created_at,
                           request_id, client_message_id, generation_options_json,
                           generation_metadata_json, is_backup
                       ) VALUES (?, ?, ?, 'user', ?, ?, NULL, ?, ?, NULL, 0)""",
                    (
                        new_message_id, conversation_id, target["position"],
                        content_json, now, new_client_message_id,
                        options_json if options_json is not None else target["generation_options_json"],
                    ),
                )
            else:
                replaced_request_ids = self._request_ids_for_messages(
                    connection, [target, *following]
                )
                if replaced_request_ids:
                    placeholders = ",".join("?" for _ in replaced_request_ids)
                    connection.execute(
                        f"DELETE FROM tool_events WHERE conversation_id = ? AND is_backup = 0 AND request_id IN ({placeholders})",
                        (conversation_id, *sorted(replaced_request_ids)),
                    )
                if any(message["role"] != "assistant" for message in following):
                    connection.rollback()
                    raise ValueError(
                        "Only the latest user turn can be edited without clearing later messages."
                    )
                connection.execute(
                    "DELETE FROM messages WHERE conversation_id = ? AND is_backup = 0 AND position > ?",
                    (conversation_id, target["position"]),
                )
                connection.execute(
                    "DELETE FROM message_requests WHERE message_id = ?",
                    (message_id,),
                )
                connection.execute(
                    """UPDATE messages SET content_json = ?, request_id = NULL,
                           client_message_id = ?, generation_options_json = ?,
                           generation_metadata_json = NULL, retry_context_json = NULL
                       WHERE id = ? AND conversation_id = ? AND is_backup = 0""",
                    (
                        content_json, new_client_message_id,
                        options_json if options_json is not None else target["generation_options_json"],
                        message_id, conversation_id,
                    ),
                )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            edited = connection.execute(
                """SELECT * FROM messages
                   WHERE conversation_id = ? AND client_message_id = ? AND is_backup = 0""",
                (conversation_id, new_client_message_id),
            ).fetchone()
            connection.commit()
        return self._message(edited)

    def restore_conversation_backup(self, conversation_id: str) -> dict[str, Any]:
        """Replace the edited continuation with the single preserved pre-edit continuation."""
        now = time.time()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            backup = connection.execute(
                "SELECT * FROM conversation_backups WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            if backup is None:
                connection.rollback()
                raise ConversationNotFoundError("No conversation backup is available.")
            active_replacement = connection.execute(
                """
                SELECT * FROM messages
                WHERE conversation_id = ? AND is_backup = 0 AND position >= ?
                """,
                (conversation_id, backup["start_position"]),
            ).fetchall()
            replaced_request_ids = self._request_ids_for_messages(
                connection, list(active_replacement)
            )
            if replaced_request_ids:
                placeholders = ",".join("?" for _ in replaced_request_ids)
                connection.execute(
                    f"DELETE FROM tool_events WHERE conversation_id = ? AND is_backup = 0 AND request_id IN ({placeholders})",
                    (conversation_id, *sorted(replaced_request_ids)),
                )
            connection.execute(
                "UPDATE conversations SET context_generation = context_generation + 1 WHERE id = ?",
                (conversation_id,),
            )
            connection.execute(
                "DELETE FROM conversation_context_summaries WHERE conversation_id = ?",
                (conversation_id,),
            )
            connection.execute(
                """DELETE FROM messages
                   WHERE conversation_id = ? AND is_backup = 0 AND position >= ?""",
                (conversation_id, backup["start_position"]),
            )
            connection.execute(
                "UPDATE tool_events SET is_backup = 0 WHERE conversation_id = ? AND is_backup = 1",
                (conversation_id,),
            )
            connection.execute(
                """UPDATE messages SET position = position - ?, is_backup = 0
                   WHERE conversation_id = ? AND is_backup = 1 AND position >= ?""",
                (
                    backup["position_offset"], conversation_id,
                    backup["start_position"] + backup["position_offset"],
                ),
            )
            connection.execute(
                "DELETE FROM conversation_backups WHERE conversation_id = ?",
                (conversation_id,),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = ? WHERE id = ?",
                (now, conversation_id),
            )
            connection.commit()
        return self.get_conversation(conversation_id)

    def list_pending_turns(self) -> list[dict[str, Any]]:
        """Return submitted user turns without a persisted assistant outcome."""
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT user_message.*
                FROM messages AS user_message
                WHERE user_message.role = 'user'
                  AND user_message.is_backup = 0
                  AND user_message.request_id IS NOT NULL
                  AND NOT EXISTS (
                      SELECT 1 FROM messages AS assistant_message
                      WHERE assistant_message.conversation_id = user_message.conversation_id
                        AND assistant_message.role = 'assistant'
                        AND assistant_message.is_backup = 0
                        AND assistant_message.request_id = user_message.request_id
                  )
                ORDER BY user_message.created_at, user_message.id
                """
            ).fetchall()
        return [self._message(row) for row in rows]

    def get_message_by_request(
        self, request_id: str | int, *, include_backups: bool = False
    ) -> dict[str, Any] | None:
        """Find the persisted user message associated with a scheduler request."""
        backup_filter = "" if include_backups else "AND message.is_backup = 0"
        with self._connection() as connection:
            row = connection.execute(
                f"""
                SELECT message.* FROM messages AS message
                LEFT JOIN message_requests AS request_link
                    ON request_link.message_id = message.id
                WHERE message.role = 'user'
                    {backup_filter}
                    AND (
                        message.request_id = ?
                        OR request_link.request_id = ?
                    )
                ORDER BY message.position
                LIMIT 1
                """,
                (str(request_id), str(request_id)),
            ).fetchone()
        if row is None:
            return None
        result = self._message(row)
        if include_backups:
            result["is_backup"] = bool(row["is_backup"])
        return result

    @staticmethod
    def _validate_context_message_selection(
        client_message_ids: list[str],
        current_client_message_id: str,
    ) -> None:
        if (
            not isinstance(client_message_ids, list)
            or not client_message_ids
            or any(
                not isinstance(item, str)
                or not item.strip()
                or len(item) > 128
                for item in client_message_ids
            )
            or len(set(client_message_ids)) != len(client_message_ids)
        ):
            raise ValueError("Context message IDs must be a non-empty list of unique client message IDs.")
        if (
            not isinstance(current_client_message_id, str)
            or not current_client_message_id.strip()
            or client_message_ids[-1] != current_client_message_id
        ):
            raise ValueError("The current client message ID must be the final context message ID.")

    @staticmethod
    def _library_document_parts(content: Any) -> list[dict[str, Any]]:
        """Return persisted Library-document snapshots from canonical message content."""
        found: list[dict[str, Any]] = []

        def visit(value: Any) -> None:
            if isinstance(value, dict):
                if value.get("type") == "library_document":
                    found.append(value)
                for child in value.values():
                    visit(child)
            elif isinstance(value, list):
                for child in value:
                    visit(child)

        visit(content)
        return found

    @staticmethod
    def _library_document_dependency(part: dict[str, Any]) -> dict[str, Any]:
        """Reconstruct the exact dependency revision from a saved document snapshot."""
        filename = part.get("filename")
        extension = (
            filename.rsplit(".", 1)[-1].lower()
            if isinstance(filename, str) and "." in filename else ""
        )
        source_id = part.get("library_file_id")
        digest = part.get("sha256")
        size_bytes = part.get("size_bytes")
        mime_type = part.get("mime_type")
        content_text = part.get("content_text")
        if (
            not isinstance(source_id, str)
            or not re.fullmatch(r"[0-9a-f]{32}", source_id)
            or not isinstance(digest, str)
            or not re.fullmatch(r"[0-9a-f]{64}", digest)
            or isinstance(size_bytes, bool)
            or not isinstance(size_bytes, int)
            or size_bytes < 1
            or not isinstance(content_text, str)
        ):
            raise ValueError("Persisted Library document snapshot is incomplete.")
        data = content_text.encode("utf-8")
        dependency = {
            "kind": "library_document",
            "source_id": source_id,
            "sha256": digest,
            "size_bytes": size_bytes,
            "mime_type": mime_type,
            "materialized_text_sha256": hashlib.sha256(data).hexdigest(),
            "materialized_text_size_bytes": len(data),
        }
        if extension == "pdf":
            if (
                part.get("content_text_sha256") != dependency["materialized_text_sha256"]
                or part.get("content_text_size_bytes") != len(data)
                or part.get("extraction_method") != "pypdf"
            ):
                raise ValueError("Persisted PDF text snapshot failed its integrity check.")
            dependency["extraction_method"] = "pypdf"
        elif (
            len(data) != size_bytes
            or hashlib.sha256(data).hexdigest() != digest
        ):
            raise ValueError("Persisted Library text snapshot failed its integrity check.")
        return _validate_dependency(dependency)

    @staticmethod
    def _canonical_context_summary_manifest_coverage(
        connection: sqlite3.Connection,
        conversation_id: str,
        manifest: dict[str, Any],
    ) -> tuple[int, int] | None:
        """Verify an unrestricted oldest-first canonical-history summary range."""
        from vramd.context.source_manifest import (
            CANONICAL_HISTORY_SOURCE_KIND,
            CANONICAL_HISTORY_SOURCE_SCHEMA_VERSION,
            MESSAGE_FINGERPRINT_VERSION,
            DEPENDENCY_REVISION_VERSION,
            _message_fingerprint,
            _validate_dependency,
        )

        if (
            manifest.get("schema_version") != CANONICAL_HISTORY_SOURCE_SCHEMA_VERSION
            or manifest.get("source_kind") != CANONICAL_HISTORY_SOURCE_KIND
            or manifest.get("message_fingerprint_version") != MESSAGE_FINGERPRINT_VERSION
            or manifest.get("dependency_revision_version") != DEPENDENCY_REVISION_VERSION
            or manifest.get("conversation_id") != conversation_id
            or isinstance(manifest.get("timeline_generation"), bool)
            or not isinstance(manifest.get("timeline_generation"), int)
            or manifest.get("timeline_generation") < 0
        ):
            return None
        entries = manifest.get("messages")
        dependencies = manifest.get("dependencies")
        if not isinstance(entries, list) or not entries or not isinstance(dependencies, list):
            return None

        conversation = connection.execute(
            "SELECT context_generation FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if (
            conversation is None
            or conversation["context_generation"] != manifest["timeline_generation"]
        ):
            return None

        seen_ids: set[str] = set()
        previous_position = -1
        verified: list[dict[str, Any]] = []
        for entry in entries:
            if not isinstance(entry, dict):
                return None
            message_id = entry.get("message_id")
            position = entry.get("position")
            role = entry.get("role")
            if (
                not isinstance(message_id, str)
                or not message_id
                or message_id in seen_ids
                or isinstance(position, bool)
                or not isinstance(position, int)
                or position < 0
                or position <= previous_position
                or role not in {"system", "developer", "user", "assistant"}
                or not isinstance(entry.get("fingerprint"), str)
                or len(entry["fingerprint"]) != 64
            ):
                return None
            allowed_fields = {"message_id", "position", "role", "fingerprint"}
            if "client_message_id" in entry:
                if not isinstance(entry["client_message_id"], str):
                    return None
                allowed_fields.add("client_message_id")
            if role == "assistant":
                if "turn_outcome" not in entry:
                    return None
                outcome = entry["turn_outcome"]
                if outcome is not None and not isinstance(outcome, str):
                    return None
                allowed_fields.add("turn_outcome")
            if set(entry) != allowed_fields:
                return None

            row = connection.execute(
                """SELECT * FROM messages
                   WHERE id = ? AND conversation_id = ? AND is_backup = 0""",
                (message_id, conversation_id),
            ).fetchone()
            if row is None or row["position"] != position or row["role"] != role:
                return None
            message = ConversationDatabase._message(row)
            if (
                _message_fingerprint(message) != entry["fingerprint"]
                or entry.get("client_message_id") != message.get("client_message_id")
                or (
                    role == "assistant"
                    and entry["turn_outcome"] != _assistant_turn_outcome(message["content"])
                )
            ):
                return None
            verified.append(message)
            seen_ids.add(message_id)
            previous_position = position

        image_dependencies: dict[str, dict[str, Any]] = {}
        library_dependencies: dict[str, dict[str, Any]] = {}
        seen_dependencies: set[tuple[str, str]] = set()
        for dependency in dependencies:
            try:
                normalized = _validate_dependency(dependency)
            except (TypeError, ValueError):
                return None
            key = (normalized["kind"], normalized["source_id"])
            if key in seen_dependencies:
                return None
            seen_dependencies.add(key)
            source_id = normalized["source_id"]
            if normalized["kind"] == "image_attachment":
                if source_id in image_dependencies:
                    return None
                image_dependencies[source_id] = normalized
                attachment = connection.execute(
                    """SELECT mime_type, size_bytes, sha256 FROM attachments
                       WHERE id = ? AND conversation_id = ?""",
                    (source_id, conversation_id),
                ).fetchone()
                if attachment is None or any(
                    normalized.get(field) != attachment[field]
                    for field in ("mime_type", "size_bytes", "sha256")
                ):
                    return None
            else:
                if source_id in library_dependencies:
                    return None
                library_dependencies[source_id] = normalized

        referenced_images: set[str] = set()
        referenced_libraries: dict[str, dict[str, Any]] = {}
        try:
            for message in verified:
                referenced_images.update(
                    ConversationDatabase._attachment_ids(message["content"])
                )
                for part in ConversationDatabase._library_document_parts(message["content"]):
                    dependency = ConversationDatabase._library_document_dependency(part)
                    source_id = dependency["source_id"]
                    previous = referenced_libraries.get(source_id)
                    if previous is not None and previous != dependency:
                        return None
                    referenced_libraries[source_id] = dependency
        except (TypeError, ValueError, UnicodeEncodeError):
            return None
        if (
            referenced_images != set(image_dependencies)
            or referenced_libraries != library_dependencies
        ):
            return None
        return len(entries), previous_position

    @staticmethod
    def _context_summary_manifest_coverage(
        connection: sqlite3.Connection,
        conversation_id: str,
        manifest: dict[str, Any],
    ) -> tuple[int, int] | None:
        """Verify exact active source coverage; return (message count, end position)."""
        if not isinstance(manifest, dict):
            return None
        if manifest.get("source_kind") == "canonical_history_snapshot_v1":
            return ConversationDatabase._canonical_context_summary_manifest_coverage(
                connection, conversation_id, manifest
            )
        expected_versions = {
            "schema_version": SOURCE_SCHEMA_VERSION,
            "selection_rules_version": SOURCE_SELECTION_RULES_VERSION,
            "message_fingerprint_version": MESSAGE_FINGERPRINT_VERSION,
            "dependency_revision_version": DEPENDENCY_REVISION_VERSION,
        }
        if any(manifest.get(key) != value for key, value in expected_versions.items()):
            return None
        entries = manifest.get("messages")
        dependencies = manifest.get("dependencies")
        if (
            not isinstance(entries, list)
            or not entries
            or len(entries) % 2
            or not isinstance(dependencies, list)
        ):
            return None

        seen_ids: set[str] = set()
        previous_position = -1
        verified: list[dict[str, Any]] = []
        for index, entry in enumerate(entries):
            if not isinstance(entry, dict):
                return None
            message_id = entry.get("message_id")
            position = entry.get("position")
            role = entry.get("role")
            if (
                not isinstance(message_id, str)
                or not message_id
                or message_id in seen_ids
                or isinstance(position, bool)
                or not isinstance(position, int)
                or position <= previous_position
                or (previous_position >= 0 and position != previous_position + 1)
                or role != ("user" if index % 2 == 0 else "assistant")
                or entry.get("selection_kind") != "eligible_historical_turn_member"
            ):
                return None
            row = connection.execute(
                """SELECT * FROM messages
                   WHERE id = ? AND conversation_id = ? AND is_backup = 0""",
                (message_id, conversation_id),
            ).fetchone()
            if row is None or row["position"] != position or row["role"] != role:
                return None
            message = ConversationDatabase._message(row)
            if (
                _message_fingerprint(message) != entry.get("fingerprint")
                or entry.get("client_message_id") != message.get("client_message_id")
            ):
                return None
            if role == "assistant":
                if (
                    entry.get("turn_outcome") != "completed"
                    or _assistant_turn_outcome(message["content"]) != "completed"
                ):
                    return None
                user_message = verified[-1]
                request_ids = (
                    {str(user_message["request_id"])}
                    if user_message.get("request_id") is not None
                    else set()
                )
                request_links = connection.execute(
                    "SELECT request_id FROM message_requests WHERE message_id = ?",
                    (user_message["id"],),
                ).fetchall()
                request_ids.update(str(link["request_id"]) for link in request_links)
                linked_assistant = (
                    message.get("request_id") is not None
                    and str(message["request_id"]) in request_ids
                ) or (
                    isinstance(user_message.get("client_message_id"), str)
                    and message.get("client_message_id")
                    == f"assistant-{user_message['client_message_id']}"
                )
                if not linked_assistant:
                    return None
                pair = [user_message, message]
                if len(ConversationDatabase._eligible_branch_prefix(pair, 2)) != 2:
                    return None
            verified.append(message)
            seen_ids.add(message_id)
            previous_position = position

        image_dependencies: dict[str, dict[str, Any]] = {}
        library_dependencies: dict[str, dict[str, Any]] = {}
        seen_dependencies: set[tuple[str, str]] = set()
        for dependency in dependencies:
            try:
                normalized_dependency = _validate_dependency(dependency)
            except (TypeError, ValueError):
                return None
            key = (normalized_dependency["kind"], normalized_dependency["source_id"])
            if key in seen_dependencies:
                return None
            seen_dependencies.add(key)
            source_id = normalized_dependency["source_id"]
            if normalized_dependency["kind"] == "image_attachment":
                if source_id in image_dependencies:
                    return None
                image_dependencies[source_id] = normalized_dependency
                attachment = connection.execute(
                    """SELECT mime_type, size_bytes, sha256 FROM attachments
                       WHERE id = ? AND conversation_id = ?""",
                    (source_id, conversation_id),
                ).fetchone()
                if attachment is None or any(
                    normalized_dependency.get(field) != attachment[field]
                    for field in ("mime_type", "size_bytes", "sha256")
                ):
                    return None
            else:
                if source_id in library_dependencies:
                    return None
                library_dependencies[source_id] = normalized_dependency

        referenced_images: set[str] = set()
        referenced_libraries: dict[str, dict[str, Any]] = {}
        try:
            for message in verified:
                referenced_images.update(
                    ConversationDatabase._attachment_ids(message["content"])
                )
                for part in ConversationDatabase._library_document_parts(message["content"]):
                    dependency = ConversationDatabase._library_document_dependency(part)
                    source_id = dependency["source_id"]
                    previous = referenced_libraries.get(source_id)
                    if previous is not None and previous != dependency:
                        return None
                    referenced_libraries[source_id] = dependency
        except (TypeError, ValueError, UnicodeEncodeError):
            return None
        if (
            referenced_images != set(image_dependencies)
            or referenced_libraries != library_dependencies
        ):
            return None
        return len(entries), previous_position

    def build_context_summary_source_manifest(
        self,
        conversation_id: str,
        request_manifest: dict[str, Any],
        *,
        expected_timeline_generation: int,
        protected_recent_turns: int = 0,
    ) -> dict[str, Any] | None:
        """Derive the oldest contiguous historical coverage from a request manifest.

        Dependencies are reconstructed from canonical persisted messages rather
        than copied from the inference-selected dependency list. This includes
        historical attachments/documents even when the current request's image
        selection excluded them.
        """
        if not isinstance(request_manifest, dict):
            return None
        if (
            isinstance(expected_timeline_generation, bool)
            or not isinstance(expected_timeline_generation, int)
            or expected_timeline_generation < 0
        ):
            return None
        if (
            isinstance(protected_recent_turns, bool)
            or not isinstance(protected_recent_turns, int)
            or protected_recent_turns < 0
        ):
            return None
        version_fields = (
            "schema_version",
            "selection_rules_version",
            "message_fingerprint_version",
            "dependency_revision_version",
        )
        if any(field not in request_manifest for field in version_fields):
            return None
        entries = request_manifest.get("messages")
        if not isinstance(entries, list) or not entries:
            return None
        current_indexes = [
            index for index, entry in enumerate(entries)
            if isinstance(entry, dict)
            and entry.get("selection_kind") == "current_user"
        ]
        if len(current_indexes) != 1:
            return None
        historical_entries = entries[:current_indexes[0]]
        if not historical_entries or len(historical_entries) < 2:
            return None
        # The configured protected tail remains verbatim in every candidate.
        if protected_recent_turns:
            protected_message_count = protected_recent_turns * 2
            if len(historical_entries) <= protected_message_count:
                return None
            historical_entries = historical_entries[:-protected_message_count]

        # A summary can cover only a complete oldest-first prefix. Stop at the
        # first gap or malformed pair; never bridge omitted canonical turns.
        covered_entries: list[dict[str, Any]] = []
        previous_position: int | None = None
        for offset in range(0, len(historical_entries) - 1, 2):
            user_entry = historical_entries[offset]
            assistant_entry = historical_entries[offset + 1]
            if (
                not isinstance(user_entry, dict)
                or not isinstance(assistant_entry, dict)
                or user_entry.get("role") != "user"
                or assistant_entry.get("role") != "assistant"
                or user_entry.get("selection_kind") != "eligible_historical_turn_member"
                or assistant_entry.get("selection_kind") != "eligible_historical_turn_member"
            ):
                break
            user_position = user_entry.get("position")
            assistant_position = assistant_entry.get("position")
            if (
                isinstance(user_position, bool)
                or not isinstance(user_position, int)
                or isinstance(assistant_position, bool)
                or not isinstance(assistant_position, int)
                or assistant_position != user_position + 1
                or (previous_position is not None and user_position != previous_position + 1)
            ):
                break
            covered_entries.extend((user_entry, assistant_entry))
            previous_position = assistant_position
        if not covered_entries:
            return None

        message_ids = [entry.get("message_id") for entry in covered_entries]
        if any(not isinstance(message_id, str) or not message_id for message_id in message_ids):
            return None

        with self._connection() as connection:
            connection.execute("BEGIN")
            conversation = connection.execute(
                "SELECT context_generation FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if (
                conversation is None
                or conversation["context_generation"] != expected_timeline_generation
            ):
                connection.commit()
                return None
            placeholders = ",".join("?" for _ in message_ids)
            rows = connection.execute(
                f"""SELECT * FROM messages
                    WHERE conversation_id = ? AND is_backup = 0
                    AND id IN ({placeholders})""",
                (conversation_id, *message_ids),
            ).fetchall()
            messages_by_id = {row["id"]: self._message(row) for row in rows}
            if set(messages_by_id) != set(message_ids):
                connection.commit()
                return None

            image_ids: set[str] = set()
            library_dependencies: dict[str, dict[str, Any]] = {}
            for entry in covered_entries:
                message = messages_by_id[entry["message_id"]]
                if (
                    message["position"] != entry.get("position")
                    or message["role"] != entry.get("role")
                    or message.get("client_message_id") != entry.get("client_message_id")
                    or _message_fingerprint(message) != entry.get("fingerprint")
                ):
                    connection.commit()
                    return None
                try:
                    image_ids.update(self._attachment_ids(message["content"]))
                    for part in self._library_document_parts(message["content"]):
                        dependency = self._library_document_dependency(part)
                        source_id = dependency["source_id"]
                        previous = library_dependencies.get(source_id)
                        if previous is not None and previous != dependency:
                            connection.commit()
                            return None
                        library_dependencies[source_id] = dependency
                except (TypeError, ValueError, UnicodeEncodeError):
                    connection.commit()
                    return None

            dependencies: list[dict[str, Any]] = []
            for attachment_id in sorted(image_ids):
                attachment = connection.execute(
                    """SELECT mime_type, size_bytes, sha256 FROM attachments
                       WHERE id = ? AND conversation_id = ?""",
                    (attachment_id, conversation_id),
                ).fetchone()
                if attachment is None:
                    connection.commit()
                    return None
                dependencies.append({
                    "kind": "image_attachment",
                    "source_id": attachment_id,
                    "mime_type": attachment["mime_type"],
                    "size_bytes": attachment["size_bytes"],
                    "sha256": attachment["sha256"],
                })
            dependencies.extend(
                library_dependencies[key] for key in sorted(library_dependencies)
            )
            manifest = {
                **{field: request_manifest[field] for field in version_fields},
                "messages": covered_entries,
                "dependencies": dependencies,
            }
            coverage = self._context_summary_manifest_coverage(
                connection, conversation_id, manifest
            )
            connection.commit()
        return manifest if coverage == (len(covered_entries), covered_entries[-1]["position"]) else None

    def get_message_summary(
        self,
        message_id: str,
        expected_source_fingerprint: str,
    ) -> str | None:
        """Return a per-message summary only while its canonical source is unchanged."""
        if (
            not isinstance(message_id, str) or not message_id
            or not isinstance(expected_source_fingerprint, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_source_fingerprint)
        ):
            raise ValueError("Message summary source identity is invalid.")
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT m.*, s.source_fingerprint, s.summary
                FROM messages AS m
                LEFT JOIN conversation_message_summaries AS s
                    ON s.message_id = m.id
                WHERE m.id = ? AND m.is_backup = 0
                """,
                (message_id,),
            ).fetchone()
        if row is None or row["role"] not in {"user", "assistant"}:
            return None
        current_fingerprint = _message_fingerprint(self._message(row))
        if (
            row["source_fingerprint"] != expected_source_fingerprint
            or current_fingerprint != expected_source_fingerprint
            or not isinstance(row["summary"], str)
            or not row["summary"].strip()
        ):
            return None
        return row["summary"]

    def list_message_summaries(self, conversation_id: str) -> dict[str, Any]:
        """List canonical user/assistant messages with their persisted summary state."""
        with self._connection() as connection:
            conversation = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conversation is None:
                raise ConversationNotFoundError("Conversation not found.")
            rows = connection.execute(
                """
                SELECT m.*, s.source_fingerprint AS summary_source_fingerprint,
                       s.summary AS stored_summary, s.created_at AS summary_created_at,
                       s.updated_at AS summary_updated_at
                FROM messages AS m
                LEFT JOIN conversation_message_summaries AS s
                    ON s.message_id = m.id
                WHERE m.conversation_id = ?
                  AND m.is_backup = 0
                  AND m.role IN ('user', 'assistant')
                ORDER BY m.position ASC
                """,
                (conversation_id,),
            ).fetchall()

        messages: list[dict[str, Any]] = []
        counts = {"saved": 0, "missing": 0, "stale": 0}
        for row in rows:
            message = self._message(row)
            stored_summary = row["stored_summary"]
            has_stored_summary = isinstance(stored_summary, str) and bool(stored_summary.strip())
            current_fingerprint = _message_fingerprint(message)
            is_current = (
                has_stored_summary
                and row["summary_source_fingerprint"] == current_fingerprint
            )
            status = "saved" if is_current else (
                "stale" if row["summary_source_fingerprint"] is not None else "missing"
            )
            counts[status] += 1
            messages.append({
                "message_id": message["id"],
                "position": message["position"],
                "role": message["role"],
                "created_at": message.get("created_at"),
                "content": message.get("content"),
                "summary": stored_summary if is_current else None,
                "status": status,
                "summary_created_at": row["summary_created_at"],
                "summary_updated_at": row["summary_updated_at"],
            })
        return {
            "messages": messages,
            "total_count": len(messages),
            "saved_count": counts["saved"],
            "missing_count": counts["missing"],
            "stale_count": counts["stale"],
        }

    def publish_message_summary(
        self,
        message_id: str,
        summary: str,
        *,
        expected_source_fingerprint: str | None = None,
    ) -> bool:
        """Publish a derived message summary without modifying its canonical row."""
        if not isinstance(message_id, str) or not message_id:
            raise ValueError("Message summary message ID is invalid.")
        if not isinstance(summary, str) or not summary.strip() or len(summary) > 65536:
            raise ValueError("Message summary must contain 1 to 65536 characters.")
        if expected_source_fingerprint is not None and (
            not isinstance(expected_source_fingerprint, str)
            or not re.fullmatch(r"[0-9a-f]{64}", expected_source_fingerprint)
        ):
            raise ValueError("Message summary source fingerprint is invalid.")
        now = time.time()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM messages WHERE id = ? AND is_backup = 0",
                (message_id,),
            ).fetchone()
            if row is None or row["role"] not in {"user", "assistant"}:
                connection.rollback()
                return False
            fingerprint = _message_fingerprint(self._message(row))
            if (
                expected_source_fingerprint is not None
                and fingerprint != expected_source_fingerprint
            ):
                connection.rollback()
                return False
            connection.execute(
                """
                INSERT INTO conversation_message_summaries(
                    message_id, conversation_id, source_fingerprint,
                    summary, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    conversation_id = excluded.conversation_id,
                    source_fingerprint = excluded.source_fingerprint,
                    summary = excluded.summary,
                    updated_at = excluded.updated_at
                """,
                (message_id, row["conversation_id"], fingerprint, summary.strip(), now, now),
            )
            connection.commit()
        return True

    def list_tool_call_summaries(self, conversation_id: str) -> list[dict[str, Any]]:
        """List the original Tool-call JSON summaries, including optional result summaries."""
        with self._connection() as connection:
            exists = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if exists is None:
                raise ConversationNotFoundError("Conversation not found.")
            rows = connection.execute(
                """
                SELECT s.*, e.plugin_id, e.component_id, e.action_id,
                       e.status AS tool_status, e.created_at AS tool_created_at,
                       e.request_id, e.arguments_json,
                       (
                           SELECT m.position FROM messages AS m
                           WHERE m.conversation_id = e.conversation_id
                             AND m.request_id = e.request_id
                             AND m.role = 'user' AND m.is_backup = 0
                           ORDER BY m.position DESC LIMIT 1
                       ) AS request_position,
                       r.artifact_json AS result_artifact_json,
                       r.tool_call_id AS result_tool_call_id,
                       r.tool_name AS result_tool_name
                FROM conversation_tool_call_summaries AS s
                JOIN tool_events AS e ON e.id = s.tool_event_id
                LEFT JOIN conversation_tool_result_summaries AS r
                    ON r.tool_event_id = s.tool_event_id
                WHERE s.conversation_id = ? AND e.is_backup = 0
                ORDER BY e.created_at, e.id
                """,
                (conversation_id,),
            ).fetchall()
        results = []
        for row in rows:
            try:
                arguments = json.loads(row["arguments_json"])
                source_identity = self._serialize_tool_event_json(
                    {
                        "tool_event_id": row["tool_event_id"],
                        "tool_call_id": row["tool_call_id"],
                        "tool_name": row["tool_name"],
                        "call_arguments": arguments,
                    },
                    limit=512 * 1024,
                    field="Tool-call summary source",
                )
                expected_digest = hashlib.sha256(source_identity.encode("utf-8")).hexdigest()
                call_summary = json.loads(row["summary_json"])
            except (TypeError, ValueError, json.JSONDecodeError):
                continue
            function = (
                call_summary.get("function")
                if isinstance(call_summary, dict) else None
            )
            if (
                expected_digest != row["source_sha256"]
                or not isinstance(call_summary, dict)
                or call_summary.get("id") != row["tool_call_id"]
                or not isinstance(function, dict)
                or function.get("name") != row["tool_name"]
                or function.get("arguments") != arguments
            ):
                continue
            result_artifact = None
            if (
                row["result_tool_call_id"] == row["tool_call_id"]
                and row["result_tool_name"] == row["tool_name"]
                and isinstance(row["result_artifact_json"], str)
            ):
                try:
                    result_artifact = json.loads(row["result_artifact_json"])
                except (TypeError, ValueError, json.JSONDecodeError):
                    result_artifact = None
            results.append({
                "tool_event_id": row["tool_event_id"],
                "conversation_id": row["conversation_id"],
                "tool_call_id": row["tool_call_id"],
                "tool_name": row["tool_name"],
                "summary": row["summary_json"],
                "call": call_summary,
                "result_summary": (
                    result_artifact.get("summary")
                    if isinstance(result_artifact, dict) else None
                ),
                "result_artifact": result_artifact,
                "source_sha256": row["source_sha256"],
                "tool_status": row["tool_status"],
                "tool_created_at": row["tool_created_at"],
                "request_id": row["request_id"],
                "request_position": row["request_position"],
                "plugin_id": row["plugin_id"],
                "component_id": row["component_id"],
                "action_id": row["action_id"],
            })
        return results

    @staticmethod
    def _tool_result_summary_record(row: sqlite3.Row) -> dict[str, Any]:
        artifact = json.loads(row["artifact_json"])
        return {
            "tool_event_id": row["tool_event_id"],
            "conversation_id": row["conversation_id"],
            "tool_call_id": row["tool_call_id"],
            "tool_name": row["tool_name"],
            "source_identity": json.loads(row["source_identity_json"]),
            "source_sha256": row["source_sha256"],
            "artifact": artifact,
            "summary": artifact.get("summary") if isinstance(artifact, dict) else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def get_tool_result_summary(
        self,
        tool_event_id: str,
        expected_source_identity: dict[str, Any],
    ) -> dict[str, Any] | None:
        """Load a persisted Tool-result summary only for its exact source identity."""
        if not isinstance(tool_event_id, str) or not tool_event_id:
            raise ValueError("Tool event identity is invalid.")
        if not isinstance(expected_source_identity, dict):
            raise ValueError("Tool-result summary source identity is invalid.")
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT s.*
                FROM conversation_tool_result_summaries AS s
                JOIN tool_events AS e ON e.id = s.tool_event_id
                WHERE s.tool_event_id = ?
                  AND e.status = 'completed'
                  AND e.is_backup = 0
                """,
                (tool_event_id,),
            ).fetchone()
        if row is None:
            return None
        record = self._tool_result_summary_record(row)
        if record["source_identity"] != expected_source_identity:
            return None
        return record["artifact"]

    def publish_tool_result_summary(
        self,
        tool_event_id: str,
        conversation_id: str,
        tool_call_id: str,
        tool_name: str,
        result_content: str,
        source_identity: dict[str, Any],
        artifact: dict[str, Any],
        *,
        call_arguments: Any,
    ) -> bool:
        """Persist a derived Tool-exchange summary without modifying its Tool event."""
        if (
            not isinstance(tool_event_id, str) or not tool_event_id
            or not isinstance(conversation_id, str) or not conversation_id
            or not isinstance(tool_call_id, str) or not tool_call_id
            or not isinstance(tool_name, str) or not tool_name
            or not isinstance(result_content, str)
            or not isinstance(source_identity, dict)
            or not isinstance(artifact, dict)
        ):
            raise ValueError("Tool-result summary identity or artifact is invalid.")
        source_sha256 = source_identity.get("source_sha256")
        if (
            not isinstance(source_sha256, str)
            or not re.fullmatch(r"[0-9a-f]{64}", source_sha256)
            or not isinstance(source_identity.get("turn_id"), str)
            or not source_identity.get("turn_id")
            or source_identity.get("tool_call_id") != tool_call_id
            or source_identity.get("tool_name") != tool_name
            or source_identity.get("status") != "completed"
            or artifact.get("source_type") != "active_tool_result"
            or artifact.get("purpose") != "active_tool_result"
            or artifact.get("source_identity") != source_identity
            or not isinstance(artifact.get("summary"), str)
            or not artifact.get("summary", "").strip()
        ):
            raise ValueError("Tool-result summary source identity or artifact is inconsistent.")
        source_identity_json = self._serialize_tool_event_json(
            source_identity, limit=64 * 1024, field="summary source identity"
        )
        artifact_json = self._serialize_tool_event_json(
            artifact, limit=128 * 1024, field="summary artifact"
        )
        try:
            supplied_arguments_json = self._serialize_tool_event_json(
                call_arguments, limit=256 * 1024, field="summary call arguments"
            )
            supplied_arguments = json.loads(supplied_arguments_json)
            supplied_result = json.loads(result_content)
        except (TypeError, ValueError, RecursionError) as exc:
            raise ValueError("Tool-exchange summary source is not valid JSON.") from exc
        now = time.time()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT arguments_json, result_json FROM tool_events
                WHERE id = ? AND conversation_id = ?
                  AND status = 'completed' AND is_backup = 0
                """,
                (tool_event_id, conversation_id),
            ).fetchone()
            if row is None:
                logger.debug(
                    "[TOOL_SUMMARY_TRACE] persistence_rejected reason=event_missing_or_not_completed event=%s conversation=%s",
                    tool_event_id, conversation_id,
                )
                connection.rollback()
                return False
            if row["result_json"] is None:
                logger.debug(
                    "[TOOL_SUMMARY_TRACE] persistence_rejected reason=event_result_missing event=%s conversation=%s",
                    tool_event_id, conversation_id,
                )
                connection.rollback()
                return False
            canonical_arguments_json = json.dumps(
                supplied_arguments, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False,
            )
            canonical_source_json = json.dumps(
                {
                    "turn_id": source_identity["turn_id"],
                    "tool_call_id": tool_call_id,
                    "tool_name": tool_name,
                    "status": "completed",
                    "call_arguments": supplied_arguments,
                    "result_content": supplied_result,
                },
                ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                allow_nan=False,
            )
            rejection_reasons = []
            if hashlib.sha256(canonical_source_json.encode("utf-8")).hexdigest() != source_sha256:
                rejection_reasons.append("source_digest_mismatch")
            if hashlib.sha256(canonical_arguments_json.encode("utf-8")).hexdigest() != source_identity.get("call_arguments_sha256"):
                rejection_reasons.append("arguments_digest_mismatch")
            if json.loads(row["arguments_json"]) != supplied_arguments:
                rejection_reasons.append("stored_arguments_mismatch")
            if json.loads(row["result_json"]) != supplied_result:
                rejection_reasons.append("stored_result_mismatch")
            if rejection_reasons:
                logger.debug(
                    "[TOOL_SUMMARY_TRACE] persistence_rejected reason=%s event=%s conversation=%s call=%s",
                    ",".join(rejection_reasons), tool_event_id, conversation_id, tool_call_id,
                )
                connection.rollback()
                return False
            connection.execute(
                """
                INSERT INTO conversation_tool_result_summaries(
                    tool_event_id, conversation_id, tool_call_id, tool_name,
                    source_identity_json, source_sha256, artifact_json,
                    created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(tool_event_id) DO UPDATE SET
                    conversation_id = excluded.conversation_id,
                    tool_call_id = excluded.tool_call_id,
                    tool_name = excluded.tool_name,
                    source_identity_json = excluded.source_identity_json,
                    source_sha256 = excluded.source_sha256,
                    artifact_json = excluded.artifact_json,
                    updated_at = excluded.updated_at
                """,
                (
                    tool_event_id, conversation_id, tool_call_id, tool_name,
                    source_identity_json, source_sha256, artifact_json, now, now,
                ),
            )
            connection.commit()
        return True

    def list_tool_result_summaries(self, conversation_id: str) -> list[dict[str, Any]]:
        """List persisted Tool-result summaries in their conversation event order."""
        with self._connection() as connection:
            exists = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if exists is None:
                raise ConversationNotFoundError("Conversation not found.")
            rows = connection.execute(
                """
                SELECT s.*, e.plugin_id, e.component_id, e.action_id,
                       e.status AS tool_status, e.created_at AS tool_created_at
                FROM conversation_tool_result_summaries AS s
                JOIN tool_events AS e ON e.id = s.tool_event_id
                WHERE s.conversation_id = ?
                  AND e.status = 'completed'
                  AND e.is_backup = 0
                ORDER BY e.created_at, e.id
                """,
                (conversation_id,),
            ).fetchall()
        results = []
        for row in rows:
            record = self._tool_result_summary_record(row)
            record.update({
                "plugin_id": row["plugin_id"],
                "component_id": row["component_id"],
                "action_id": row["action_id"],
                "tool_status": row["tool_status"],
                "tool_created_at": row["tool_created_at"],
            })
            results.append(record)
        return results

    def get_context_summary(
        self,
        conversation_id: str,
        *,
        expected_timeline_generation: int | None = None,
    ) -> dict[str, Any] | None:
        """Return a derived summary only while its exact source coverage remains valid."""
        with self._connection() as connection:
            connection.execute("BEGIN")
            conversation = connection.execute(
                "SELECT context_generation FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conversation is None:
                raise ConversationNotFoundError("Conversation not found.")
            row = connection.execute(
                "SELECT * FROM conversation_context_summaries WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            if row is None:
                connection.commit()
                return None
            generation = int(conversation["context_generation"])
            if (
                row["timeline_generation"] != generation
                or (
                    expected_timeline_generation is not None
                    and expected_timeline_generation != generation
                )
            ):
                connection.commit()
                return None
            try:
                manifest = json.loads(row["source_manifest_json"])
                artifact = json.loads(row["artifact_json"])
                digest = hashlib.sha256(_canonical_json_bytes(manifest)).hexdigest()
            except (TypeError, ValueError, json.JSONDecodeError):
                connection.commit()
                return None
            coverage = self._context_summary_manifest_coverage(
                connection, conversation_id, manifest
            )
            if (
                digest != row["source_manifest_sha256"]
                or coverage is None
                or coverage != (
                    row["coverage_message_count"], row["coverage_end_position"]
                )
            ):
                connection.commit()
                return None
            connection.commit()
        return {
            "artifact": artifact,
            "source_manifest": manifest,
            "timeline_generation": generation,
            "coverage_message_count": coverage[0],
            "coverage_end_position": coverage[1],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def publish_context_summary(
        self,
        conversation_id: str,
        artifact: dict[str, Any],
        source_manifest: dict[str, Any],
        *,
        expected_timeline_generation: int,
        allow_replace_same_coverage: bool = False,
    ) -> bool:
        """Atomically publish a validated derived summary for unchanged active source."""
        if not isinstance(artifact, dict) or not artifact:
            raise ValueError("Context summary artifact must be a non-empty object.")
        if (
            isinstance(expected_timeline_generation, bool)
            or not isinstance(expected_timeline_generation, int)
            or expected_timeline_generation < 0
        ):
            raise ValueError("Context summary timeline generation is invalid.")
        if not isinstance(allow_replace_same_coverage, bool):
            raise ValueError("allow_replace_same_coverage must be a boolean.")
        artifact_json = _canonical_json_bytes(artifact).decode("utf-8")
        manifest_json = _canonical_json_bytes(source_manifest).decode("utf-8")
        manifest_digest = hashlib.sha256(manifest_json.encode("utf-8")).hexdigest()
        now = time.time()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            conversation = connection.execute(
                "SELECT context_generation FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conversation is None:
                connection.rollback()
                raise ConversationNotFoundError("Conversation not found.")
            if conversation["context_generation"] != expected_timeline_generation:
                connection.rollback()
                return False
            coverage = self._context_summary_manifest_coverage(
                connection, conversation_id, source_manifest
            )
            if coverage is None:
                connection.rollback()
                return False
            existing = connection.execute(
                "SELECT * FROM conversation_context_summaries WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()
            if existing is not None:
                try:
                    existing_manifest = json.loads(existing["source_manifest_json"])
                    existing_digest = hashlib.sha256(
                        _canonical_json_bytes(existing_manifest)
                    ).hexdigest()
                    existing_coverage = self._context_summary_manifest_coverage(
                        connection, conversation_id, existing_manifest
                    )
                    existing_valid = (
                        existing["timeline_generation"] == expected_timeline_generation
                        and existing_digest == existing["source_manifest_sha256"]
                        and existing_coverage is not None
                    )
                except (TypeError, ValueError, json.JSONDecodeError):
                    existing_valid = False
                    existing_coverage = None
                same_source_contract = (
                    isinstance(existing_manifest, dict)
                    and existing_manifest.get("source_kind")
                        == source_manifest.get("source_kind")
                )
                if existing_valid and same_source_contract and (
                    existing_coverage > coverage
                    or (
                        existing_coverage == coverage
                        and existing_manifest == source_manifest
                        and not allow_replace_same_coverage
                    )
                ):
                    connection.commit()
                    return False
            connection.execute(
                """
                INSERT INTO conversation_context_summaries(
                    conversation_id, artifact_json, source_manifest_json,
                    source_manifest_sha256, timeline_generation,
                    coverage_message_count, coverage_end_position, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(conversation_id) DO UPDATE SET
                    artifact_json = excluded.artifact_json,
                    source_manifest_json = excluded.source_manifest_json,
                    source_manifest_sha256 = excluded.source_manifest_sha256,
                    timeline_generation = excluded.timeline_generation,
                    coverage_message_count = excluded.coverage_message_count,
                    coverage_end_position = excluded.coverage_end_position,
                    updated_at = excluded.updated_at
                """,
                (
                    conversation_id, artifact_json, manifest_json, manifest_digest,
                    expected_timeline_generation, coverage[0], coverage[1], now, now,
                ),
            )
            connection.commit()
        return True

    def invalidate_context_summary(self, conversation_id: str) -> None:
        """Delete optional derived summary state without touching canonical Chat history."""
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "DELETE FROM conversation_context_summaries WHERE conversation_id = ?",
                (conversation_id,),
            )
            exists = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            connection.commit()
        if exists is None:
            raise ConversationNotFoundError("Conversation not found.")

    def get_context_source_snapshot(
        self, conversation_id: str
    ) -> dict[str, Any]:
        """Capture active conversation messages and request links in one read transaction."""
        with self._connection() as connection:
            connection.execute("BEGIN")
            conversation_row = connection.execute(
                "SELECT * FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if conversation_row is None:
                raise ConversationNotFoundError("Conversation not found.")
            message_rows = connection.execute(
                """
                SELECT * FROM messages
                WHERE conversation_id = ? AND is_backup = 0
                ORDER BY position ASC
                """,
                (conversation_id,),
            ).fetchall()
            request_link_rows = connection.execute(
                """
                SELECT link.message_id, link.request_id
                FROM message_requests AS link
                JOIN messages AS message ON message.id = link.message_id
                WHERE message.conversation_id = ? AND message.is_backup = 0
                """,
                (conversation_id,),
            ).fetchall()
            connection.commit()

        linked_requests_by_message: dict[str, set[str]] = {}
        for row in request_link_rows:
            linked_requests_by_message.setdefault(row["message_id"], set()).add(
                row["request_id"]
            )
        return {
            "conversation": self._conversation(conversation_row),
            "timeline_generation": int(conversation_row["context_generation"]),
            "all_messages": [self._message(row) for row in message_rows],
            "linked_requests_by_message": linked_requests_by_message,
        }

    def build_canonical_history_summary_source(
        self,
        conversation_id: str,
        snapshot: dict[str, Any],
        *,
        expected_timeline_generation: int,
        library_dependencies: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any] | None:
        """Build a complete, inference-independent summary source from one DB snapshot.

        Every active persisted row is included in position order. No turn pairing,
        completion outcome, request-link, or inference-selection rule is applied.
        The timeline and row fingerprints are rechecked before the manifest is
        returned so callers cannot accidentally summarize a stale snapshot.
        """
        if not isinstance(snapshot, dict):
            return None
        source_messages = snapshot.get("all_messages")
        if not isinstance(source_messages, list):
            return None
        if (
            isinstance(expected_timeline_generation, bool)
            or not isinstance(expected_timeline_generation, int)
            or expected_timeline_generation < 0
            or snapshot.get("timeline_generation") != expected_timeline_generation
        ):
            return None
        conversation = snapshot.get("conversation")
        if not isinstance(conversation, dict) or conversation.get("id") != conversation_id:
            return None

        from vramd.context.source_manifest import _message_fingerprint, _validate_dependency

        with self._connection() as connection:
            connection.execute("BEGIN")
            conversation_row = connection.execute(
                "SELECT context_generation FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if (
                conversation_row is None
                or conversation_row["context_generation"] != expected_timeline_generation
            ):
                connection.commit()
                return None
            rows = connection.execute(
                """SELECT * FROM messages
                   WHERE conversation_id = ? AND is_backup = 0
                   ORDER BY position ASC""",
                (conversation_id,),
            ).fetchall()
            current_messages = [self._message(row) for row in rows]
            if len(current_messages) != len(source_messages):
                connection.commit()
                return None
            for expected, current in zip(source_messages, current_messages):
                if (
                    not isinstance(expected, dict)
                    or expected.get("id") != current.get("id")
                    or expected.get("position") != current.get("position")
                    or expected.get("role") != current.get("role")
                    or _message_fingerprint(expected) != _message_fingerprint(current)
                ):
                    connection.commit()
                    return None

            image_ids: set[str] = set()
            resolved_library_dependencies: dict[str, dict[str, Any]] = {}
            try:
                expected_library_ids: set[str] = set()
                for message in current_messages:
                    image_ids.update(self._attachment_ids(message["content"]))
                    expected_library_ids.update(
                        part["library_file_id"]
                        for part in self._library_document_parts(message["content"])
                        if isinstance(part.get("library_file_id"), str)
                    )
                if library_dependencies is None:
                    for message in current_messages:
                        for part in self._library_document_parts(message["content"]):
                            dependency = self._library_document_dependency(part)
                            dependency = _validate_dependency(dependency)
                            source_id = dependency["source_id"]
                            previous = resolved_library_dependencies.get(source_id)
                            if previous is not None and previous != dependency:
                                connection.commit()
                                return None
                            resolved_library_dependencies[source_id] = dependency
                else:
                    for item in library_dependencies:
                        dependency = _validate_dependency(item)
                        if dependency.get("kind") != "library_document":
                            connection.commit()
                            return None
                        source_id = dependency["source_id"]
                        previous = resolved_library_dependencies.get(source_id)
                        if previous is not None and previous != dependency:
                            connection.commit()
                            return None
                        resolved_library_dependencies[source_id] = dependency
                    if set(resolved_library_dependencies) != expected_library_ids:
                        connection.commit()
                        return None
            except (TypeError, ValueError, UnicodeEncodeError):
                connection.commit()
                return None

            dependencies: list[dict[str, Any]] = []
            for attachment_id in sorted(image_ids):
                attachment = connection.execute(
                    """SELECT mime_type, size_bytes, sha256 FROM attachments
                       WHERE id = ? AND conversation_id = ?""",
                    (attachment_id, conversation_id),
                ).fetchone()
                if attachment is None:
                    connection.commit()
                    return None
                dependencies.append({
                    "kind": "image_attachment",
                    "source_id": attachment_id,
                    "mime_type": attachment["mime_type"],
                    "size_bytes": attachment["size_bytes"],
                    "sha256": attachment["sha256"],
                })
            dependencies.extend(
                resolved_library_dependencies[key] for key in sorted(resolved_library_dependencies)
            )
            connection.commit()

        return build_canonical_history_manifest(
            current_messages,
            dependencies,
            conversation_id=conversation_id,
            timeline_generation=expected_timeline_generation,
        )

    def build_canonical_history_summary_manifest(
        self,
        conversation_id: str,
        canonical_manifest: dict[str, Any],
        *,
        current_client_message_id: str | None = None,
        expected_timeline_generation: int,
        protected_recent_turns: int = 0,
        user_group_count: int | None = None,
    ) -> dict[str, Any] | None:
        """Select an oldest-first canonical range without turn-pair filtering.

        The protected tail is bounded by recent user-message boundaries. It
        does not require adjacent assistant messages or completed outcomes.
        """
        from vramd.context.source_manifest import CANONICAL_HISTORY_SOURCE_KIND

        if (
            not isinstance(canonical_manifest, dict)
            or canonical_manifest.get("source_kind") != CANONICAL_HISTORY_SOURCE_KIND
            or canonical_manifest.get("conversation_id") != conversation_id
            or canonical_manifest.get("timeline_generation") != expected_timeline_generation
            or isinstance(expected_timeline_generation, bool)
            or not isinstance(expected_timeline_generation, int)
            or expected_timeline_generation < 0
            or isinstance(protected_recent_turns, bool)
            or not isinstance(protected_recent_turns, int)
            or protected_recent_turns < 0
            or (
                user_group_count is not None
                and (
                    isinstance(user_group_count, bool)
                    or not isinstance(user_group_count, int)
                    or user_group_count < 1
                )
            )
        ):
            return None
        entries = canonical_manifest.get("messages")
        if not isinstance(entries, list):
            return None

        historical_end = len(entries)
        if current_client_message_id is not None:
            current_indexes = [
                index for index, entry in enumerate(entries)
                if isinstance(entry, dict)
                and entry.get("role") == "user"
                and entry.get("client_message_id") == current_client_message_id
            ]
            if len(current_indexes) != 1:
                return None
            historical_end = current_indexes[0]
        if historical_end <= 0:
            return None

        if protected_recent_turns:
            recent_user_indexes = [
                index for index, entry in enumerate(entries[:historical_end])
                if isinstance(entry, dict) and entry.get("role") == "user"
            ]
            if len(recent_user_indexes) <= protected_recent_turns:
                return None
            historical_end = recent_user_indexes[-protected_recent_turns]

        # A summary prefix grows by complete user-delimited history groups.
        # Rows before the first user boundary remain part of the oldest group;
        # unpaired/failed assistant rows and gaps are never filtered.
        if user_group_count is not None:
            historical_user_indexes = [
                index for index, entry in enumerate(entries[:historical_end])
                if isinstance(entry, dict) and entry.get("role") == "user"
            ]
            if len(historical_user_indexes) > user_group_count:
                historical_end = historical_user_indexes[user_group_count]

        covered_entries = entries[:historical_end]
        if not covered_entries:
            return None
        covered_ids = {
            entry.get("message_id")
            for entry in covered_entries
            if isinstance(entry, dict)
        }
        if len(covered_ids) != len(covered_entries):
            return None

        with self._connection() as connection:
            connection.execute("BEGIN")
            conversation = connection.execute(
                "SELECT context_generation FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if (
                conversation is None
                or conversation["context_generation"] != expected_timeline_generation
            ):
                connection.commit()
                return None
            rows = connection.execute(
                """SELECT * FROM messages
                   WHERE conversation_id = ? AND is_backup = 0
                   ORDER BY position ASC""",
                (conversation_id,),
            ).fetchall()
            current_messages = [self._message(row) for row in rows]
            by_id = {message["id"]: message for message in current_messages}
            for entry in covered_entries:
                message = by_id.get(entry.get("message_id"))
                if (
                    message is None
                    or message.get("position") != entry.get("position")
                    or message.get("role") != entry.get("role")
                    or _message_fingerprint(message) != entry.get("fingerprint")
                ):
                    connection.commit()
                    return None

            image_ids: set[str] = set()
            library_dependencies: dict[str, dict[str, Any]] = {}
            try:
                for entry in covered_entries:
                    message = by_id[entry["message_id"]]
                    image_ids.update(self._attachment_ids(message["content"]))
                    for part in self._library_document_parts(message["content"]):
                        dependency = self._library_document_dependency(part)
                        source_id = dependency["source_id"]
                        previous = library_dependencies.get(source_id)
                        if previous is not None and previous != dependency:
                            connection.commit()
                            return None
                        library_dependencies[source_id] = dependency
            except (TypeError, ValueError, UnicodeEncodeError):
                connection.commit()
                return None

            covered_dependencies: list[dict[str, Any]] = []
            for attachment_id in sorted(image_ids):
                attachment = connection.execute(
                    """SELECT mime_type, size_bytes, sha256 FROM attachments
                       WHERE id = ? AND conversation_id = ?""",
                    (attachment_id, conversation_id),
                ).fetchone()
                if attachment is None:
                    connection.commit()
                    return None
                covered_dependencies.append({
                    "kind": "image_attachment",
                    "source_id": attachment_id,
                    "mime_type": attachment["mime_type"],
                    "size_bytes": attachment["size_bytes"],
                    "sha256": attachment["sha256"],
                })
            covered_dependencies.extend(
                library_dependencies[key] for key in sorted(library_dependencies)
            )
            canonical_dependencies = canonical_manifest.get("dependencies")
            if (
                not isinstance(canonical_dependencies, list)
                or any(dependency not in canonical_dependencies for dependency in covered_dependencies)
            ):
                connection.commit()
                return None
            connection.commit()

        manifest = {
            **{
                key: canonical_manifest[key]
                for key in (
                    "schema_version", "source_kind", "message_fingerprint_version",
                    "dependency_revision_version", "conversation_id", "timeline_generation",
                )
            },
            "messages": [dict(entry) for entry in covered_entries],
            "dependencies": covered_dependencies,
        }
        with self._connection() as connection:
            coverage = self._context_summary_manifest_coverage(
                connection, conversation_id, manifest
            )
        return manifest if coverage == (len(covered_entries), covered_entries[-1]["position"]) else None

    @classmethod
    def select_context_messages_from_snapshot(
        cls,
        snapshot: dict[str, Any],
        client_message_ids: list[str],
        current_client_message_id: str,
    ) -> dict[str, list[dict[str, Any]]]:
        """Select inference and untouched source rows from a captured DB snapshot."""
        cls._validate_context_message_selection(
            client_message_ids, current_client_message_id
        )
        if not isinstance(snapshot, dict):
            raise ValueError("Conversation source snapshot is invalid.")
        all_messages = snapshot.get("all_messages")
        linked_requests_by_message = snapshot.get("linked_requests_by_message")
        if not isinstance(all_messages, list) or not isinstance(linked_requests_by_message, dict):
            raise ValueError("Conversation source snapshot is incomplete.")

        users = {
            message["client_message_id"]: message
            for message in all_messages
            if message["role"] == "user"
            and isinstance(message.get("client_message_id"), str)
        }
        selected_users = []
        previous_position = -1
        for client_message_id in client_message_ids:
            user_message = users.get(client_message_id)
            if user_message is None:
                raise ConversationNotFoundError(
                    "A selected context message does not belong to this conversation."
                )
            position = int(user_message["position"])
            if position <= previous_position:
                raise ValueError("Context message IDs must follow conversation order.")
            previous_position = position
            selected_users.append(user_message)

        selected_messages: list[dict[str, Any]] = []
        source_messages: list[dict[str, Any]] = []
        messages_by_id = {message["id"]: message for message in all_messages}
        for user_message in selected_users:
            if user_message["client_message_id"] == current_client_message_id:
                selected_messages.append(user_message)
                source_messages.append(user_message)
                continue

            request_ids = {
                str(user_message["request_id"])
            } if user_message.get("request_id") is not None else set()
            request_ids.update(
                linked_requests_by_message.get(user_message["id"], set())
            )
            assistant_messages = [
                message for message in all_messages
                if message["role"] == "assistant"
                and (
                    (
                        message.get("request_id") is not None
                        and str(message["request_id"]) in request_ids
                    )
                    or message.get("client_message_id")
                    == f"assistant-{user_message['client_message_id']}"
                )
            ]
            for assistant_message in reversed(assistant_messages):
                eligible_pair = cls._eligible_branch_prefix(
                    [user_message, assistant_message], 2
                )
                if eligible_pair:
                    selected_messages.extend(eligible_pair)
                    source_messages.extend(
                        messages_by_id[item["id"]] for item in eligible_pair
                    )
                    break

        return {
            "selected_messages": selected_messages,
            "source_messages": source_messages,
        }

    def get_context_snapshot_for_turn(
        self,
        conversation_id: str,
        client_message_ids: list[str],
        current_client_message_id: str,
    ) -> dict[str, Any]:
        """Return conversation history and selected turn rows from one DB snapshot."""
        snapshot = self.get_context_source_snapshot(conversation_id)
        selected = self.select_context_messages_from_snapshot(
            snapshot, client_message_ids, current_client_message_id
        )
        return {**snapshot, **selected}

    def get_context_messages_for_turn(
        self,
        conversation_id: str,
        client_message_ids: list[str],
        current_client_message_id: str,
    ) -> list[dict[str, Any]]:
        """Return selected completed turns plus the current user message."""
        snapshot = self.get_context_snapshot_for_turn(
            conversation_id, client_message_ids, current_client_message_id
        )
        return snapshot["selected_messages"]

    def link_message_to_request(
        self,
        conversation_id: str,
        message_id: str,
        request_id: str | int,
        *,
        expected_request_id: str | None = None,
    ) -> dict[str, Any]:
        if request_id is None or not str(request_id):
            raise ValueError("Request ID cannot be empty.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if expected_request_id is None:
                cursor = connection.execute(
                    """
                    UPDATE messages SET request_id = ?
                    WHERE id = ? AND conversation_id = ? AND is_backup = 0
                    """,
                    (str(request_id), message_id, conversation_id),
                )
            else:
                cursor = connection.execute(
                    """
                    UPDATE messages SET request_id = ?
                    WHERE id = ? AND conversation_id = ? AND request_id = ? AND is_backup = 0
                    """,
                    (str(request_id), message_id, conversation_id, expected_request_id),
                )
            if cursor.rowcount != 1:
                connection.rollback()
                message = (
                    "Conversation message claim is no longer active."
                    if expected_request_id is not None
                    else "Conversation message not found."
                )
                raise ConversationNotFoundError(message)
            row = connection.execute(
                "SELECT * FROM messages WHERE id = ?",
                (message_id,),
            ).fetchone()
            connection.execute(
                """
                INSERT OR REPLACE INTO message_requests(
                    request_id, message_id, conversation_id, created_at
                ) VALUES (?, ?, ?, ?)
                """,
                (str(request_id), message_id, conversation_id, time.time()),
            )
            connection.execute(
                "UPDATE conversations SET updated_at = MAX(updated_at, ?) WHERE id = ?",
                (time.time(), conversation_id),
            )
            connection.commit()
        return self._message(row)

    def update_pending_message_generation_options(
        self,
        conversation_id: str,
        message_id: str,
        client_message_id: str,
        generation_options: dict[str, Any],
    ) -> dict[str, Any]:
        """Update settings on a branch prompt only before its first submission."""
        serialized = self._serialize_generation_options(generation_options)
        if serialized is None:
            raise ValueError("Generation options are required for a pending branch prompt.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                """
                SELECT messages.*, conversations.parent_conversation_id
                FROM messages
                JOIN conversations ON conversations.id = messages.conversation_id
                WHERE messages.id = ? AND messages.conversation_id = ?
                    AND messages.role = 'user' AND messages.is_backup = 0
                """,
                (message_id, conversation_id),
            ).fetchone()
            if (
                row is None
                or row["client_message_id"] != client_message_id
                or row["parent_conversation_id"] is None
                or client_message_id != f"branch-{conversation_id}"
                or row["request_id"] is not None
            ):
                connection.rollback()
                raise ValueError("Only an unsubmitted branch prompt can change generation settings.")
            connection.execute(
                "UPDATE messages SET generation_options_json = ? WHERE id = ?",
                (serialized, message_id),
            )
            updated = connection.execute(
                "SELECT * FROM messages WHERE id = ?", (message_id,)
            ).fetchone()
            connection.commit()
        return self._message(updated)

    def claim_message_for_request(
        self,
        conversation_id: str,
        message_id: str,
        claim_id: str,
    ) -> dict[str, Any] | None:
        """Atomically claim an unlinked user message for one inference submission.

        Returns None when another request has already claimed the message.
        The claim is stored in the existing request_id column so a process
        restart can reconcile a submission interrupted before scheduler linkage.
        """
        if not isinstance(claim_id, str) or not claim_id:
            raise ValueError("Request claim ID cannot be empty.")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                """
                UPDATE messages SET request_id = ?
                WHERE id = ? AND conversation_id = ?
                  AND role = 'user' AND request_id IS NULL AND is_backup = 0
                """,
                (claim_id, message_id, conversation_id),
            )
            if cursor.rowcount != 1:
                connection.rollback()
                exists = connection.execute(
                    "SELECT 1 FROM messages WHERE id = ? AND conversation_id = ? AND is_backup = 0",
                    (message_id, conversation_id),
                ).fetchone()
                if exists is None:
                    raise ConversationNotFoundError("Conversation message not found.")
                return None
            row = connection.execute(
                "SELECT * FROM messages WHERE id = ?",
                (message_id,),
            ).fetchone()
            connection.execute(
                "UPDATE conversations SET updated_at = MAX(updated_at, ?) WHERE id = ?",
                (time.time(), conversation_id),
            )
            connection.commit()
        return self._message(row)

    _TOOL_EVENT_STATUSES = frozenset({
        "pending", "awaiting_approval", "running", "completed",
        "failed", "cancelled", "interrupted",
    })
    _TOOL_EVENT_TRANSITIONS = {
        "pending": frozenset({"awaiting_approval", "running", "failed", "interrupted"}),
        "awaiting_approval": frozenset({"running", "failed", "cancelled", "interrupted"}),
        "running": frozenset({"completed", "failed", "cancelled", "interrupted"}),
    }

    @staticmethod
    def _serialize_tool_event_json(value: Any, *, limit: int, field: str) -> str:
        try:
            encoded = json.dumps(
                value, ensure_ascii=False, separators=(",", ":"),
                allow_nan=False,
            )
            encoded_size = len(encoded.encode("utf-8"))
        except (TypeError, ValueError, RecursionError, UnicodeEncodeError) as exc:
            raise ValueError(f"Tool event {field} must be valid JSON data.") from exc
        if encoded_size > limit:
            raise ValueError(f"Tool event {field} exceeds the {limit}-byte limit.")
        return encoded

    @staticmethod
    def _tool_event(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "conversation_id": row["conversation_id"],
            "request_id": row["request_id"],
            "plugin_id": row["plugin_id"],
            "component_id": row["component_id"],
            "action_id": row["action_id"],
            "status": row["status"],
            "arguments": json.loads(row["arguments_json"]),
            "result": json.loads(row["result_json"]) if row["result_json"] is not None else None,
            "error": json.loads(row["error_json"]) if row["error_json"] is not None else None,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create_tool_event(
        self,
        conversation_id: str,
        plugin_id: str,
        component_id: str,
        action_id: str,
        *,
        request_id: str | int | None = None,
        arguments: Any = None,
        status: str = "pending",
        event_id: str | None = None,
        tool_call_id: str | None = None,
        tool_name: str | None = None,
    ) -> dict[str, Any]:
        """Persist a Tool action event; it is history, never a runnable queue item."""
        import re

        identity_pattern = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
        for value, label in (
            (plugin_id, "plugin_id"),
            (component_id, "component_id"),
            (action_id, "action_id"),
        ):
            if not isinstance(value, str) or not identity_pattern.fullmatch(value):
                raise ValueError(f"Tool event {label} is invalid.")
        if request_id is not None and (
            isinstance(request_id, bool) or not isinstance(request_id, (str, int))
            or not str(request_id) or len(str(request_id)) > 128
        ):
            raise ValueError("Tool event request_id must be bounded text or an integer.")
        if not isinstance(status, str) or status not in {"pending", "awaiting_approval", "running"}:
            raise ValueError("New Tool events must start in a non-terminal state.")
        event_id = event_id or uuid.uuid4().hex
        if (
            not isinstance(event_id, str) or len(event_id) != 32
            or any(char not in "0123456789abcdef" for char in event_id)
        ):
            raise ValueError("Tool event ID must be a generated 32-character hexadecimal ID.")
        if (tool_call_id is None) != (tool_name is None):
            raise ValueError("Tool-call summary requires both call ID and Tool name.")
        if tool_call_id is not None and (
            not isinstance(tool_call_id, str) or not tool_call_id or len(tool_call_id) > 128
            or not isinstance(tool_name, str) or not tool_name or len(tool_name) > 256
        ):
            raise ValueError("Tool-call summary identity is invalid.")
        arguments_json = self._serialize_tool_event_json(
            {} if arguments is None else arguments,
            limit=256 * 1024,
            field="arguments",
        )
        call_summary_json = None
        call_summary_sha256 = None
        if tool_call_id is not None and tool_name is not None:
            call_arguments = json.loads(arguments_json)
            call_summary_json = self._serialize_tool_event_json(
                {
                    "id": tool_call_id,
                    "type": "function",
                    "function": {
                        "name": tool_name,
                        "arguments": call_arguments,
                    },
                },
                limit=512 * 1024,
                field="Tool-call summary",
            )
            source_identity_json = self._serialize_tool_event_json(
                {
                    "tool_event_id": event_id,
                    "tool_call_id": tool_call_id,
                    "tool_name": tool_name,
                    "call_arguments": call_arguments,
                },
                limit=512 * 1024,
                field="Tool-call summary source",
            )
            call_summary_sha256 = hashlib.sha256(
                source_identity_json.encode("utf-8")
            ).hexdigest()
        now = time.time()
        with self._connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    INSERT INTO tool_events(
                        id, conversation_id, request_id, plugin_id, component_id,
                        action_id, status, arguments_json, result_json, error_json,
                        created_at, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, NULL, ?, ?)
                    """,
                    (
                        event_id, conversation_id,
                        str(request_id) if request_id is not None else None,
                        plugin_id, component_id, action_id, status,
                        arguments_json, now, now,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM tool_events WHERE id = ?", (event_id,)
                ).fetchone()
                if call_summary_json is not None:
                    connection.execute(
                        """
                        INSERT INTO conversation_tool_call_summaries(
                            tool_event_id, conversation_id, tool_call_id, tool_name,
                            source_sha256, summary_json, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            event_id, conversation_id, tool_call_id, tool_name,
                            call_summary_sha256, call_summary_json, now, now,
                        ),
                    )
                connection.execute(
                    "UPDATE conversations SET updated_at = MAX(updated_at, ?) WHERE id = ?",
                    (now, conversation_id),
                )
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise ConversationNotFoundError(
                    "Conversation not found or Tool event identity already exists."
                ) from exc
        return self._tool_event(row)

    def update_tool_event(
        self,
        conversation_id: str,
        event_id: str,
        status: str,
        *,
        result: Any = None,
        error: Any = None,
    ) -> dict[str, Any]:
        """Advance one Tool event through its lifecycle without reopening terminal states."""
        if not isinstance(status, str) or status not in self._TOOL_EVENT_STATUSES:
            raise ValueError("Tool event status is invalid.")
        if result is not None and error is not None:
            raise ValueError("Tool event cannot contain both a result and an error.")
        result_json = (
            self._serialize_tool_event_json(result, limit=1024 * 1024, field="result")
            if result is not None else None
        )
        error_json = (
            self._serialize_tool_event_json(error, limit=16 * 1024, field="error")
            if error is not None else None
        )
        now = time.time()
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM tool_events WHERE id = ? AND conversation_id = ?",
                (event_id, conversation_id),
            ).fetchone()
            if row is None:
                connection.rollback()
                raise ConversationNotFoundError("Tool event not found.")
            if status not in self._TOOL_EVENT_TRANSITIONS.get(row["status"], frozenset()):
                connection.rollback()
                raise ConversationOperationConflictError(
                    f"Tool event cannot transition from {row['status']} to {status}."
                )
            if status == "completed" and error is not None:
                connection.rollback()
                raise ValueError("Completed Tool events cannot contain an error.")
            if status in {"failed", "interrupted"} and result is not None:
                connection.rollback()
                raise ValueError("Failed or interrupted Tool events cannot contain a result.")
            if status in {"failed", "interrupted"} and error_json is None:
                error_json = self._serialize_tool_event_json(
                    {"code": status, "message": "Tool operation did not complete."},
                    limit=16 * 1024,
                    field="error",
                )
            connection.execute(
                """
                UPDATE tool_events
                SET status = ?, result_json = ?, error_json = ?, updated_at = ?
                WHERE id = ? AND conversation_id = ?
                """,
                (status, result_json, error_json, now, event_id, conversation_id),
            )
            updated = connection.execute(
                "SELECT * FROM tool_events WHERE id = ?", (event_id,)
            ).fetchone()
            connection.execute(
                "UPDATE conversations SET updated_at = MAX(updated_at, ?) WHERE id = ?",
                (now, conversation_id),
            )
            connection.commit()
        return self._tool_event(updated)

    def get_tool_event(self, event_id: str) -> dict[str, Any]:
        """Return one globally unique Tool event by its durable identity."""
        if (
            not isinstance(event_id, str)
            or len(event_id) != 32
            or any(char not in "0123456789abcdef" for char in event_id)
        ):
            raise ValueError("Tool event identity is invalid.")
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM tool_events WHERE id = ?", (event_id,)
            ).fetchone()
        if row is None:
            raise ConversationNotFoundError("Tool event not found.")
        return self._tool_event(row)

    def list_tool_events(
        self, conversation_id: str, *, limit: int = 200
    ) -> list[dict[str, Any]]:
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 1000:
            raise ValueError("Tool event limit must be between 1 and 1000.")
        with self._connection() as connection:
            exists = connection.execute(
                "SELECT 1 FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if exists is None:
                raise ConversationNotFoundError("Conversation not found.")
            rows = connection.execute(
                """
                SELECT * FROM tool_events
                WHERE conversation_id = ? AND is_backup = 0
                ORDER BY created_at, id
                LIMIT ?
                """,
                (conversation_id, limit),
            ).fetchall()
        return [self._tool_event(row) for row in rows]

    def mark_incomplete_tool_events_interrupted(
        self, conversation_id: str | None = None
    ) -> int:
        """Mark abandoned operations interrupted; never resume them after restart."""
        now = time.time()
        error_json = self._serialize_tool_event_json(
            {"code": "interrupted", "message": "Application stopped before the Tool operation completed."},
            limit=16 * 1024,
            field="error",
        )
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            if conversation_id is None:
                cursor = connection.execute(
                    """
                    UPDATE tool_events
                    SET status = 'interrupted', error_json = ?, updated_at = ?
                    WHERE status IN ('pending', 'awaiting_approval', 'running')
                    """,
                    (error_json, now),
                )
            else:
                cursor = connection.execute(
                    """
                    UPDATE tool_events
                    SET status = 'interrupted', error_json = ?, updated_at = ?
                    WHERE conversation_id = ?
                      AND status IN ('pending', 'awaiting_approval', 'running')
                    """,
                    (error_json, now, conversation_id),
                )
            connection.commit()
        return cursor.rowcount

    def create_attachment(
        self,
        *,
        attachment_id: str,
        conversation_id: str,
        storage_key: str,
        mime_type: str,
        size_bytes: int,
        sha256: str,
    ) -> dict[str, Any]:
        if (
            not isinstance(attachment_id, str)
            or len(attachment_id) != 32
            or any(char not in "0123456789abcdef" for char in attachment_id)
        ):
            raise ValueError("Attachment ID must be a 32-character generated ID.")
        if (
            not isinstance(storage_key, str)
            or len(storage_key) != 39
            or storage_key[2] != "/"
            or storage_key[-4:] != ".bin"
            or storage_key[:2] != storage_key[3:5]
            or any(char not in "0123456789abcdef" for char in storage_key[:2] + storage_key[3:35])
        ):
            raise ValueError("Attachment storage key is invalid.")
        if mime_type not in {"image/jpeg", "image/png", "image/webp"}:
            raise ValueError("Unsupported attachment MIME type.")
        if isinstance(size_bytes, bool) or not isinstance(size_bytes, int) or not 1 <= size_bytes <= 8 * 1024 * 1024:
            raise ValueError("Attachment size is outside the permitted limit.")
        if (
            not isinstance(sha256, str)
            or len(sha256) != 64
            or any(char not in "0123456789abcdef" for char in sha256)
        ):
            raise ValueError("Attachment SHA-256 digest is invalid.")
        created_at = time.time()
        with self._connection() as connection:
            try:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute(
                    """
                    INSERT INTO attachments(
                        id, conversation_id, storage_key, mime_type,
                        size_bytes, sha256, created_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        attachment_id, conversation_id, storage_key, mime_type,
                        size_bytes, sha256, created_at,
                    ),
                )
                row = connection.execute(
                    "SELECT * FROM attachments WHERE id = ?", (attachment_id,)
                ).fetchone()
                connection.commit()
            except sqlite3.IntegrityError as exc:
                connection.rollback()
                raise ValueError("Attachment ID, storage key, or conversation is invalid.") from exc
        return self._attachment(row)

    @staticmethod
    def _attachment(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "id": row["id"],
            "conversation_id": row["conversation_id"],
            "storage_key": row["storage_key"],
            "mime_type": row["mime_type"],
            "size_bytes": row["size_bytes"],
            "sha256": row["sha256"],
            "created_at": row["created_at"],
        }

    def get_attachment(self, attachment_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM attachments WHERE id = ?", (attachment_id,)
            ).fetchone()
        if row is None:
            raise ConversationNotFoundError("Attachment not found.")
        return self._attachment(row)

    def list_attachments(self, conversation_id: str) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT * FROM attachments
                WHERE conversation_id = ?
                ORDER BY created_at, id
                """,
                (conversation_id,),
            ).fetchall()
        return [self._attachment(row) for row in rows]

    def delete_attachment(self, attachment_id: str) -> bool:
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            cursor = connection.execute(
                "DELETE FROM attachments WHERE id = ?", (attachment_id,)
            )
            connection.commit()
        return cursor.rowcount == 1

    def delete_conversation_with_attachments(
        self, conversation_id: str
    ) -> tuple[bool, list[dict[str, Any]]]:
        """Delete a conversation and atomically return its attachment metadata."""
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            rows = connection.execute(
                "SELECT * FROM attachments WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchall()
            cursor = connection.execute(
                "DELETE FROM conversations WHERE id = ?",
                (conversation_id,),
            )
            connection.commit()
        return cursor.rowcount == 1, [self._attachment(row) for row in rows]

    def delete_conversation(self, conversation_id: str) -> bool:
        deleted, _ = self.delete_conversation_with_attachments(conversation_id)
        return deleted
