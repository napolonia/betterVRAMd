"""Per-logical-turn state for the Worker-owned managed Context handler.

The initial managed handler deliberately preserves the candidate and accepts
validation. Budgeting and compaction are layered onto this session in P8.5
Group D; the session already owns the state and lifecycle they require.
"""

from __future__ import annotations

import copy
import threading
from collections.abc import Mapping
from typing import Any


class ContextSessionError(RuntimeError):
    """Raised when a managed Context event violates its turn/session contract."""


class ManagedContextSessionStore:
    """Keep the current candidate and pinned source isolated by logical turn."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._sessions: dict[str, dict[str, Any]] = {}

    def handle_event(
        self,
        model_turn_request_id: int,
        event: dict[str, Any],
    ) -> dict[str, Any]:
        if not isinstance(event, dict):
            raise ContextSessionError("Managed Context event must be an object.")
        turn_id = event.get("turn_id")
        if not isinstance(turn_id, str) or not turn_id:
            raise ContextSessionError("Managed Context event is missing its logical turn ID.")

        event_type = event.get("type")
        if (
            isinstance(model_turn_request_id, bool)
            or not isinstance(model_turn_request_id, int)
            or model_turn_request_id <= 0
        ):
            raise ContextSessionError("Managed Context event has an invalid model-turn request ID.")
        if event_type == "context_prepare":
            return self._prepare(model_turn_request_id, turn_id, event)
        if event_type == "context_validate":
            return self._validate(model_turn_request_id, turn_id, event)
        raise ContextSessionError("Unsupported managed Context event type.")

    def _prepare(
        self,
        model_turn_request_id: int,
        turn_id: str,
        event: dict[str, Any],
    ) -> dict[str, Any]:
        messages = event.get("messages")
        provenance = event.get("provenance")
        source_manifest = event.get("source_manifest")
        conversation_id = event.get("conversation_id")
        stage_id = event.get("stage_id")
        stage_sequence = event.get("stage_sequence")
        candidate_revision = event.get("candidate_revision")
        if not isinstance(messages, list) or not isinstance(provenance, list):
            raise ContextSessionError("Managed Context preparation requires message and provenance arrays.")
        if len(messages) != len(provenance):
            raise ContextSessionError("Managed Context messages and provenance must be aligned.")
        if not isinstance(source_manifest, Mapping):
            raise ContextSessionError("Managed Context preparation requires a pinned source manifest.")
        if not isinstance(conversation_id, str) or not conversation_id:
            raise ContextSessionError("Managed Context preparation requires a conversation ID.")
        if not isinstance(stage_id, str) or not stage_id:
            raise ContextSessionError("Managed Context preparation requires a stage ID.")
        if (
            isinstance(stage_sequence, bool)
            or not isinstance(stage_sequence, int)
            or stage_sequence < 1
            or isinstance(candidate_revision, bool)
            or not isinstance(candidate_revision, int)
            or candidate_revision != 0
        ):
            raise ContextSessionError("A newly prepared Context stage must start at revision zero.")

        snapshot = {
            "model_turn_request_id": model_turn_request_id,
            "conversation_id": conversation_id,
            "source_manifest": copy.deepcopy(dict(source_manifest)),
            "messages": copy.deepcopy(messages),
            "provenance": copy.deepcopy(provenance),
            "instructions": copy.deepcopy(event.get("instructions", {})),
            "request_config": copy.deepcopy(event.get("request_config", {})),
            "dependencies": copy.deepcopy(event.get("dependencies", {})),
            "stage_id": stage_id,
            "stage_sequence": stage_sequence,
            "candidate_revision": 0,
            "last_measurements": None,
        }
        with self._lock:
            current = self._sessions.get(turn_id)
            if current is not None:
                if current["model_turn_request_id"] != model_turn_request_id:
                    raise ContextSessionError(
                        "The native model-turn request changed during a logical turn."
                    )
                if (
                    current["conversation_id"] != conversation_id
                    or current["source_manifest"] != snapshot["source_manifest"]
                ):
                    raise ContextSessionError(
                        "The pinned Context source changed during a logical turn."
                    )
                if stage_sequence != current["stage_sequence"] + 1:
                    raise ContextSessionError(
                        "A Tool continuation must advance the Context stage sequence exactly once."
                    )
            elif stage_sequence != 1:
                raise ContextSessionError(
                    "The first managed Context stage must have sequence one."
                )
            self._sessions[turn_id] = snapshot

        return {
            "outcome": "ready",
            "messages": copy.deepcopy(messages),
            "provenance": copy.deepcopy(provenance),
        }

    def _validate(
        self,
        model_turn_request_id: int,
        turn_id: str,
        event: dict[str, Any],
    ) -> dict[str, Any]:
        with self._lock:
            session = self._sessions.get(turn_id)
            if session is None:
                raise ContextSessionError("Context validation arrived without a prepared logical turn.")
            if session["model_turn_request_id"] != model_turn_request_id:
                raise ContextSessionError(
                    "Context validation belongs to a different native model-turn request."
                )
            if (
                event.get("stage_id") != session["stage_id"]
                or event.get("stage_sequence") != session["stage_sequence"]
                or event.get("candidate_revision") != session["candidate_revision"]
            ):
                raise ContextSessionError(
                    "Context validation does not match the currently prepared candidate."
                )
            session["last_measurements"] = {
                key: copy.deepcopy(event.get(key))
                for key in (
                    "server_token_count",
                    "model_position_count",
                    "slot_context_capacity",
                    "output_token_limit",
                    "modality",
                    "mtmd_used",
                    "media_position_count",
                )
                if key in event
            }
        # Managed mode is intentionally fail-closed until Group D installs
        # the actual budget/compaction policy. Selecting it early must never
        # silently fall back to unbounded pass-through inference.
        return {
            "decision": "fail",
            "error": {
                "code": "context_policy_unavailable",
                "message": "Managed Context budgeting policy is not implemented yet.",
            },
        }

    def replace_candidate(
        self,
        turn_id: str,
        *,
        stage_id: str,
        stage_sequence: int,
        current_revision: int,
        messages: list[dict[str, Any]],
        provenance: list[dict[str, Any]],
    ) -> int:
        """Atomically install the next candidate revision for a native re-route."""
        if not isinstance(messages, list) or not isinstance(provenance, list):
            raise ContextSessionError("A revised Context candidate requires message and provenance arrays.")
        if len(messages) != len(provenance):
            raise ContextSessionError("Revised Context messages and provenance must be aligned.")
        with self._lock:
            session = self._sessions.get(turn_id)
            if session is None:
                raise ContextSessionError("Cannot revise a missing managed Context session.")
            if (
                session["stage_id"] != stage_id
                or session["stage_sequence"] != stage_sequence
                or session["candidate_revision"] != current_revision
            ):
                raise ContextSessionError("Context candidate revision is stale or mismatched.")
            next_revision = current_revision + 1
            session["messages"] = copy.deepcopy(messages)
            session["provenance"] = copy.deepcopy(provenance)
            session["candidate_revision"] = next_revision
            session["last_measurements"] = None
            return next_revision

    def get_session(self, turn_id: str) -> dict[str, Any] | None:
        """Return a detached session snapshot for diagnostics and focused tests."""
        with self._lock:
            session = self._sessions.get(turn_id)
            return copy.deepcopy(session) if session is not None else None

    def discard_turn(self, turn_id: str | None) -> None:
        if not isinstance(turn_id, str) or not turn_id:
            return
        with self._lock:
            self._sessions.pop(turn_id, None)

    def clear(self) -> None:
        with self._lock:
            self._sessions.clear()

    @property
    def active_turn_ids(self) -> tuple[str, ...]:
        with self._lock:
            return tuple(self._sessions)
