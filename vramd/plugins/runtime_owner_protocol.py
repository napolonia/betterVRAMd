"""Bounded, versioned JSON framing for the local runtime-owner IPC."""
from __future__ import annotations

import json
import math
import struct
from typing import Any, BinaryIO

RUNTIME_OWNER_PROTOCOL_VERSION = 1
MAX_RUNTIME_OWNER_MESSAGE_BYTES = 1024 * 1024
MAX_RUNTIME_OWNER_JSON_DEPTH = 32
_FRAME_HEADER = struct.Struct("!I")


class RuntimeOwnerProtocolError(ValueError):
    """A runtime-owner IPC message is malformed or exceeds protocol limits."""


def _validate_json_value(value: Any, *, depth: int = 0) -> None:
    if depth > MAX_RUNTIME_OWNER_JSON_DEPTH:
        raise RuntimeOwnerProtocolError("Runtime-owner message exceeds the maximum JSON nesting depth.")
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise RuntimeOwnerProtocolError("Runtime-owner message contains a non-finite number.")
        return
    if isinstance(value, list):
        for item in value:
            _validate_json_value(item, depth=depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise RuntimeOwnerProtocolError("Runtime-owner message object keys must be strings.")
            _validate_json_value(item, depth=depth + 1)
        return
    raise RuntimeOwnerProtocolError("Runtime-owner message contains a value that is not JSON-compatible.")


def encode_message(message: dict[str, Any]) -> bytes:
    """Encode one JSON object with a four-byte network-order length prefix."""
    if not isinstance(message, dict):
        raise RuntimeOwnerProtocolError("Runtime-owner message must be a JSON object.")
    _validate_json_value(message)
    try:
        payload = json.dumps(
            message, ensure_ascii=False, allow_nan=False, separators=(",", ":")
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise RuntimeOwnerProtocolError("Runtime-owner message could not be encoded.") from exc
    if not payload or len(payload) > MAX_RUNTIME_OWNER_MESSAGE_BYTES:
        raise RuntimeOwnerProtocolError("Runtime-owner message exceeds the protocol size limit.")
    return _FRAME_HEADER.pack(len(payload)) + payload


def decode_message_frame(frame: bytes) -> dict[str, Any]:
    """Decode a complete length-prefixed frame; reject truncation and trailing bytes."""
    if not isinstance(frame, bytes) or len(frame) < _FRAME_HEADER.size:
        raise RuntimeOwnerProtocolError("Runtime-owner message frame is truncated.")
    (size,) = _FRAME_HEADER.unpack(frame[:_FRAME_HEADER.size])
    if size < 1 or size > MAX_RUNTIME_OWNER_MESSAGE_BYTES:
        raise RuntimeOwnerProtocolError("Runtime-owner message frame has an invalid size.")
    if len(frame) != _FRAME_HEADER.size + size:
        raise RuntimeOwnerProtocolError("Runtime-owner message frame length does not match its header.")
    try:
        message = json.loads(frame[_FRAME_HEADER.size:].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeOwnerProtocolError("Runtime-owner message is not valid UTF-8 JSON.") from exc
    if not isinstance(message, dict):
        raise RuntimeOwnerProtocolError("Runtime-owner message must be a JSON object.")
    _validate_json_value(message)
    return message


def read_message(stream: BinaryIO) -> dict[str, Any]:
    """Read exactly one bounded frame from a blocking binary stream."""
    header = _read_exact(stream, _FRAME_HEADER.size)
    (size,) = _FRAME_HEADER.unpack(header)
    if size < 1 or size > MAX_RUNTIME_OWNER_MESSAGE_BYTES:
        raise RuntimeOwnerProtocolError("Runtime-owner message frame has an invalid size.")
    payload = _read_exact(stream, size)
    try:
        message = json.loads(payload.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise RuntimeOwnerProtocolError("Runtime-owner message is not valid UTF-8 JSON.") from exc
    if not isinstance(message, dict):
        raise RuntimeOwnerProtocolError("Runtime-owner message must be a JSON object.")
    _validate_json_value(message)
    return message


def write_message(stream: BinaryIO, message: dict[str, Any]) -> None:
    """Write one complete frame and flush it when the stream supports flushing."""
    stream.write(encode_message(message))
    flush = getattr(stream, "flush", None)
    if callable(flush):
        flush()


def _read_exact(stream: BinaryIO, size: int) -> bytes:
    chunks = bytearray()
    while len(chunks) < size:
        chunk = stream.read(size - len(chunks))
        if not chunk:
            raise RuntimeOwnerProtocolError("Runtime-owner message stream ended before the frame was complete.")
        chunks.extend(chunk)
    return bytes(chunks)


def validate_request(message: dict[str, Any]) -> dict[str, Any]:
    """Validate the stable request envelope before dispatch."""
    if not isinstance(message, dict):
        raise RuntimeOwnerProtocolError("Runtime-owner request must be a JSON object.")
    _validate_json_value(message)
    if set(message) != {"version", "request_id", "operation", "payload"}:
        raise RuntimeOwnerProtocolError("Runtime-owner request envelope has unexpected or missing fields.")
    if type(message.get("version")) is not int or message.get("version") != RUNTIME_OWNER_PROTOCOL_VERSION:
        raise RuntimeOwnerProtocolError("Runtime-owner protocol version is unsupported.")
    request_id = message.get("request_id")
    operation = message.get("operation")
    payload = message.get("payload")
    if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
        raise RuntimeOwnerProtocolError("Runtime-owner request identity is invalid.")
    if not isinstance(operation, str) or not operation or len(operation) > 128:
        raise RuntimeOwnerProtocolError("Runtime-owner operation name is invalid.")
    if not isinstance(payload, dict):
        raise RuntimeOwnerProtocolError("Runtime-owner request payload must be an object.")
    return message


def validate_response(message: dict[str, Any]) -> dict[str, Any]:
    """Validate the stable response envelope returned by the owner."""
    if not isinstance(message, dict):
        raise RuntimeOwnerProtocolError("Runtime-owner response must be a JSON object.")
    _validate_json_value(message)
    if set(message) != {"version", "request_id", "ok", "result", "error"}:
        raise RuntimeOwnerProtocolError("Runtime-owner response envelope has unexpected or missing fields.")
    if message.get("version") != RUNTIME_OWNER_PROTOCOL_VERSION:
        raise RuntimeOwnerProtocolError("Runtime-owner protocol version is unsupported.")
    request_id = message.get("request_id")
    if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
        raise RuntimeOwnerProtocolError("Runtime-owner response identity is invalid.")
    if type(message.get("ok")) is not bool:
        raise RuntimeOwnerProtocolError("Runtime-owner response status is invalid.")
    if message["ok"]:
        if message.get("error") is not None or not isinstance(message.get("result"), dict):
            raise RuntimeOwnerProtocolError("Successful runtime-owner response is malformed.")
    else:
        error = message.get("error")
        if not isinstance(error, dict) or set(error) != {"code", "message"}:
            raise RuntimeOwnerProtocolError("Failed runtime-owner response is malformed.")
        if any(not isinstance(error.get(key), str) or not error[key] for key in ("code", "message")):
            raise RuntimeOwnerProtocolError("Failed runtime-owner response error is invalid.")
        if message.get("result") is not None:
            raise RuntimeOwnerProtocolError("Failed runtime-owner response must not contain a result.")
    return message


__all__ = [
    "RUNTIME_OWNER_PROTOCOL_VERSION",
    "MAX_RUNTIME_OWNER_MESSAGE_BYTES",
    "MAX_RUNTIME_OWNER_JSON_DEPTH",
    "RuntimeOwnerProtocolError",
    "encode_message",
    "decode_message_frame",
    "read_message",
    "write_message",
    "validate_request",
    "validate_response",
]
