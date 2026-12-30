from __future__ import annotations

import io
import struct

import pytest

from vramd.plugins.runtime_owner_protocol import (
    MAX_RUNTIME_OWNER_MESSAGE_BYTES,
    RUNTIME_OWNER_PROTOCOL_VERSION,
    RuntimeOwnerProtocolError,
    decode_message_frame,
    encode_message,
    read_message,
    validate_request,
    validate_response,
    write_message,
)


def test_runtime_owner_message_round_trips_and_streams():
    message = {
        "version": RUNTIME_OWNER_PROTOCOL_VERSION,
        "request_id": "request-1",
        "operation": "runtime.snapshot",
        "payload": {"include_components": True, "filters": ["plugin.a", "plugin.b"]},
    }

    frame = encode_message(message)

    assert decode_message_frame(frame) == message
    stream = io.BytesIO()
    write_message(stream, message)
    stream.seek(0)
    assert read_message(stream) == message


@pytest.mark.parametrize(
    "frame",
    [
        b"",
        struct.pack("!I", 0),
        struct.pack("!I", MAX_RUNTIME_OWNER_MESSAGE_BYTES + 1),
        struct.pack("!I", 4) + b"{}",
        struct.pack("!I", 1) + b" ",
        struct.pack("!I", 2) + b"[]",
    ],
)
def test_runtime_owner_rejects_malformed_frames(frame):
    with pytest.raises(RuntimeOwnerProtocolError):
        decode_message_frame(frame)


def test_runtime_owner_rejects_oversized_and_non_json_values():
    with pytest.raises(RuntimeOwnerProtocolError):
        encode_message({"payload": "x" * MAX_RUNTIME_OWNER_MESSAGE_BYTES})
    with pytest.raises(RuntimeOwnerProtocolError):
        encode_message({"payload": object()})
    with pytest.raises(RuntimeOwnerProtocolError):
        encode_message({"payload": float("nan")})


def test_runtime_owner_rejects_excessive_json_depth():
    value = None
    for _ in range(34):
        value = [value]
    with pytest.raises(RuntimeOwnerProtocolError, match="nesting depth"):
        encode_message({"payload": value})


def test_runtime_owner_request_envelope_is_strict():
    request = {
        "version": RUNTIME_OWNER_PROTOCOL_VERSION,
        "request_id": "request-2",
        "operation": "package.mutation.reserve",
        "payload": {"plugin_id": "sample.plugin"},
    }

    assert validate_request(request) is request
    with pytest.raises(RuntimeOwnerProtocolError):
        validate_request({**request, "extra": True})
    with pytest.raises(RuntimeOwnerProtocolError):
        validate_request({**request, "version": True})
    with pytest.raises(RuntimeOwnerProtocolError):
        validate_request({**request, "payload": []})


def test_runtime_owner_response_envelope_is_strict():
    success = {
        "version": RUNTIME_OWNER_PROTOCOL_VERSION,
        "request_id": "request-3",
        "ok": True,
        "result": {"state": "stopped"},
        "error": None,
    }
    failure = {
        "version": RUNTIME_OWNER_PROTOCOL_VERSION,
        "request_id": "request-3",
        "ok": False,
        "result": None,
        "error": {"code": "owner_busy", "message": "Runtime owner is busy."},
    }

    assert validate_response(success) is success
    assert validate_response(failure) is failure
    with pytest.raises(RuntimeOwnerProtocolError):
        validate_response({**success, "error": {"code": "bad", "message": "bad"}})
    with pytest.raises(RuntimeOwnerProtocolError):
        validate_response({**failure, "result": {}})
