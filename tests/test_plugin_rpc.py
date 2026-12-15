"""Focused tests for the plugin JSON-RPC stdio framing contract."""
from __future__ import annotations

import io
import json

import pytest

from vramd.plugins.rpc import (
    MAX_MESSAGE_BYTES,
    PluginRPCError,
    PluginRPCProtocolError,
    decode_message,
    encode_message,
    read_message,
    validate_message,
    write_message,
)


def test_request_and_notification_round_trip():
    request = {"jsonrpc": "2.0", "id": 7, "method": "initialize", "params": {"protocolVersion": 1}}
    notification = {"jsonrpc": "2.0", "method": "notifications/ready"}
    assert decode_message(encode_message(request)) == request
    assert decode_message(encode_message(notification)) == notification


def test_response_and_error_round_trip():
    response = {"jsonrpc": "2.0", "id": "abc", "result": {"ready": True}}
    error = {"jsonrpc": "2.0", "id": 3, "error": {"code": -32000, "message": "failed", "data": {"retry": False}}}
    assert decode_message(encode_message(response)) == response
    assert decode_message(encode_message(error)) == error


@pytest.mark.parametrize("message", [
    [],
    {"jsonrpc": "1.0", "id": 1, "method": "x"},
    {"jsonrpc": "2.0", "id": True, "method": "x"},
    {"jsonrpc": "2.0", "method": ""},
    {"jsonrpc": "2.0", "method": "x", "params": "not-object-or-array"},
    {"jsonrpc": "2.0", "method": "x", "result": {}},
    {"jsonrpc": "2.0", "id": 1},
    {"jsonrpc": "2.0", "id": 1, "result": {}, "error": {"code": 1, "message": "x"}},
    {"jsonrpc": "2.0", "id": 1, "error": {"code": True, "message": "x"}},
    {"jsonrpc": "2.0", "id": 1, "error": {"code": 1, "message": 2}},
    {"jsonrpc": "2.0", "id": 1, "result": {}, "unexpected": True},
])
def test_rejects_malformed_messages(message):
    with pytest.raises(PluginRPCProtocolError):
        validate_message(message)


def test_rejects_duplicate_keys_and_non_finite_numbers():
    with pytest.raises(PluginRPCProtocolError, match="duplicate object key"):
        decode_message(b'{"jsonrpc":"2.0","id":1,"id":2,"result":{}}\n')
    with pytest.raises(PluginRPCProtocolError, match="non-standard JSON constant"):
        decode_message(b'{"jsonrpc":"2.0","id":1,"result":NaN}\n')


def test_rejects_invalid_utf8_and_unterminated_message():
    with pytest.raises(PluginRPCProtocolError, match="Invalid JSON"):
        decode_message(b'{"jsonrpc":"2.0","id":1,"result":"\xff"}\n')
    with pytest.raises(PluginRPCProtocolError, match="newline terminated"):
        decode_message(b'{"jsonrpc":"2.0","id":1,"result":{}}')


def test_enforces_message_size_on_encode_and_decode():
    message = {"jsonrpc": "2.0", "id": 1, "result": {"data": "x" * 100}}
    with pytest.raises(PluginRPCProtocolError, match="size limit"):
        encode_message(message, max_bytes=32)
    with pytest.raises(PluginRPCProtocolError, match="size limit"):
        decode_message(encode_message(message), max_bytes=32)
    assert MAX_MESSAGE_BYTES > 0


def test_read_message_handles_clean_eof_and_multiple_lines():
    stream = io.BytesIO(encode_message({"jsonrpc": "2.0", "id": 1, "result": {}}))
    assert read_message(stream) == {"jsonrpc": "2.0", "id": 1, "result": {}}
    assert read_message(stream) is None


def test_read_message_rejects_oversized_and_unterminated_lines():
    with pytest.raises(PluginRPCProtocolError, match="oversized or unterminated"):
        read_message(io.BytesIO(b"x" * 20), max_bytes=8)
    with pytest.raises(PluginRPCProtocolError, match="oversized or unterminated"):
        read_message(io.BytesIO(b"x" * 8), max_bytes=8)


def test_write_message_flushes_complete_line():
    class RecordingStream(io.BytesIO):
        flushed = False

        def flush(self):
            self.flushed = True

    stream = RecordingStream()
    message = {"jsonrpc": "2.0", "id": 1, "result": {"ok": True}}
    write_message(stream, message)
    assert stream.getvalue() == encode_message(message)
    assert stream.flushed


def test_write_message_surfaces_broken_pipe():
    class BrokenStream:
        def write(self, payload):
            raise BrokenPipeError("closed")

        def flush(self):
            pass

    with pytest.raises(PluginRPCError, match="Could not write"):
        write_message(BrokenStream(), {"jsonrpc": "2.0", "id": 1, "result": {}})

def test_rejects_numeric_overflow_to_infinity():
    with pytest.raises(PluginRPCProtocolError, match="non-finite"):
        decode_message(b'{"jsonrpc":"2.0","id":1,"result":1e999}\\n')
