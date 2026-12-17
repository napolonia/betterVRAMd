"""Focused tests for the native Worker-owned logical-turn IPC contract."""
from __future__ import annotations

import json
import socket
import struct
import threading

from vramd.worker.ipc import PROTOCOL_VERSION, WorkerIPCClient

_HEADER = struct.Struct("!I")


def send_frame(channel: socket.socket, payload: dict) -> None:
    data = json.dumps(payload, separators=(",", ":")).encode("utf-8")
    channel.sendall(_HEADER.pack(len(data)) + data)


def receive_exact(channel: socket.socket, size: int) -> bytes:
    data = bytearray()
    while len(data) < size:
        chunk = channel.recv(size - len(data))
        if not chunk:
            raise EOFError("worker test socket closed")
        data.extend(chunk)
    return bytes(data)


def receive_frame(channel: socket.socket) -> dict:
    (size,) = _HEADER.unpack(receive_exact(channel, _HEADER.size))
    return json.loads(receive_exact(channel, size))


def ready() -> dict:
    return {"version": PROTOCOL_VERSION, "type": "ready", "status": "awake"}


def test_model_turn_remains_pending_while_independent_tool_result_is_sent():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    received_events = []
    event_seen = threading.Event()
    turn_result = {}
    turn_errors = []

    def on_turn_event(event):
        received_events.append(event)
        event_seen.set()

    def worker():
        try:
            send_frame(worker_socket, ready())
            turn_request = receive_frame(worker_socket)
            assert turn_request["command"] == "model_turn"
            turn_id = turn_request["payload"]["turn_id"]
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": turn_request["id"],
                "event": "turn_event",
                "data": {
                    "type": "tool_call",
                    "turn_id": turn_id,
                    "sequence": 1,
                    "tool_call_id": "call-1",
                    "name": "lookup",
                    "arguments": {"query": "Lisbon"},
                },
            })
            tool_request = receive_frame(worker_socket)
            assert tool_request["command"] == "tool_result"
            assert tool_request["payload"] == {
                "turn_id": turn_id,
                "tool_call_id": "call-1",
                "status": "completed",
                "content": "Sunny",
            }
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": tool_request["id"],
                "ok": True,
                "result": {"accepted": True},
            })
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": turn_request["id"],
                "ok": True,
                "result": {
                    "turn_id": turn_id,
                    "status": "completed",
                    "message": {"role": "assistant", "content": "It is sunny."},
                },
            })
        except Exception as exc:
            turn_errors.append(exc)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        client.wait_ready(timeout=1)
        def run_turn():
            try:
                turn_result.update(client.request_model_turn(
                    {"turn_id": "turn-1", "messages": [{"role": "user", "content": "Weather?"}]},
                    on_event=on_turn_event,
                ))
            except Exception as exc:
                turn_errors.append(exc)

        turn_thread = threading.Thread(target=run_turn, daemon=True)
        turn_thread.start()
        assert event_seen.wait(1)
        assert received_events[0]["type"] == "tool_call"
        assert client.send_tool_result({
            "turn_id": "turn-1",
            "tool_call_id": "call-1",
            "status": "completed",
            "content": "Sunny",
        }) == {"accepted": True}
        turn_thread.join(timeout=2)
        assert not turn_thread.is_alive()
        assert turn_result["message"]["content"] == "It is sunny."
    finally:
        client.close()
        worker_socket.close()
        thread.join(timeout=1)
    assert not turn_errors


def test_worker_ipc_rejects_turn_event_for_non_model_turn_request():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)

    def worker():
        send_frame(worker_socket, ready())
        request = receive_frame(worker_socket)
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": request["id"],
            "event": "turn_event",
            "data": {
                "type": "status",
                "turn_id": "turn-1",
                "sequence": 1,
                "status": "inference",
            },
        })

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        client.wait_ready(timeout=1)
        try:
            client.request("props", timeout=1, on_turn_event=lambda event: None)
        except Exception:
            pass
        assert client.is_closed
    finally:
        client.close()
        worker_socket.close()
        thread.join(timeout=1)
