"""Trusted control operations for active Toolbox Tool executions.

The control service is independent of the HTTP API. It validates events
through the invocation service, which reads persistent chat events or
session-local CLI events, then uses the shared live operation state.
"""
from __future__ import annotations

from typing import Any

from vramd.db import ConversationNotFoundError

from .action_authorization import ActionAuthorizationError


class ToolboxToolOperationControl:
    """Validate durable Tool identity before invoking an exact live process handle."""

    def __init__(
        self, *, database: Any = None, database_provider: Any = None,
        event_reader: Any = None, state: Any
    ) -> None:
        if database is not None and database_provider is not None:
            raise ValueError("Provide database or database_provider, not both.")
        if event_reader is not None and not callable(event_reader):
            raise TypeError("event_reader must be callable.")
        self.database = database
        self.database_provider = database_provider
        self.event_reader = event_reader
        self.state = state

    def _database(self):
        provider = self.database_provider
        return provider() if callable(provider) else self.database

    def read_tool_event(self, operation_id: str):
        reader = self.event_reader
        if callable(reader):
            return reader(operation_id)
        database = self._database()
        if database is None:
            raise RuntimeError("Persistent conversation history is unavailable.")
        return database.get_tool_event(operation_id)

    def cancel_plugin_action(
        self, conversation_id: str, tool_event_id: str
    ) -> dict[str, Any]:
        """Request cooperative cancellation for one exact active Tool event."""
        if (
            not isinstance(conversation_id, str) or not conversation_id.strip()
            or not isinstance(tool_event_id, str) or len(tool_event_id) != 32
            or any(char not in "0123456789abcdef" for char in tool_event_id)
        ):
            raise ActionAuthorizationError(
                "Tool operation identity is invalid.", code="tool_event_identity_invalid"
            )
        try:
            event = self.read_tool_event(tool_event_id)
        except (ConversationNotFoundError, ValueError) as exc:
            raise ActionAuthorizationError(
                "Tool event was not found.", code="tool_event_not_found"
            ) from exc
        except ActionAuthorizationError:
            raise
        except Exception as exc:
            raise ActionAuthorizationError(
                "Tool event could not be read.", code="tool_event_not_found"
            ) from exc
        if not isinstance(event, dict):
            raise ActionAuthorizationError(
                "Tool event was not found.", code="tool_event_not_found"
            )
        if event.get("conversation_id") != conversation_id or event.get("status") != "running":
            raise ActionAuthorizationError(
                "Tool event is not an active operation in this conversation.",
                code="tool_operation_not_active",
            )
        state = self.state
        lock = getattr(state, "lock", None)
        if lock is None:
            raise ActionAuthorizationError(
                "Tool operation is no longer active.", code="tool_operation_not_active"
            )
        with lock:
            active_operations = getattr(state, "active_operations", {})
            active = active_operations.get(tool_event_id)
            if (
                active is None
                or active.get("conversation_id") != conversation_id
                or active.get("plugin_id") != event.get("plugin_id")
                or active.get("component_id") != event.get("component_id")
                or active.get("action_id") != event.get("action_id")
                or active.get("request_id") != (
                    str(event.get("request_id")) if event.get("request_id") is not None else None
                )
                or active.get("tool_call_id") != event.get("tool_call_id")
                or not callable(active.get("cancel"))
            ):
                raise ActionAuthorizationError(
                    "Tool operation is no longer active.",
                    code="tool_operation_not_active",
                )
            cancel = active["cancel"]
            requested = state.cancel_requested
            if tool_event_id in requested:
                raise ActionAuthorizationError(
                    "Cancellation has already been requested for this Tool operation.",
                    code="tool_cancel_already_requested",
                )
            if tool_event_id in state.force_quit_requested:
                raise ActionAuthorizationError(
                    "Force Quit has already been requested for this Tool operation.",
                    code="tool_operation_force_quit_pending",
                )
            requested.add(tool_event_id)
        try:
            cancel()
        except Exception as exc:
            with lock:
                requested.discard(tool_event_id)
            raise ActionAuthorizationError(
                "The active Tool operation could not receive a cancellation request.",
                code=getattr(exc, "code", "tool_cancel_failed"),
            ) from exc
        return {
            "tool_event_id": tool_event_id,
            "conversation_id": conversation_id,
            "cancel_requested": True,
        }

    def consume_cancel_request(self, tool_event_id: str) -> bool:
        state = self.state
        lock = getattr(state, "lock", None)
        if lock is None:
            return False
        with lock:
            requested = getattr(state, "cancel_requested", set())
            if tool_event_id not in requested:
                return False
            requested.discard(tool_event_id)
            return True

    def force_quit_plugin_action(
        self, conversation_id: str, tool_event_id: str
    ) -> dict[str, Any]:
        """Force-quit the execution process for one exact active Tool event."""
        if (
            not isinstance(conversation_id, str) or not conversation_id.strip()
            or not isinstance(tool_event_id, str) or len(tool_event_id) != 32
            or any(char not in "0123456789abcdef" for char in tool_event_id)
        ):
            raise ActionAuthorizationError(
                "Tool operation identity is invalid.", code="tool_event_identity_invalid"
            )
        try:
            event = self.read_tool_event(tool_event_id)
        except (ConversationNotFoundError, ValueError) as exc:
            raise ActionAuthorizationError(
                "Tool event was not found.", code="tool_event_not_found"
            ) from exc
        except ActionAuthorizationError:
            raise
        except Exception as exc:
            raise ActionAuthorizationError(
                "Tool event could not be read.", code="tool_event_not_found"
            ) from exc
        if not isinstance(event, dict):
            raise ActionAuthorizationError(
                "Tool event was not found.", code="tool_event_not_found"
            )
        if event.get("conversation_id") != conversation_id or event.get("status") != "running":
            raise ActionAuthorizationError(
                "Tool event is not an active operation in this conversation.",
                code="tool_operation_not_active",
            )
        state = self.state
        lock = getattr(state, "lock", None)
        if lock is None:
            raise ActionAuthorizationError(
                "Tool operation is no longer active.", code="tool_operation_not_active"
            )
        with lock:
            active_operations = getattr(state, "active_operations", {})
            active = active_operations.get(tool_event_id)
            if (
                active is None
                or active.get("conversation_id") != conversation_id
                or active.get("plugin_id") != event.get("plugin_id")
                or active.get("component_id") != event.get("component_id")
                or active.get("action_id") != event.get("action_id")
                or active.get("request_id") != (
                    str(event.get("request_id")) if event.get("request_id") is not None else None
                )
                or active.get("tool_call_id") != event.get("tool_call_id")
                or not callable(active.get("force_quit"))
            ):
                raise ActionAuthorizationError(
                    "Operation-specific Force Quit is unavailable for this Tool operation.",
                    code="tool_operation_force_quit_unavailable",
                )
            force_quit = active["force_quit"]
            requested = state.force_quit_requested
            if tool_event_id in requested:
                raise ActionAuthorizationError(
                    "Force Quit has already been requested for this Tool operation.",
                    code="tool_operation_force_quit_pending",
                )
            requested.add(tool_event_id)
        try:
            force_quit()
        except Exception as exc:
            with lock:
                requested.discard(tool_event_id)
            raise ActionAuthorizationError(
                "The Tool operation process could not be force-quit and reaped.",
                code=getattr(exc, "code", "tool_force_quit_failed"),
            ) from exc
        return {
            "tool_event_id": tool_event_id,
            "conversation_id": conversation_id,
            "force_quit": True,
        }

    def consume_force_quit_request(self, tool_event_id: str) -> bool:
        state = self.state
        lock = getattr(state, "lock", None)
        if lock is None:
            return False
        with lock:
            requested = getattr(state, "force_quit_requested", set())
            if tool_event_id not in requested:
                return False
            requested.discard(tool_event_id)
            return True


__all__ = ["ToolboxToolOperationControl"]
