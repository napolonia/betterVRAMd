"""Mock-only tests for the private worker IPC framing and client."""
from __future__ import annotations

import json
import socket
import struct
import threading

import pytest

from vramd.worker.ipc import (
    PROTOCOL_VERSION,
    WorkerIPCClient,
    WorkerIPCProtocolError,
    WorkerIPCRemoteError,
    WorkerIPCTimeout,
    WorkerIPCUnavailable,
)

_HEADER = struct.Struct("!I")


def send_frame(channel: socket.socket, payload: dict) -> None:
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    channel.sendall(_HEADER.pack(len(data)) + data)


def receive_exact(channel: socket.socket, size: int) -> bytes:
    body = bytearray()
    while len(body) < size:
        chunk = channel.recv(size - len(body))
        if not chunk:
            raise EOFError("socket closed before the full test frame arrived")
        body.extend(chunk)
    return bytes(body)


def receive_frame(channel: socket.socket) -> dict:
    (size,) = _HEADER.unpack(receive_exact(channel, _HEADER.size))
    return json.loads(receive_exact(channel, size))


def ready_message() -> dict:
    return {"version": PROTOCOL_VERSION, "type": "ready", "status": "awake"}


def test_worker_ipc_ready_handshake_and_request_round_trip():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    errors = []

    def worker():
        try:
            send_frame(worker_socket, ready_message())
            request = receive_frame(worker_socket)
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": request["id"],
                "ok": True,
                "result": {"status": "sleeping", "echo": request["payload"]},
            })
        except Exception as exc:  # surfaced in the test thread
            errors.append(exc)
        finally:
            worker_socket.close()

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        assert client.wait_ready(timeout=1)["status"] == "awake"
        result = client.request("sleep", {"reason": "test"}, timeout=1)
        assert result == {"status": "sleeping", "echo": {"reason": "test"}}
    finally:
        client.close()
        thread.join(timeout=1)
    assert not errors


def test_worker_ipc_rejects_requests_before_ready():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    try:
        with pytest.raises(WorkerIPCUnavailable, match="readiness handshake"):
            client.request("status", timeout=0.1)
    finally:
        client.close()
        worker_socket.close()


def test_worker_ipc_reports_remote_operation_error_without_closing_channel():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)

    def worker():
        send_frame(worker_socket, ready_message())
        request = receive_frame(worker_socket)
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": request["id"],
            "ok": False,
            "error": {"code": "sleep_failed", "message": "VMM backup failed"},
        })
        request = receive_frame(worker_socket)
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": request["id"],
            "ok": True,
            "result": {"status": "awake"},
        })

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        client.wait_ready(timeout=1)
        with pytest.raises(WorkerIPCRemoteError, match="VMM backup failed") as caught:
            client.request("sleep", timeout=1)
        assert caught.value.code == "sleep_failed"
        assert client.request("status", timeout=1) == {"status": "awake"}
    finally:
        client.close()
        worker_socket.close()
        thread.join(timeout=1)


def test_worker_ipc_rejects_response_id_mismatch_and_closes_channel():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)

    def worker():
        send_frame(worker_socket, ready_message())
        receive_frame(worker_socket)
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": 999,
            "ok": True,
            "result": {},
        })

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        client.wait_ready(timeout=1)
        with pytest.raises(WorkerIPCProtocolError, match="response ID"):
            client.request("status", timeout=1)
        assert client.is_closed
    finally:
        client.close()
        worker_socket.close()
        thread.join(timeout=1)


def test_worker_ipc_rejects_unsupported_protocol_version():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    send_frame(worker_socket, {"version": 2, "type": "ready", "status": "awake"})
    try:
        with pytest.raises(WorkerIPCProtocolError, match="protocol version"):
            client.wait_ready(timeout=1)
        assert client.is_closed
    finally:
        client.close()
        worker_socket.close()


def test_worker_ipc_rejects_oversized_incoming_frame_before_reading_body():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket, max_frame_bytes=32)
    worker_socket.sendall(_HEADER.pack(33))
    try:
        with pytest.raises(WorkerIPCProtocolError, match="oversized"):
            client.wait_ready(timeout=1)
    finally:
        client.close()
        worker_socket.close()


def test_worker_ipc_rejects_oversized_outgoing_frame():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket, max_frame_bytes=32)
    try:
        client._ready = True  # isolate the frame-size contract from handshake
        with pytest.raises(WorkerIPCProtocolError, match="maximum frame size"):
            client.request("completion", {"prompt": "x" * 100}, timeout=1)
        assert client.is_closed
    finally:
        client.close()
        worker_socket.close()


def test_worker_ipc_times_out_and_closes_uncertain_channel():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)

    def worker():
        send_frame(worker_socket, ready_message())
        receive_frame(worker_socket)
        # Deliberately leave the response pending until the client times out.
        threading.Event().wait(0.2)

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        client.wait_ready(timeout=1)
        with pytest.raises(WorkerIPCTimeout):
            client.request("completion", {"prompt": "test"}, timeout=0.05)
        assert client.is_closed
    finally:
        client.close()
        worker_socket.close()
        thread.join(timeout=1)


def test_worker_ipc_detects_unexpected_eof():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    worker_socket.close()
    try:
        with pytest.raises(WorkerIPCUnavailable, match="closed the IPC channel"):
            client.wait_ready(timeout=1)
        assert client.is_closed
    finally:
        client.close()


def test_worker_ipc_rejects_non_finite_timeout():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    with pytest.raises(ValueError, match="positive finite number"):
        client.wait_ready(timeout=float("inf"))
    client.close()
    worker_socket.close()
