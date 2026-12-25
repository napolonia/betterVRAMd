"""Multiplexed private framed IPC for the owned llama.cpp worker.

Requests are correlated by monotonic IDs. A dedicated reader dispatches response
frames to independent waiters while a write lock preserves frame boundaries.
"""
from __future__ import annotations

import copy
import json
import logging
import math
import re
import socket
import struct
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any

logger = logging.getLogger(__name__)

PROTOCOL_VERSION = 1
_HEADER = struct.Struct("!I")
DEFAULT_MAX_FRAME_BYTES = 32 * 1024 * 1024


class WorkerIPCError(RuntimeError):
    """Base class for worker IPC failures."""


class WorkerIPCUnavailable(WorkerIPCError):
    """Raised when the worker channel closes or becomes unusable."""


class WorkerIPCTimeout(WorkerIPCError):
    """Raised when a worker IPC operation exceeds its deadline."""


class WorkerIPCProtocolError(WorkerIPCError):
    """Raised when a peer sends an invalid or incompatible frame."""


class WorkerIPCRemoteError(WorkerIPCError):
    """A valid worker response reports that the requested operation failed."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        details: Mapping[str, Any] | None = None,
    ):
        super().__init__(message)
        self.code = code
        self.details = copy.deepcopy(dict(details)) if isinstance(details, Mapping) else None


@dataclass
class _PendingRequest:
    """One outstanding request and its response consumer."""

    command: str
    on_event: Callable[[str], None] | None
    on_diagnostic: Callable[[dict[str, Any]], None] | None = None
    on_turn_event: Callable[[dict[str, Any]], None] | None = None
    on_context_event: Callable[[int, dict[str, Any]], None] | None = None
    request_tag: int | None = None
    completed: threading.Event = field(default_factory=threading.Event)
    result: dict[str, Any] | None = None
    error: BaseException | None = None
    callback_error: BaseException | None = None


class WorkerIPCClient:
    """Thread-safe multiplexed client for a connected worker socket."""

    def __init__(
        self,
        channel: socket.socket,
        *,
        max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
        control_channel: socket.socket | None = None,
    ):
        required_methods = ("sendall", "recv", "settimeout", "shutdown", "close")
        if any(not callable(getattr(channel, method, None)) for method in required_methods):
            raise TypeError("channel must be a connected socket-like object")
        if (
            not isinstance(max_frame_bytes, int)
            or isinstance(max_frame_bytes, bool)
            or max_frame_bytes < 1
            or max_frame_bytes > 0xFFFFFFFF
        ):
            raise ValueError("max_frame_bytes must be between 1 and 2^32-1")
        if control_channel is not None and not callable(getattr(control_channel, "sendall", None)):
            raise TypeError("control_channel must be a connected socket-like object")

        self._channel = channel
        self._control_channel = control_channel
        self._control_lock = threading.Lock()
        self._write_lock = threading.Lock()
        self._state_lock = threading.RLock()
        self._pending_condition = threading.Condition(self._state_lock)
        self._ready_lock = threading.Lock()
        self._pending: dict[int, _PendingRequest] = {}
        self._cancelled_tags: set[int] = set()
        self._next_id = 1
        self._max_frame_bytes = max_frame_bytes
        self._ready = False
        self._ready_message: dict[str, Any] | None = None
        self._closed = False
        self._reader_thread: threading.Thread | None = None

    @property
    def is_ready(self) -> bool:
        with self._state_lock:
            return self._ready and not self._closed

    @property
    def is_closed(self) -> bool:
        with self._state_lock:
            return self._closed

    @property
    def is_busy(self) -> bool:
        """Return whether at least one request is awaiting a response."""
        with self._state_lock:
            return bool(self._pending)

    @property
    def active_request_ids(self) -> tuple[int, ...]:
        """Return a stable snapshot of outstanding request IDs."""
        with self._state_lock:
            return tuple(self._pending)

    def wait_ready(self, timeout: float) -> dict[str, Any]:
        """Read and validate the worker's one-time startup-ready event."""
        deadline = self._make_deadline(timeout)
        with self._ready_lock:
            with self._state_lock:
                if self._closed:
                    raise WorkerIPCUnavailable("Worker IPC channel is closed.")
                if self._ready_message is not None:
                    return dict(self._ready_message)
            try:
                message = self._read_frame(deadline)
                self._validate_version(message)
                if message.get("type") != "ready":
                    raise WorkerIPCProtocolError(
                        "Worker did not send the expected ready event."
                    )
                if message.get("status") != "awake":
                    raise WorkerIPCProtocolError(
                        "Worker ready event did not report an awake model."
                    )
                self._channel.settimeout(None)
                with self._state_lock:
                    if self._closed:
                        raise WorkerIPCUnavailable("Worker IPC channel closed during readiness.")
                    self._ready = True
                    self._ready_message = message
                    self._reader_thread = threading.Thread(
                        target=self._reader_loop,
                        name="bettervramd-worker-ipc-reader",
                        daemon=True,
                    )
                    self._reader_thread.start()
                return dict(message)
            except (WorkerIPCTimeout, WorkerIPCProtocolError, WorkerIPCUnavailable):
                self._abort()
                raise

    def request(
        self,
        command: str,
        payload: Mapping[str, Any] | None = None,
        *,
        timeout: float | None = None,
        wait_for_channel: bool = True,
        on_event: Callable[[str], None] | None = None,
        on_diagnostic: Callable[[dict[str, Any]], None] | None = None,
        on_turn_event: Callable[[dict[str, Any]], None] | None = None,
        on_context_event: Callable[[int, dict[str, Any]], None] | None = None,
        request_tag: int | None = None,
    ) -> dict[str, Any]:
        """Send a request and wait for its correlated response.

        The legacy wait_for_channel argument remains accepted. Multiplexed
        requests no longer require exclusive ownership of the socket.
        """
        if not isinstance(command, str) or not command.strip() or command != command.strip():
            raise ValueError("command must be a trimmed, non-empty string")
        if payload is not None and not isinstance(payload, Mapping):
            raise TypeError("payload must be a mapping")
        if on_event is not None and not callable(on_event):
            raise TypeError("on_event must be callable")
        if on_diagnostic is not None and not callable(on_diagnostic):
            raise TypeError("on_diagnostic must be callable")
        if on_turn_event is not None and not callable(on_turn_event):
            raise TypeError("on_turn_event must be callable")
        if on_context_event is not None and not callable(on_context_event):
            raise TypeError("on_context_event must be callable")
        if request_tag is not None and (
            isinstance(request_tag, bool) or not isinstance(request_tag, int) or request_tag < 0
        ):
            raise ValueError("request_tag must be a non-negative integer or None")
        if type(wait_for_channel) is not bool:
            raise TypeError("wait_for_channel must be a boolean")
        deadline = None if timeout is None else self._make_deadline(timeout)

        with self._state_lock:
            if self._closed:
                raise WorkerIPCUnavailable("Worker IPC channel is closed.")
            if not self._ready:
                raise WorkerIPCUnavailable(
                    "Worker IPC readiness handshake has not completed."
                )
            request_id = self._next_id
            self._next_id += 1
            pending = _PendingRequest(
                command=command,
                on_event=on_event,
                on_diagnostic=on_diagnostic,
                on_turn_event=on_turn_event,
                on_context_event=on_context_event,
                request_tag=request_tag,
            )
            self._pending[request_id] = pending
            cancel_on_send = (
                request_tag is not None and request_tag in self._cancelled_tags
            )
            self._pending_condition.notify_all()

        request = {
            "version": PROTOCOL_VERSION,
            "id": request_id,
            "command": command,
            "payload": dict(payload or {}),
        }
        try:
            self._write_frame(request, deadline)
            if cancel_on_send:
                self.cancel_request(request_id)
        except (WorkerIPCTimeout, WorkerIPCProtocolError, WorkerIPCUnavailable):
            self._abort()
            raise

        if deadline is None:
            pending.completed.wait()
        else:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not pending.completed.wait(remaining):
                error = WorkerIPCTimeout(
                    f"Worker IPC request {request_id} ({command}) timed out."
                )
                cancellation_sent = False
                if command in {"completion", "chat_completion", "summary", "model_turn"}:
                    try:
                        cancellation_sent = self.cancel_request(request_id)
                    except WorkerIPCError:
                        cancellation_sent = False
                if cancellation_sent and pending.completed.wait(1.0):
                    # The timed-out stream has been drained and its final frame
                    # consumed, so other concurrent requests can keep using IPC.
                    with self._pending_condition:
                        self._pending.pop(request_id, None)
                        self._pending_condition.notify_all()
                    raise error
                self._abort(error)
                raise error

        with self._pending_condition:
            self._pending.pop(request_id, None)
            self._pending_condition.notify_all()
        if pending.error is not None:
            raise pending.error
        if pending.callback_error is not None:
            raise pending.callback_error
        if pending.result is None:
            raise WorkerIPCProtocolError("Worker completed a request without a result.")
        return pending.result

    def request_stream(
        self,
        command: str,
        payload: Mapping[str, Any] | None = None,
        *,
        timeout: float,
        on_chunk: Callable[[str], None],
        wait_for_channel: bool = True,
        request_tag: int | None = None,
        on_diagnostic: Callable[[dict[str, Any]], None] | None = None,
        on_turn_event: Callable[[dict[str, Any]], None] | None = None,
        on_context_event: Callable[[int, dict[str, Any]], None] | None = None,
    ) -> dict[str, Any]:
        """Consume a stream and optional typed diagnostics for one request."""
        if not callable(on_chunk):
            raise TypeError("on_chunk must be callable")
        return self.request(
            command,
            payload,
            timeout=timeout,
            wait_for_channel=wait_for_channel,
            on_event=on_chunk,
            on_diagnostic=on_diagnostic,
            on_turn_event=on_turn_event,
            on_context_event=on_context_event,
            request_tag=request_tag,
        )

    def request_model_turn(
        self,
        payload: Mapping[str, Any],
        *,
        on_event: Callable[[dict[str, Any]], None],
        on_context_event: Callable[[int, dict[str, Any]], None] | None = None,
        request_tag: int | None = None,
    ) -> dict[str, Any]:
        """Run one complete Worker-owned model turn without a client deadline."""
        if not callable(on_event):
            raise TypeError("on_event must be callable")
        return self.request(
            "model_turn",
            payload,
            timeout=None,
            on_turn_event=on_event,
            on_context_event=on_context_event,
            request_tag=request_tag,
        )

    def send_tool_result(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Deliver one Toolbox outcome to a still-running model turn."""
        return self.request("tool_result", payload, timeout=None)

    def send_context_prepared(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Submit the prepared candidate for one pending native Context gate."""
        return self._send_context_reply("context_prepared", payload)

    def send_context_decision(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Submit the decision for one pending native Context validation gate."""
        return self._send_context_reply("context_decision", payload)

    def _send_context_reply(
        self, command: str, payload: Mapping[str, Any]
    ) -> dict[str, Any]:
        if not isinstance(payload, Mapping):
            raise TypeError("Context reply payload must be a mapping.")
        correlation = (
            "model_turn_request_id", "turn_id", "stage_id",
            "stage_sequence", "candidate_revision",
        )
        expected = {key: payload.get(key) for key in correlation}
        request_id = expected["model_turn_request_id"]
        stage_sequence = expected["stage_sequence"]
        candidate_revision = expected["candidate_revision"]
        if (
            isinstance(request_id, bool) or not isinstance(request_id, int) or request_id <= 0
            or not isinstance(expected["turn_id"], str) or not expected["turn_id"]
            or not isinstance(expected["stage_id"], str) or not expected["stage_id"]
            or isinstance(stage_sequence, bool) or not isinstance(stage_sequence, int) or stage_sequence < 1
            or isinstance(candidate_revision, bool) or not isinstance(candidate_revision, int) or candidate_revision < 0
        ):
            raise ValueError("Context reply payload has invalid correlation fields.")
        result = self.request(command, payload, timeout=None)
        if result.get("accepted") is not True or any(
            result.get(key) != value for key, value in expected.items()
        ):
            raise WorkerIPCProtocolError(
                "Worker acknowledged a Context reply with mismatched correlation."
            )
        return result

    def cancel_request(self, request_id: int) -> bool:
        """Signal cancellation for one request over the independent control socket."""
        if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id <= 0:
            raise ValueError("request_id must be a positive integer")
        if self._control_channel is None:
            return False
        with self._state_lock:
            if self._closed or request_id not in self._pending:
                return False
        with self._control_lock:
            if self.is_closed:
                raise WorkerIPCUnavailable("Worker IPC client is closed.")
            try:
                self._control_channel.sendall(struct.pack("!Q", request_id))
            except OSError as exc:
                raise WorkerIPCUnavailable(
                    f"Could not send worker cancellation control: {exc}"
                ) from exc
        return True

    def cancel_request_tag(self, request_tag: int) -> bool:
        """Latch cancellation for a generation across its sequential IPC calls."""
        if isinstance(request_tag, bool) or not isinstance(request_tag, int) or request_tag < 0:
            raise ValueError("request_tag must be a non-negative integer")
        with self._pending_condition:
            if self._closed or self._control_channel is None:
                return False
            self._cancelled_tags.add(request_tag)
            matches = [
                request_id for request_id, pending in self._pending.items()
                if pending.request_tag == request_tag
            ]
        if not matches:
            # The next command for this generation will be cancelled as soon
            # as its framed request has been sent.
            return True
        return all(self.cancel_request(request_id) for request_id in matches)

    def release_request_tag(self, request_tag: int) -> None:
        """Release a generation tag after its backend operation has ended."""
        with self._pending_condition:
            self._cancelled_tags.discard(request_tag)

    def cancel_active(self, request_id: int | None = None) -> bool:
        """Cancel an identified request, or the sole active request for legacy callers."""
        if request_id is not None:
            return self.cancel_request(request_id)
        with self._state_lock:
            active_ids = tuple(self._pending)
        if len(active_ids) != 1:
            return False
        return self.cancel_request(active_ids[0])

    def close(self) -> None:
        """Close immediately and wake every outstanding request waiter."""
        self._abort()

    def _reader_loop(self) -> None:
        while not self.is_closed:
            try:
                message = self._read_frame(None)
                self._dispatch_response(message)
            except (WorkerIPCProtocolError, WorkerIPCUnavailable) as exc:
                self._abort(exc)
                return
            except Exception as exc:
                self._abort(WorkerIPCUnavailable(f"Worker IPC reader failed: {exc}"))
                return

    def _dispatch_response(self, message: dict[str, Any]) -> None:
        self._validate_version(message)
        request_id = message.get("id")
        if isinstance(request_id, bool) or not isinstance(request_id, int) or request_id <= 0:
            raise WorkerIPCProtocolError("Worker response is missing a valid request ID.")
        with self._state_lock:
            pending = self._pending.get(request_id)
        if pending is None:
            raise WorkerIPCProtocolError(
                f"Worker response ID {request_id} references an unknown request."
            )

        if "event" in message:
            event = message.get("event")
            if event == "chunk":
                if not isinstance(message.get("data"), str):
                    raise WorkerIPCProtocolError(
                        "Worker IPC chunk event has an invalid data field."
                    )
                if pending.on_event is None:
                    raise WorkerIPCProtocolError(
                        "Worker sent a streaming event for a non-streaming request."
                    )
                if pending.callback_error is None:
                    try:
                        pending.on_event(message["data"])
                    except BaseException as exc:
                        pending.callback_error = exc
                return
            if event == "turn_event":
                data = message.get("data")
                if pending.command != "model_turn" or not isinstance(data, dict):
                    raise WorkerIPCProtocolError(
                        "Worker turn event is not attached to a model_turn request."
                    )
                event_type = data.get("type")
                turn_id = data.get("turn_id")
                sequence = data.get("sequence")
                if (
                    not isinstance(turn_id, str) or not turn_id
                    or isinstance(sequence, bool) or not isinstance(sequence, int)
                    or sequence < 1
                ):
                    raise WorkerIPCProtocolError("Worker turn event has an invalid envelope.")

                if event_type in {"context_prepare", "context_validate"}:
                    stage_id = data.get("stage_id")
                    stage_sequence = data.get("stage_sequence")
                    candidate_revision = data.get("candidate_revision")
                    if (
                        not isinstance(stage_id, str) or not stage_id
                        or isinstance(stage_sequence, bool) or not isinstance(stage_sequence, int)
                        or stage_sequence < 1
                        or isinstance(candidate_revision, bool) or not isinstance(candidate_revision, int)
                        or candidate_revision < 0
                    ):
                        raise WorkerIPCProtocolError("Worker Context event has invalid stage correlation.")
                    if event_type == "context_prepare":
                        if (
                            candidate_revision != 0
                            or not isinstance(data.get("conversation_id"), str)
                            or not data["conversation_id"]
                            or not isinstance(data.get("source_manifest"), dict)
                            or not isinstance(data.get("messages"), list)
                            or not isinstance(data.get("provenance"), list)
                            or not isinstance(data.get("active_tool_results", []), list)
                            or not isinstance(data.get("request_config"), dict)
                        ):
                            raise WorkerIPCProtocolError("Worker context_prepare event has invalid preparation data.")
                    else:
                        for field_name in (
                            "server_token_count",
                            "model_position_count",
                            "slot_context_capacity",
                        ):
                            value = data.get(field_name)
                            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                                raise WorkerIPCProtocolError(
                                    f"Worker context_validate event has invalid {field_name}."
                                )
                        output_token_limit = data.get("output_token_limit")
                        if (
                            isinstance(output_token_limit, bool)
                            or not isinstance(output_token_limit, int)
                            or output_token_limit < -1
                        ):
                            raise WorkerIPCProtocolError(
                                "Worker context_validate event has invalid output_token_limit."
                            )
                        media_position_count = data.get("media_position_count")
                        if (
                            not isinstance(data.get("modality"), str) or not data["modality"]
                            or not isinstance(data.get("mtmd_used"), bool)
                            or (
                                media_position_count is not None
                                and (
                                    isinstance(media_position_count, bool)
                                    or not isinstance(media_position_count, int)
                                    or media_position_count < 0
                                )
                            )
                        ):
                            raise WorkerIPCProtocolError("Worker context_validate event has invalid modality/media accounting.")
                    if pending.on_context_event is None:
                        raise WorkerIPCProtocolError(
                            "Worker sent a Context event without an internal Context consumer."
                        )
                    if pending.callback_error is None:
                        try:
                            pending.on_context_event(request_id, dict(data))
                        except BaseException as exc:
                            pending.callback_error = exc
                    return

                if event_type not in {"status", "text_delta", "reasoning_delta", "tool_call"}:
                    raise WorkerIPCProtocolError("Worker turn event has an unsupported type.")
                if event_type in {"text_delta", "reasoning_delta"} and not isinstance(data.get("text"), str):
                    raise WorkerIPCProtocolError("Worker text event has invalid text.")
                if event_type == "status" and not isinstance(data.get("status"), str):
                    raise WorkerIPCProtocolError("Worker status event has invalid status.")
                if event_type == "tool_call" and (
                    not isinstance(data.get("tool_call_id"), str)
                    or not data["tool_call_id"]
                    or not isinstance(data.get("name"), str)
                    or not isinstance(data.get("arguments"), dict)
                ):
                    raise WorkerIPCProtocolError("Worker Tool-call event is invalid.")
                if pending.on_turn_event is None:
                    raise WorkerIPCProtocolError(
                        "Worker sent a turn event without a turn-event consumer."
                    )
                if pending.callback_error is None:
                    try:
                        pending.on_turn_event(dict(data))
                    except BaseException as exc:
                        pending.callback_error = exc
                return
            if event == "diagnostic":
                data = message.get("data")
                if not isinstance(data, dict):
                    raise WorkerIPCProtocolError(
                        "Worker IPC diagnostic event data must be an object."
                    )
                self._validate_diagnostic_event(data)
                if pending.on_diagnostic is None:
                    raise WorkerIPCProtocolError(
                        "Worker sent diagnostics for a request without a diagnostic consumer."
                    )
                if pending.callback_error is None:
                    try:
                        pending.on_diagnostic(dict(data))
                    except BaseException as exc:
                        pending.callback_error = exc
                return
            raise WorkerIPCProtocolError(
                "Worker IPC event has an unsupported type."
            )

        if not isinstance(message.get("ok"), bool):
            raise WorkerIPCProtocolError(
                "Worker response is missing its boolean 'ok' field."
            )
        if not message["ok"]:
            error = message.get("error")
            if not isinstance(error, dict):
                raise WorkerIPCProtocolError(
                    "Worker error response has an invalid error object."
                )
            text = error.get("message")
            code = error.get("code")
            details = error.get("details")
            if not isinstance(details, Mapping) and isinstance(error.get("metrics"), Mapping):
                details = {"metrics": error["metrics"]}
            pending.error = WorkerIPCRemoteError(
                text if isinstance(text, str) and text else "Worker operation failed.",
                code=code if isinstance(code, str) else None,
                details=details if isinstance(details, Mapping) else None,
            )
        else:
            result = message.get("result", {})
            if not isinstance(result, dict):
                raise WorkerIPCProtocolError(
                    "Worker response result must be an object."
                )
            pending.result = result
        pending.completed.set()

    @staticmethod
    def _validate_diagnostic_event(data: dict[str, Any]) -> None:
        """Validate the versioned CUDA phase sample before exposing it."""
        required = {
            "schema_version", "phase", "monotonic_ns", "timestamp_unix_ns",
            "cuda_free_bytes", "cuda_total_bytes", "device_pci_bus_id", "pid",
        }
        if set(data) != required:
            raise WorkerIPCProtocolError(
                "Worker IPC diagnostic event has missing or unknown fields."
            )
        if (
            isinstance(data["schema_version"], bool)
            or not isinstance(data["schema_version"], int)
            or data["schema_version"] != 1
        ):
            raise WorkerIPCProtocolError(
                "Worker IPC diagnostic schema version is unsupported."
            )
        if not isinstance(data["phase"], str) or data["phase"] not in {
            "request_start", "mtmd_encode", "output_decode_batch", "request_end",
        }:
            raise WorkerIPCProtocolError(
                "Worker IPC diagnostic event has an unsupported phase."
            )
        for field_name in (
            "monotonic_ns", "timestamp_unix_ns", "cuda_free_bytes",
            "cuda_total_bytes", "pid",
        ):
            value = data[field_name]
            if isinstance(value, bool) or not isinstance(value, int) or value < 0:
                raise WorkerIPCProtocolError(
                    f"Worker IPC diagnostic field {field_name!r} is invalid."
                )
        if (
            data["cuda_total_bytes"] <= 0
            or data["cuda_free_bytes"] > data["cuda_total_bytes"]
            or data["pid"] <= 0
        ):
            raise WorkerIPCProtocolError(
                "Worker IPC diagnostic memory or PID values are out of range."
            )
        pci_bus_id = data["device_pci_bus_id"]
        if (
            not isinstance(pci_bus_id, str)
            or re.fullmatch(r"[0-9a-fA-F]{4}:[0-9a-fA-F]{2}:[0-9a-fA-F]{2}\.[0-7]", pci_bus_id) is None
        ):
            raise WorkerIPCProtocolError(
                "Worker IPC diagnostic PCI bus ID is invalid."
            )

    def _make_deadline(self, timeout: float) -> float:
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)):
            raise ValueError("timeout must be a positive finite number")
        try:
            timeout_value = float(timeout)
        except (OverflowError, ValueError) as exc:
            raise ValueError("timeout must be a positive finite number") from exc
        if not math.isfinite(timeout_value) or timeout_value <= 0:
            raise ValueError("timeout must be a positive finite number")
        return time.monotonic() + timeout_value

    def _write_frame(self, message: dict[str, Any], deadline: float | None) -> None:
        try:
            encoded = json.dumps(
                message,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise WorkerIPCProtocolError("Worker IPC request is not valid JSON.") from exc
        if not encoded or len(encoded) > self._max_frame_bytes:
            raise WorkerIPCProtocolError(
                "Worker IPC request exceeds the maximum frame size."
            )
        try:
            with self._write_lock:
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise WorkerIPCTimeout("Worker IPC send timed out.")
                    self._channel.settimeout(remaining)
                else:
                    self._channel.settimeout(None)
                try:
                    self._channel.sendall(_HEADER.pack(len(encoded)) + encoded)
                finally:
                    try:
                        self._channel.settimeout(None)
                    except OSError:
                        # The reader may consume the final response and close
                        # the channel while this writer is restoring the
                        # socket timeout. A completed send remains successful;
                        # only surface this cleanup error if the channel is
                        # still considered open.
                        with self._state_lock:
                            if not self._closed:
                                raise
        except (socket.timeout, TimeoutError) as exc:
            raise WorkerIPCTimeout("Worker IPC send timed out.") from exc
        except OSError as exc:
            raise WorkerIPCUnavailable(
                f"Could not send a worker IPC request: {exc}"
            ) from exc

    def _read_frame(self, deadline: float | None) -> dict[str, Any]:
        header = self._read_exact(_HEADER.size, deadline)
        (size,) = _HEADER.unpack(header)
        if size < 1 or size > self._max_frame_bytes:
            raise WorkerIPCProtocolError(
                "Worker IPC frame has an invalid or oversized length."
            )
        body = self._read_exact(size, deadline)
        try:
            message = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise WorkerIPCProtocolError(
                "Worker IPC frame does not contain valid UTF-8 JSON."
            ) from exc
        if not isinstance(message, dict):
            raise WorkerIPCProtocolError("Worker IPC message must be a JSON object.")
        return message

    def _read_exact(self, size: int, deadline: float | None) -> bytes:
        chunks = bytearray()
        while len(chunks) < size:
            try:
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise WorkerIPCTimeout("Worker IPC operation timed out.")
                    self._channel.settimeout(remaining)
                chunk = self._channel.recv(size - len(chunks))
            except (socket.timeout, TimeoutError) as exc:
                if deadline is None:
                    continue
                raise WorkerIPCTimeout("Worker IPC receive timed out.") from exc
            except OSError as exc:
                raise WorkerIPCUnavailable(
                    f"Could not receive a worker IPC response: {exc}"
                ) from exc
            if not chunk:
                raise WorkerIPCUnavailable("Worker closed the IPC channel unexpectedly.")
            chunks.extend(chunk)
        return bytes(chunks)

    @staticmethod
    def _validate_version(message: dict[str, Any]) -> None:
        version = message.get("version")
        if (
            isinstance(version, bool)
            or not isinstance(version, int)
            or version != PROTOCOL_VERSION
        ):
            raise WorkerIPCProtocolError(
                f"Unsupported worker IPC protocol version: {version!r}."
            )

    def _abort(self, error: BaseException | None = None) -> None:
        with self._state_lock:
            if self._closed:
                return
            self._closed = True
            self._ready = False
            pending_requests = tuple(self._pending.values())
            self._pending.clear()
            self._cancelled_tags.clear()
            self._pending_condition.notify_all()
        failure = error or WorkerIPCUnavailable("Worker IPC channel was closed.")
        for pending in pending_requests:
            # A peer may close immediately after its final response. Preserve
            # any response already dispatched; EOF only invalidates requests
            # that were still outstanding when the channel failed.
            if not pending.completed.is_set():
                pending.error = failure
                pending.completed.set()
        try:
            self._channel.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            self._channel.close()
        except OSError:
            logger.debug("Error closing worker IPC channel", exc_info=True)
        if self._control_channel is not None:
            try:
                self._control_channel.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._control_channel.close()
            except OSError:
                logger.debug("Error closing worker control channel", exc_info=True)

    def __enter__(self) -> "WorkerIPCClient":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
