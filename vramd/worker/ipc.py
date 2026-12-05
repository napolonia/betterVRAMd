"""Private framed IPC protocol for the owned llama.cpp worker.

The transport is a connected local stream socket (planned to be an inherited
AF_UNIX socketpair). It is deliberately independent of subprocess creation so
protocol behaviour can be tested without starting llama.cpp or touching CUDA.
"""
from __future__ import annotations

import json
import logging
import math
import socket
import struct
import threading
import time
from collections.abc import Callable, Mapping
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

    def __init__(self, message: str, *, code: str | None = None):
        super().__init__(message)
        self.code = code


class WorkerIPCClient:
    """Synchronous, single-flight client for a connected worker socket."""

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
        self._state_lock = threading.Lock()
        self._active_request_id: int | None = None
        self._active_command: str | None = None
        self._max_frame_bytes = max_frame_bytes
        self._lock = threading.Lock()
        self._next_id = 1
        self._ready = False
        self._ready_message: dict[str, Any] | None = None
        self._closed = False

    @property
    def is_ready(self) -> bool:
        return self._ready and not self._closed

    @property
    def is_closed(self) -> bool:
        return self._closed

    @property
    def is_busy(self) -> bool:
        """Return whether another thread currently owns the single-flight channel."""
        return self._lock.locked()

    def wait_ready(self, timeout: float) -> dict[str, Any]:
        """Read and validate the worker's one-time startup-ready event."""
        deadline = self._make_deadline(timeout)
        remaining = deadline - time.monotonic()
        if remaining <= 0 or not self._lock.acquire(timeout=remaining):
            raise WorkerIPCTimeout("Timed out waiting for the worker IPC channel.")
        try:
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
                self._ready = True
                self._ready_message = message
                return dict(message)
            except WorkerIPCTimeout:
                self._abort()
                raise
            except WorkerIPCProtocolError:
                self._abort()
                raise
            except WorkerIPCUnavailable:
                self._abort()
                raise
        finally:
            self._lock.release()

    def request(
        self,
        command: str,
        payload: Mapping[str, Any] | None = None,
        *,
        timeout: float,
        wait_for_channel: bool = True,
        on_event: Callable[[str], None] | None = None,
    ) -> dict[str, Any]:
        """Send one request, optionally consuming correlated streaming events."""
        if (
            not isinstance(command, str)
            or not command.strip()
            or command != command.strip()
        ):
            raise ValueError("command must be a trimmed, non-empty string")
        if payload is not None and not isinstance(payload, Mapping):
            raise TypeError("payload must be a mapping")
        deadline = self._make_deadline(timeout)

        if wait_for_channel:
            remaining = deadline - time.monotonic()
            acquired = remaining > 0 and self._lock.acquire(timeout=max(remaining, 0))
            if not acquired:
                raise WorkerIPCTimeout(
                    "Timed out waiting for the worker IPC channel."
                )
        else:
            acquired = self._lock.acquire(blocking=False)
            if not acquired:
                raise WorkerIPCUnavailable(
                    "Worker IPC channel is busy with another operation."
                )

        request_id: int | None = None
        try:
            if self._closed:
                raise WorkerIPCUnavailable("Worker IPC channel is closed.")
            if not self._ready:
                raise WorkerIPCUnavailable(
                    "Worker IPC readiness handshake has not completed."
                )

            request_id = self._next_id
            self._next_id += 1
            with self._state_lock:
                self._active_request_id = request_id
                self._active_command = command
            request = {
                "version": PROTOCOL_VERSION,
                "id": request_id,
                "command": command,
                "payload": dict(payload or {}),
            }
            try:
                self._write_frame(request, deadline)
                callback_error: BaseException | None = None
                while True:
                    response = self._read_frame(deadline)
                    self._validate_version(response)
                    response_id = response.get("id")
                    if (
                        isinstance(response_id, bool)
                        or not isinstance(response_id, int)
                        or response_id != request_id
                    ):
                        raise WorkerIPCProtocolError(
                            "Worker response ID does not match the outstanding request."
                        )
                    if "event" in response:
                        if response.get("event") != "chunk" or not isinstance(response.get("data"), str):
                            raise WorkerIPCProtocolError(
                                "Worker IPC stream event has an invalid type or data field."
                            )
                        if on_event is None:
                            raise WorkerIPCProtocolError(
                                "Worker sent a streaming event for a non-streaming request."
                            )
                        if callback_error is None:
                            try:
                                on_event(response["data"])
                            except BaseException as exc:
                                # Keep draining the correlated stream so the
                                # single-flight channel remains synchronized.
                                callback_error = exc
                        continue
                    break
                if not isinstance(response.get("ok"), bool):
                    raise WorkerIPCProtocolError(
                        "Worker response is missing its boolean 'ok' field."
                    )
                if not response["ok"]:
                    error = response.get("error")
                    if not isinstance(error, dict):
                        raise WorkerIPCProtocolError(
                            "Worker error response has an invalid error object."
                        )
                    message = error.get("message")
                    code = error.get("code")
                    if not isinstance(message, str) or not message:
                        message = "Worker operation failed."
                    raise WorkerIPCRemoteError(
                        message,
                        code=code if isinstance(code, str) else None,
                    )
                result = response.get("result", {})
                if not isinstance(result, dict):
                    raise WorkerIPCProtocolError(
                        "Worker response result must be an object."
                    )
                if callback_error is not None:
                    raise callback_error
                return result
            except WorkerIPCTimeout:
                # A timed-out operation may still be executing in the worker;
                # the stream can no longer be safely reused for another command.
                self._abort()
                raise
            except WorkerIPCProtocolError:
                self._abort()
                raise
            except WorkerIPCUnavailable:
                self._abort()
                raise
        finally:
            with self._state_lock:
                if self._active_request_id == request_id:
                    self._active_request_id = None
                    self._active_command = None
            self._lock.release()

    def request_stream(
        self,
        command: str,
        payload: Mapping[str, Any] | None = None,
        *,
        timeout: float,
        on_chunk: Callable[[str], None],
        wait_for_channel: bool = True,
    ) -> dict[str, Any]:
        """Consume a streamed command while retaining single-flight ownership."""
        if not callable(on_chunk):
            raise TypeError("on_chunk must be callable")
        return self.request(
            command,
            payload,
            timeout=timeout,
            wait_for_channel=wait_for_channel,
            on_event=on_chunk,
        )

    def cancel_active(self) -> bool:
        """Signal cooperative cancellation over the independent control socket."""
        if self._control_channel is None:
            return False
        with self._state_lock:
            request_id = self._active_request_id
            if self._active_command != "completion" or request_id is None:
                return False
        with self._control_lock:
            if self._closed:
                raise WorkerIPCUnavailable("Worker IPC client is closed.")
            try:
                self._control_channel.sendall(struct.pack("!Q", request_id))
            except OSError as exc:
                raise WorkerIPCUnavailable(
                    f"Could not send worker cancellation control: {exc}"
                ) from exc
        return True

    def close(self) -> None:
        """Close immediately, even if another thread is blocked in a request."""
        self._abort()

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

    def _set_remaining_timeout(self, deadline: float) -> None:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise WorkerIPCTimeout("Worker IPC operation timed out.")
        setter = getattr(self._channel, "settimeout", None)
        if setter is not None:
            setter(remaining)

    def _write_frame(self, message: dict[str, Any], deadline: float) -> None:
        try:
            encoded = json.dumps(
                message,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise WorkerIPCProtocolError(
                "Worker IPC request is not valid JSON."
            ) from exc
        if not encoded or len(encoded) > self._max_frame_bytes:
            raise WorkerIPCProtocolError(
                "Worker IPC request exceeds the maximum frame size."
            )
        try:
            self._set_remaining_timeout(deadline)
            self._channel.sendall(_HEADER.pack(len(encoded)) + encoded)
        except (socket.timeout, TimeoutError) as exc:
            raise WorkerIPCTimeout("Worker IPC send timed out.") from exc
        except OSError as exc:
            raise WorkerIPCUnavailable(
                f"Could not send a worker IPC request: {exc}"
            ) from exc

    def _read_frame(self, deadline: float) -> dict[str, Any]:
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
            raise WorkerIPCProtocolError(
                "Worker IPC message must be a JSON object."
            )
        return message

    def _read_exact(self, size: int, deadline: float) -> bytes:
        chunks = bytearray()
        while len(chunks) < size:
            try:
                self._set_remaining_timeout(deadline)
                chunk = self._channel.recv(size - len(chunks))
            except (socket.timeout, TimeoutError) as exc:
                raise WorkerIPCTimeout("Worker IPC receive timed out.") from exc
            except OSError as exc:
                raise WorkerIPCUnavailable(
                    f"Could not receive a worker IPC response: {exc}"
                ) from exc
            if not chunk:
                raise WorkerIPCUnavailable(
                    "Worker closed the IPC channel unexpectedly."
                )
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

    def _abort(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._ready = False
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
