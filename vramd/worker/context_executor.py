"""Worker-owned queue for native Context Management stage events."""

from __future__ import annotations

import copy
import logging
import threading
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_CONTEXT_CORRELATION_FIELDS = (
    "model_turn_request_id",
    "turn_id",
    "stage_id",
    "stage_sequence",
    "candidate_revision",
)


@dataclass
class _ContextEventRecord:
    model_turn_request_id: int
    event_data: dict[str, Any]
    key: tuple[Any, ...]
    failure: tuple[str, str] | None = None
    reply_claimed: bool = False


class ContextEventExecutor:
    """Dispatch Context events away from the synchronous IPC reader thread.

    The handler returns only the outcome fields for context_prepared or
    context_decision. This executor adds the immutable correlation tuple and
    submits the reply through the Worker-owned backend.
    """

    def __init__(
        self,
        *,
        submit_prepared: Callable[[Mapping[str, Any]], Any],
        submit_decision: Callable[[Mapping[str, Any]], Any],
        handler: Callable[[int, dict[str, Any]], Mapping[str, Any]] | None = None,
        on_transport_failure: Callable[[BaseException], None] | None = None,
        max_queue_size: int = 64,
    ) -> None:
        if isinstance(max_queue_size, bool) or not isinstance(max_queue_size, int) or max_queue_size < 1:
            raise ValueError("max_queue_size must be a positive integer.")
        self._submit_prepared = submit_prepared
        self._submit_decision = submit_decision
        self._handler = handler
        self._on_transport_failure = on_transport_failure
        self._max_queue_size = max_queue_size
        self._condition = threading.Condition()
        self._queue: deque[_ContextEventRecord] = deque()
        self._overflow: deque[_ContextEventRecord] = deque()
        self._pending: dict[tuple[Any, ...], _ContextEventRecord] = {}
        self._accepting = False
        self._thread: threading.Thread | None = None

    @property
    def is_running(self) -> bool:
        with self._condition:
            return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        with self._condition:
            if self._thread is not None and self._thread.is_alive():
                raise RuntimeError("Context event executor is already running.")
            self._queue.clear()
            self._overflow.clear()
            self._pending.clear()
            self._accepting = True
            self._thread = threading.Thread(
                target=self._run,
                name="bettervramd-context-events",
                daemon=True,
            )
            self._thread.start()

    def enqueue(self, model_turn_request_id: int, event_data: dict[str, Any]) -> None:
        """Accept an event without performing work or waiting for IPC."""
        try:
            if (
                isinstance(model_turn_request_id, bool)
                or not isinstance(model_turn_request_id, int)
                or model_turn_request_id <= 0
                or not isinstance(event_data, dict)
            ):
                logger.error("Ignoring malformed Context event callback input.")
                return
            event_type = event_data.get("type")
            if event_type not in {"context_prepare", "context_validate"}:
                logger.error("Ignoring unsupported Context event type %r.", event_type)
                return
            values = tuple(
                event_data.get(field)
                if field != "model_turn_request_id"
                else model_turn_request_id
                for field in _CONTEXT_CORRELATION_FIELDS
            )
            key = (event_type, *values)
            record = _ContextEventRecord(
                model_turn_request_id=model_turn_request_id,
                event_data=dict(event_data),
                key=key,
            )
            with self._condition:
                if key in self._pending:
                    logger.error("Ignoring duplicate queued Context event %r.", key)
                    return
                self._pending[key] = record
                if not self._accepting:
                    record.failure = (
                        "worker_stopping",
                        "Worker shutdown is in progress.",
                    )
                    self._overflow.append(record)
                elif len(self._queue) >= self._max_queue_size:
                    record.failure = (
                        "context_internal_error",
                        "Context event queue is full.",
                    )
                    self._overflow.append(record)
                else:
                    self._queue.append(record)
                logger.debug(
                    "[CONTEXT_TRACE] phase=event_enqueued request=%s turn=%s event=%s stage=%s sequence=%s revision=%s queue_depth=%s pending=%s failure=%s",
                    model_turn_request_id, event_data.get("turn_id"), event_type,
                    event_data.get("stage_id"), event_data.get("stage_sequence"),
                    event_data.get("candidate_revision"), len(self._queue),
                    len(self._pending), record.failure[0] if record.failure else None,
                )
                self._condition.notify()
        except BaseException as exc:
            # Never propagate executor failures into the framed reader. If an
            # event could not be accepted, closing the peer channel is the
            # only safe way to release its native wait without blocking here.
            logger.exception("Could not enqueue native Context event.")
            self._notify_transport_failure(exc)

    def stop_accepting_and_fail_pending(self) -> None:
        """Stop intake and resolve accepted events before backend shutdown."""
        with self._condition:
            if self._thread is None:
                return
            self._accepting = False
            claimed = []
            for record in self._pending.values():
                if not record.reply_claimed:
                    record.reply_claimed = True
                    claimed.append(record)
            self._condition.notify_all()

        for record in claimed:
            self._submit_claimed_failure(
                record,
                "worker_stopping",
                "Worker shutdown is in progress.",
            )

    def join(self) -> None:
        with self._condition:
            thread = self._thread
        if thread is not None and thread is not threading.current_thread():
            thread.join()
        with self._condition:
            if self._thread is thread:
                self._thread = None
                self._accepting = False

    def _run(self) -> None:
        try:
            self._run_loop()
        except BaseException as exc:
            logger.exception("Context event executor terminated unexpectedly.")
            with self._condition:
                self._accepting = False
                claimed = []
                for record in self._pending.values():
                    if not record.reply_claimed:
                        record.reply_claimed = True
                        claimed.append(record)
                self._condition.notify_all()
            for record in claimed:
                self._submit_claimed_failure(
                    record,
                    "context_internal_error",
                    str(exc) or "Context event executor failed.",
                )
            self._notify_transport_failure(exc)

    def _run_loop(self) -> None:
        while True:
            with self._condition:
                self._condition.wait_for(
                    lambda: bool(self._overflow or self._queue) or not self._accepting
                )
                if self._overflow:
                    record = self._overflow.popleft()
                elif self._queue:
                    record = self._queue.popleft()
                elif not self._accepting:
                    return
                else:
                    continue
                if record.reply_claimed:
                    continue

            if record.failure is not None:
                self._submit_failure(record, *record.failure)
                continue

            try:
                logger.debug(
                    "[CONTEXT_TRACE] phase=handler_begin request=%s turn=%s event=%s stage=%s sequence=%s revision=%s",
                    record.model_turn_request_id, record.event_data.get("turn_id"),
                    record.event_data.get("type"), record.event_data.get("stage_id"),
                    record.event_data.get("stage_sequence"),
                    record.event_data.get("candidate_revision"),
                )
                if self._handler is None:
                    raise RuntimeError("Context Management event handler is not configured.")
                outcome = self._handler(
                    record.model_turn_request_id,
                    dict(record.event_data),
                )
                if not isinstance(outcome, Mapping):
                    raise TypeError("Context event handler must return a mapping.")
                outcome_name = outcome.get("decision", outcome.get("outcome"))
                logger.debug(
                    "[CONTEXT_TRACE] phase=handler_complete request=%s turn=%s event=%s stage=%s sequence=%s revision=%s outcome=%s messages=%s",
                    record.model_turn_request_id, record.event_data.get("turn_id"),
                    record.event_data.get("type"), record.event_data.get("stage_id"),
                    record.event_data.get("stage_sequence"),
                    record.event_data.get("candidate_revision"), outcome_name,
                    len(outcome.get("messages", []))
                        if isinstance(outcome.get("messages"), list) else None,
                )
                payload = self._reply_payload(record, outcome)
                self._submit_reply(record, payload)
            except BaseException as exc:
                if getattr(exc, "code", None) == "cancelled":
                    logger.debug(
                        "Context event for cancelled model-turn request %s ended without a reply.",
                        record.model_turn_request_id,
                    )
                    self._finish_record(record)
                    continue
                logger.exception("Context event processing failed.")
                self._submit_failure(
                    record,
                    "context_internal_error",
                    str(exc) or "Context event processing failed.",
                )

    @staticmethod
    def _reply_payload(
        record: _ContextEventRecord,
        outcome: Mapping[str, Any],
    ) -> dict[str, Any]:
        payload = dict(outcome)
        for field in _CONTEXT_CORRELATION_FIELDS:
            expected = (
                record.model_turn_request_id
                if field == "model_turn_request_id"
                else record.event_data.get(field)
            )
            if field in payload and payload[field] != expected:
                raise ValueError(f"Context handler attempted to change {field}.")
            payload[field] = expected
        return payload

    def _submit_reply(
        self,
        record: _ContextEventRecord,
        payload: Mapping[str, Any],
    ) -> None:
        if not self._claim_reply(record):
            return
        try:
            outcome = payload.get("decision", payload.get("outcome"))
            logger.debug(
                "[CONTEXT_TRACE] phase=reply_send request=%s turn=%s event=%s stage=%s sequence=%s revision=%s outcome=%s messages=%s",
                record.model_turn_request_id, record.event_data.get("turn_id"),
                record.event_data.get("type"), record.event_data.get("stage_id"),
                record.event_data.get("stage_sequence"),
                record.event_data.get("candidate_revision"), outcome,
                len(payload.get("messages", []))
                    if isinstance(payload.get("messages"), list) else None,
            )
            if record.event_data["type"] == "context_prepare":
                self._submit_prepared(payload)
            else:
                self._submit_decision(payload)
            logger.debug(
                "[CONTEXT_TRACE] phase=reply_ack request=%s turn=%s event=%s stage=%s sequence=%s revision=%s outcome=%s",
                record.model_turn_request_id, record.event_data.get("turn_id"),
                record.event_data.get("type"), record.event_data.get("stage_id"),
                record.event_data.get("stage_sequence"),
                record.event_data.get("candidate_revision"), outcome,
            )
        except BaseException as exc:
            logger.exception("Could not submit correlated Context reply.")
            self._notify_transport_failure(exc)
        finally:
            self._finish_record(record)

    def _submit_failure(
        self,
        record: _ContextEventRecord,
        code: str,
        message: str,
    ) -> None:
        if not self._claim_reply(record):
            return
        self._submit_claimed_failure(record, code, message)

    def _submit_claimed_failure(
        self,
        record: _ContextEventRecord,
        code: str,
        message: str,
    ) -> None:
        try:
            logger.warning(
                "[CONTEXT_TRACE] phase=reply_failure request=%s turn=%s event=%s stage=%s sequence=%s revision=%s code=%s message=%s",
                record.model_turn_request_id, record.event_data.get("turn_id"),
                record.event_data.get("type"), record.event_data.get("stage_id"),
                record.event_data.get("stage_sequence"),
                record.event_data.get("candidate_revision"), code, message,
            )
            payload = self._reply_payload(
                record,
                {
                    "outcome": "fail",
                    "error": {"code": code, "message": message},
                }
                if record.event_data["type"] == "context_prepare"
                else {
                    "decision": "fail",
                    "error": {"code": code, "message": message},
                },
            )
            if record.event_data["type"] == "context_prepare":
                self._submit_prepared(payload)
            else:
                self._submit_decision(payload)
        except BaseException as exc:
            logger.exception("Could not submit terminal Context failure reply.")
            self._notify_transport_failure(exc)
        finally:
            self._finish_record(record)

    def _claim_reply(self, record: _ContextEventRecord) -> bool:
        with self._condition:
            if record.reply_claimed:
                return False
            record.reply_claimed = True
            return True

    def _finish_record(self, record: _ContextEventRecord) -> None:
        with self._condition:
            self._pending.pop(record.key, None)
            self._condition.notify_all()

    def _notify_transport_failure(self, error: BaseException) -> None:
        # These native rejections mean the originating wait has already been
        # cancelled or torn down; they do not indicate a broken IPC channel.
        if getattr(error, "code", None) in {
            "cancelled",
            "unknown_model_turn",
            "context_operation_not_pending",
            "context_stage_not_pending",
            "worker_stopping",
        }:
            logger.debug("Native Context operation ended before its reply: %s", error)
            return
        if self._on_transport_failure is not None:
            try:
                self._on_transport_failure(error)
            except BaseException:
                logger.exception("Context transport failure supervisor failed.")


def pass_through_context_event_handler(
    _model_turn_request_id: int,
    event_data: dict[str, Any],
) -> dict[str, Any]:
    """Return the native candidate unchanged and accept its validation.

    This explicit compatibility handler performs no Context policy, storage,
    tokenization, compaction, or inference. Correlation is added by the
    ContextEventExecutor after the handler returns.
    """
    event_type = event_data.get("type")
    if event_type == "context_prepare":
        messages = event_data.get("messages")
        provenance = event_data.get("provenance")
        if not isinstance(messages, list) or not isinstance(provenance, list):
            raise ValueError("Context preparation candidate is missing messages or provenance.")
        return {
            "outcome": "ready",
            "messages": copy.deepcopy(messages),
            "provenance": copy.deepcopy(provenance),
        }
    if event_type == "context_validate":
        return {"decision": "accept"}
    raise ValueError(f"Unsupported Context event type: {event_type!r}.")
