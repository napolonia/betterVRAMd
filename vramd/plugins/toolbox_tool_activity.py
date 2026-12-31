"""Application-owned live Tool activity correlation and publication.

Worker/API transports may subscribe callbacks for an in-flight request, while
the canonical Toolbox dispatcher publishes operation-started events here. The
service owns callback identity, bounds and activity payload construction.
"""
from __future__ import annotations

import logging
import threading
from typing import Any, Callable

logger = logging.getLogger(__name__)


class ToolboxToolActivityService:
    """Correlate declared Tool operation starts with live Worker activity."""

    def __init__(self, *, state: Any) -> None:
        self.state = state
        self._stream_publisher: Callable[[int, dict[str, Any]], None] | None = None

    def bind_stream_publisher(
        self, publisher: Callable[[int, dict[str, Any]], None]
    ) -> None:
        """Bind the host's transport for activity without a live callback."""
        if not callable(publisher):
            raise TypeError("Tool activity stream publisher must be callable.")
        self._stream_publisher = publisher

    def register(
        self, request_id: str | int, tool_call_id: str, callback: Any
    ) -> None:
        if not isinstance(tool_call_id, str) or not tool_call_id:
            raise ValueError("Tool activity call identity is invalid.")
        if not callable(callback):
            raise TypeError("Tool activity callback must be callable.")
        key = (str(request_id), tool_call_id)
        with self.state.activity_callbacks_lock:
            if key in self.state.activity_callbacks:
                raise RuntimeError("A live Tool activity callback is already registered.")
            if len(self.state.activity_callbacks) >= 128:
                raise RuntimeError("Too many live Tool activity callbacks are registered.")
            self.state.activity_callbacks[key] = callback

    def unregister(self, request_id: str | int, tool_call_id: str) -> None:
        key = (str(request_id), tool_call_id)
        with self.state.activity_callbacks_lock:
            self.state.activity_callbacks.pop(key, None)

    def publish_event(self, event: dict[str, Any]) -> None:
        """Publish one bounded durable event snapshot to its live Worker callback."""
        if not isinstance(event, dict):
            return
        request_id = event.get("request_id")
        tool_call_id = event.get("tool_call_id")
        event_id = event.get("id")
        if request_id is None or not isinstance(event_id, str):
            return
        request_key = str(request_id)
        callback = None
        if isinstance(tool_call_id, str) and tool_call_id:
            with self.state.activity_callbacks_lock:
                callback = self.state.activity_callbacks.get((request_key, tool_call_id))
        activity = {
            "activity_id": (
                f"{request_key}:{tool_call_id}"
                if isinstance(tool_call_id, str) and tool_call_id
                else f"{request_key}:{event_id}"
            ),
            "tool_call_id": tool_call_id,
            "request_id": request_key,
            "name": (
                event.get("tool_name")
                if isinstance(event.get("tool_name"), str) and event.get("tool_name")
                else event.get("component_id")
            ),
            "plugin_id": event.get("plugin_id"),
            "action_id": event.get("action_id"),
            "status": event.get("status"),
            "tool_event_id": event_id,
        }
        if callable(callback):
            try:
                callback(activity)
            except Exception:
                logger.exception(
                    "Could not publish durable Tool activity for event %s", event_id
                )
            return
        publisher = self._stream_publisher
        if publisher is not None and request_key.isdigit():
            try:
                publisher(int(request_key), {
                    "type": "delta",
                    "channel": "tool_activity",
                    "token": activity,
                })
            except Exception:
                logger.exception(
                    "Could not publish durable Tool activity for event %s", event_id
                )

    def publish_started(
        self,
        *,
        request_id: str | int | None,
        tool_call_id: str | None,
        tool_name: str | None,
        plugin_id: str,
        component_id: str,
        action_id: str,
        arguments: dict[str, Any],
        tool_event_id: str,
    ) -> None:
        if request_id is None:
            return
        request_key = str(request_id)
        callback = None
        if isinstance(tool_call_id, str) and tool_call_id:
            with self.state.activity_callbacks_lock:
                callback = self.state.activity_callbacks.get((request_key, tool_call_id))
        activity = {
            "activity_id": (
                f"{request_key}:{tool_call_id}"
                if isinstance(tool_call_id, str) and tool_call_id
                else f"{request_key}:{tool_event_id}"
            ),
            "tool_call_id": tool_call_id,
            "request_id": request_key,
            "name": tool_name if isinstance(tool_name, str) and tool_name else component_id,
            "plugin_id": plugin_id,
            "action_id": action_id,
            "arguments": arguments,
            "status": "running",
            "tool_event_id": tool_event_id,
        }
        if callable(callback):
            try:
                callback(activity)
            except Exception:
                logger.exception(
                    "Could not publish running Tool activity for event %s",
                    tool_event_id,
                )
            return
        publisher = self._stream_publisher
        if publisher is not None and request_key.isdigit():
            try:
                publisher(int(request_key), {
                    "type": "delta",
                    "channel": "tool_activity",
                    "token": activity,
                })
            except Exception:
                logger.exception(
                    "Could not publish resumed Tool activity for event %s",
                    tool_event_id,
                )


__all__ = ["ToolboxToolActivityService"]
