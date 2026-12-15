"""Strict JSON-RPC 2.0 message framing for plugin stdio.

The transport is newline-delimited UTF-8 JSON. Plugin stdout is reserved for
protocol messages; human-readable diagnostics belong on stderr. This module
validates and frames messages only. It does not launch or execute plugins.
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from typing import Any, BinaryIO

MAX_MESSAGE_BYTES = 8 * 1024 * 1024


class PluginRPCError(RuntimeError):
    """Base class for plugin RPC framing and validation failures."""


class PluginRPCProtocolError(PluginRPCError):
    """A peer sent a malformed or unsupported JSON-RPC message."""


class PluginRPCRemoteError(PluginRPCError):
    """A valid JSON-RPC error response from a plugin."""

    def __init__(self, code: int, message: str, data: Any = None):
        super().__init__(message)
        self.code = code
        self.data = data


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r} is not allowed")


def _reject_non_finite_numbers(value: Any) -> None:
    """Reject numeric overflow such as the valid JSON token 1e999."""
    if isinstance(value, float):
        import math
        if not math.isfinite(value):
            raise PluginRPCProtocolError("JSON-RPC message contains a non-finite number.")
    elif isinstance(value, dict):
        for nested in value.values():
            _reject_non_finite_numbers(nested)
    elif isinstance(value, list):
        for nested in value:
            _reject_non_finite_numbers(nested)


def _valid_id(value: Any, *, allow_null: bool = False) -> bool:
    if allow_null and value is None:
        return True
    return (
        isinstance(value, str)
        or (isinstance(value, (int, float)) and not isinstance(value, bool))
    )


def validate_message(message: Any) -> dict[str, Any]:
    """Validate one JSON-RPC 2.0 request, notification, or response."""
    if not isinstance(message, dict):
        raise PluginRPCProtocolError("JSON-RPC message must be an object.")
    _reject_non_finite_numbers(message)
    if message.get("jsonrpc") != "2.0":
        raise PluginRPCProtocolError("JSON-RPC version must be '2.0'.")

    if "method" in message:
        if not isinstance(message["method"], str) or not message["method"].strip():
            raise PluginRPCProtocolError("JSON-RPC method must be a non-empty string.")
        if "id" in message and not _valid_id(message["id"]):
            raise PluginRPCProtocolError("JSON-RPC request ID must be a string or number.")
        if "result" in message or "error" in message:
            raise PluginRPCProtocolError("JSON-RPC request cannot contain result or error.")
        if "params" in message and not isinstance(message["params"], (dict, list)):
            raise PluginRPCProtocolError("JSON-RPC params must be an object or array.")
        allowed = {"jsonrpc", "method", "params", "id"}
        if set(message) - allowed:
            raise PluginRPCProtocolError("JSON-RPC request contains unknown fields.")
        return message

    if "id" not in message or not _valid_id(message["id"], allow_null=True):
        raise PluginRPCProtocolError("JSON-RPC response must contain a valid ID.")
    has_result = "result" in message
    has_error = "error" in message
    if has_result == has_error:
        raise PluginRPCProtocolError("JSON-RPC response must contain exactly one of result or error.")
    if has_error:
        error = message["error"]
        if not isinstance(error, dict) or set(error) - {"code", "message", "data"}:
            raise PluginRPCProtocolError("JSON-RPC error object is malformed.")
        code = error.get("code")
        text = error.get("message")
        if isinstance(code, bool) or not isinstance(code, int) or not isinstance(text, str):
            raise PluginRPCProtocolError("JSON-RPC error requires an integer code and string message.")
    allowed = {"jsonrpc", "id", "result", "error"}
    if set(message) - allowed:
        raise PluginRPCProtocolError("JSON-RPC response contains unknown fields.")
    return message


def encode_message(message: Mapping[str, Any], *, max_bytes: int = MAX_MESSAGE_BYTES) -> bytes:
    """Validate and encode one compact newline-terminated JSON-RPC message."""
    if not isinstance(message, Mapping):
        raise TypeError("message must be a mapping")
    normalized = validate_message(dict(message))
    try:
        payload = json.dumps(
            normalized,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise PluginRPCProtocolError(f"JSON-RPC message cannot be encoded: {exc}") from exc
    if len(payload) > max_bytes:
        raise PluginRPCProtocolError("JSON-RPC message exceeds the configured size limit.")
    return payload + b"\n"


def decode_message(data: bytes | bytearray | memoryview, *, max_bytes: int = MAX_MESSAGE_BYTES) -> dict[str, Any]:
    """Decode and validate exactly one newline-delimited JSON-RPC message."""
    raw = bytes(data)
    if len(raw) > max_bytes:
        raise PluginRPCProtocolError("JSON-RPC message exceeds the configured size limit.")
    if not raw.endswith(b"\n"):
        raise PluginRPCProtocolError("JSON-RPC message is not newline terminated.")
    body = raw[:-1]
    if body.endswith(b"\r"):
        body = body[:-1]
    if not body:
        raise PluginRPCProtocolError("JSON-RPC message cannot be empty.")
    try:
        text = body.decode("utf-8")
        parsed = json.loads(
            text,
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise PluginRPCProtocolError(f"Invalid JSON-RPC JSON: {exc}") from exc
    return validate_message(parsed)


def read_message(stream: BinaryIO, *, max_bytes: int = MAX_MESSAGE_BYTES) -> dict[str, Any] | None:
    """Read one bounded message. Return None only for clean EOF between messages."""
    if not hasattr(stream, "readline"):
        raise TypeError("stream must provide binary readline()")
    raw = stream.readline(max_bytes + 2)
    if raw == b"":
        return None
    if len(raw) > max_bytes + 1 or not raw.endswith(b"\n"):
        raise PluginRPCProtocolError("JSON-RPC input line is oversized or unterminated.")
    return decode_message(raw, max_bytes=max_bytes)


def write_message(stream: BinaryIO, message: Mapping[str, Any], *, max_bytes: int = MAX_MESSAGE_BYTES) -> None:
    """Write one complete message and flush it to the peer."""
    payload = encode_message(message, max_bytes=max_bytes)
    try:
        stream.write(payload)
        stream.flush()
    except (OSError, ValueError) as exc:
        raise PluginRPCError(f"Could not write JSON-RPC message: {exc}") from exc
