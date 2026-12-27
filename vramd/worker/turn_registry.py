"""Live native Worker-turn handoff for Tool outcomes.

The registry connects an approval/event identity to the still-running Worker
turn. It does not own inference, Tool execution, or message construction.
"""
from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class _LiveTurn:
    request_id: str
    turn_id: str
    submit_tool_result: Callable[[dict[str, Any]], Any]


@dataclass(frozen=True)
class _PendingApproval:
    request_id: str
    approval_request_id: str
    tool_event_id: str
    turn_id: str
    tool_call_id: str
    summary_enabled: bool = False


class LiveWorkerTurnRegistry:
    """Correlate approval resolution with an existing native Worker turn."""

    _RESULT_STATUSES = frozenset({"completed", "denied", "failed"})

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._turns: dict[str, _LiveTurn] = {}
        self._approvals: dict[tuple[str, str], _PendingApproval] = {}

    def register_turn(
        self,
        *,
        request_id: str,
        turn_id: str,
        submit_tool_result: Callable[[dict[str, Any]], Any],
    ) -> None:
        if not isinstance(request_id, str) or not request_id:
            raise ValueError("request_id must be a non-empty string")
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("turn_id must be a non-empty string")
        if not callable(submit_tool_result):
            raise TypeError("submit_tool_result must be callable")
        with self._lock:
            if turn_id in self._turns:
                raise ValueError("Worker turn is already registered")
            self._turns[turn_id] = _LiveTurn(
                request_id=request_id,
                turn_id=turn_id,
                submit_tool_result=submit_tool_result,
            )

    def register_approval(
        self,
        *,
        request_id: str,
        tool_event_id: str,
        turn_id: str,
        tool_call_id: str,
        approval_request_id: str | None = None,
        summary_enabled: bool = False,
    ) -> None:
        approval_request_id = approval_request_id or request_id
        values = (request_id, approval_request_id, tool_event_id, turn_id, tool_call_id)
        if any(not isinstance(value, str) or not value for value in values):
            raise ValueError("approval identity fields must be non-empty strings")
        if type(summary_enabled) is not bool:
            raise ValueError("summary_enabled must be a boolean")
        key = (approval_request_id, tool_event_id)
        with self._lock:
            turn = self._turns.get(turn_id)
            if turn is None or turn.request_id != request_id:
                raise ValueError("approval does not belong to a registered Worker turn")
            if key in self._approvals:
                raise ValueError("approval is already registered")
            self._approvals[key] = _PendingApproval(
                request_id=request_id,
                approval_request_id=approval_request_id,
                tool_event_id=tool_event_id,
                turn_id=turn_id,
                tool_call_id=tool_call_id,
                summary_enabled=summary_enabled,
            )

    def deliver_tool_result(
        self,
        *,
        request_id: str,
        turn_id: str,
        tool_call_id: str,
        status: str,
        content: str,
        summary_enabled: bool = False,
        tool_event_id: str | None = None,
    ) -> bool:
        """Submit an immediate Toolbox outcome to its originating live turn."""
        if not isinstance(status, str) or status not in self._RESULT_STATUSES:
            raise ValueError("status must be completed, denied, or failed")
        values = (request_id, turn_id, tool_call_id)
        if any(not isinstance(value, str) or not value for value in values):
            raise ValueError("request and Tool-call identities must be non-empty strings")
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        if type(summary_enabled) is not bool:
            raise ValueError("summary_enabled must be a boolean")
        if tool_event_id is not None and (
            not isinstance(tool_event_id, str) or not tool_event_id
        ):
            raise ValueError("tool_event_id must be non-empty text when supplied")
        with self._lock:
            turn = self._turns.get(turn_id)
            if turn is None or turn.request_id != request_id:
                return False
        payload = {
            "turn_id": turn_id,
            "tool_call_id": tool_call_id,
            "status": status,
            "content": content,
            "summary_enabled": summary_enabled,
        }
        if tool_event_id is not None:
            payload["tool_event_id"] = tool_event_id
        turn.submit_tool_result(payload)
        return True

    def deliver_approval_result(
        self,
        *,
        request_id: str,
        tool_event_id: str,
        status: str,
        content: str,
    ) -> bool:
        """Submit one resolved approval outcome to its original Worker turn.

        Returns False when no live approval mapping exists. The callback runs
        outside the registry lock because it performs an independent IPC call.
        """
        if not isinstance(status, str) or status not in self._RESULT_STATUSES:
            raise ValueError("status must be completed, denied, or failed")
        if (
            not isinstance(request_id, str) or not request_id
            or not isinstance(tool_event_id, str) or not tool_event_id
        ):
            raise ValueError("request_id and tool_event_id must be non-empty strings")
        if not isinstance(content, str):
            raise TypeError("content must be a string")
        key = (request_id, tool_event_id)
        with self._lock:
            approval = self._approvals.get(key)
            if approval is None:
                return False
            turn = self._turns.get(approval.turn_id)
            if turn is None:
                self._approvals.pop(key, None)
                return False
            # Reserve this approval before leaving the lock. A second resolver
            # cannot submit a duplicate result while the IPC acknowledgement waits.
            self._approvals.pop(key)
        payload = {
            "turn_id": approval.turn_id,
            "tool_call_id": approval.tool_call_id,
            "status": status,
            "content": content,
            "summary_enabled": approval.summary_enabled,
            "tool_event_id": approval.tool_event_id,
        }
        try:
            turn.submit_tool_result(payload)
        except Exception:
            # Restore the mapping so a caller can retry after a transient IPC
            # failure, unless the owning turn has already been removed.
            with self._lock:
                if approval.turn_id in self._turns:
                    self._approvals.setdefault(key, approval)
            raise
        return True

    def unregister_turn(self, turn_id: str) -> bool:
        if not isinstance(turn_id, str) or not turn_id:
            raise ValueError("turn_id must be a non-empty string")
        with self._lock:
            if self._turns.pop(turn_id, None) is None:
                return False
            stale = [
                key for key, approval in self._approvals.items()
                if approval.turn_id == turn_id
            ]
            for key in stale:
                self._approvals.pop(key, None)
            return True

    def pending_approval_count(self, turn_id: str | None = None) -> int:
        with self._lock:
            if turn_id is None:
                return len(self._approvals)
            return sum(
                approval.turn_id == turn_id
                for approval in self._approvals.values()
            )
