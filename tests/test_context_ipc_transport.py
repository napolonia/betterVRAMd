"""Focused mock-only tests for Context event and reply IPC transport."""

from __future__ import annotations

import json
import socket
import struct
import threading

import pytest

from vramd.worker.context_executor import ContextEventExecutor
from vramd.worker.ipc import (
    PROTOCOL_VERSION,
    WorkerIPCClient,
    WorkerIPCProtocolError,
    WorkerIPCRemoteError,
    WorkerIPCUnavailable,
)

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


def context_prepare(turn_id: str) -> dict:
    return {
        "type": "context_prepare",
        "turn_id": turn_id,
        "sequence": 1,
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "conversation_id": "conversation-1",
        "source_manifest": {},
        "messages": [{"role": "user", "content": "hello"}],
        "provenance": [],
        "instructions": {},
        "request_config": {},
        "dependencies": {},
    }


def context_validate(turn_id: str) -> dict:
    return {
        "type": "context_validate",
        "turn_id": turn_id,
        "sequence": 3,
        "stage_id": "stage-1",
        "stage_sequence": 1,
        "candidate_revision": 0,
        "server_token_count": 12,
        "model_position_count": 15,
        "slot_context_capacity": 1024,
        "output_token_limit": -1,
        "modality": "text",
        "mtmd_used": False,
        "media_position_count": None,
    }


def send_turn_event(channel, request_id, data):
    send_frame(channel, {
        "version": PROTOCOL_VERSION,
        "id": request_id,
        "event": "turn_event",
        "data": data,
    })


def send_ack(channel, request, payload):
    send_frame(channel, {
        "version": PROTOCOL_VERSION,
        "id": request["id"],
        "ok": True,
        "result": {
            "accepted": True,
            "model_turn_request_id": payload["model_turn_request_id"],
            "turn_id": payload["turn_id"],
            "stage_id": payload["stage_id"],
            "stage_sequence": payload["stage_sequence"],
            "candidate_revision": payload["candidate_revision"],
        },
    })


def test_context_events_use_internal_callback_and_correlated_reply_commands():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    public_events = []
    context_events = []
    prepare_seen = threading.Event()
    validate_seen = threading.Event()
    turn_result = {}
    turn_errors = []
    worker_errors = []

    def on_context_event(request_id, event):
        context_events.append((request_id, event))
        if event["type"] == "context_prepare":
            prepare_seen.set()
        elif event["type"] == "context_validate":
            validate_seen.set()

    def worker():
        try:
            send_frame(worker_socket, ready())
            turn_request = receive_frame(worker_socket)
            request_id = turn_request["id"]
            turn_id = turn_request["payload"]["turn_id"]
            send_turn_event(worker_socket, request_id, context_prepare(turn_id))

            prepared = receive_frame(worker_socket)
            assert prepared["command"] == "context_prepared"
            prepared_payload = prepared["payload"]
            assert prepared_payload["model_turn_request_id"] == request_id
            assert prepared_payload["outcome"] == "ready"
            send_ack(worker_socket, prepared, prepared_payload)

            send_turn_event(worker_socket, request_id, {
                "type": "status",
                "turn_id": turn_id,
                "sequence": 2,
                "status": "inference",
            })
            send_turn_event(worker_socket, request_id, context_validate(turn_id))

            decision = receive_frame(worker_socket)
            assert decision["command"] == "context_decision"
            decision_payload = decision["payload"]
            assert decision_payload["model_turn_request_id"] == request_id
            assert decision_payload["decision"] == "accept"
            send_ack(worker_socket, decision, decision_payload)

            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": request_id,
                "ok": True,
                "result": {
                    "turn_id": turn_id,
                    "status": "completed",
                    "message": {"role": "assistant", "content": "done"},
                },
            })
        except BaseException as exc:
            worker_errors.append(exc)

    worker_thread = threading.Thread(target=worker, daemon=True)
    worker_thread.start()
    try:
        client.wait_ready(timeout=1)

        def run_turn():
            try:
                turn_result["value"] = client.request_model_turn(
                    {"turn_id": "turn-1", "messages": [{"role": "user", "content": "hello"}]},
                    on_event=public_events.append,
                    on_context_event=on_context_event,
                )
            except BaseException as exc:
                turn_errors.append(exc)

        turn_thread = threading.Thread(target=run_turn, daemon=True)
        turn_thread.start()

        assert prepare_seen.wait(2)
        original_request_id, prepared_event = context_events[0]
        client.send_context_prepared({
            "model_turn_request_id": original_request_id,
            "turn_id": prepared_event["turn_id"],
            "stage_id": prepared_event["stage_id"],
            "stage_sequence": prepared_event["stage_sequence"],
            "candidate_revision": prepared_event["candidate_revision"],
            "outcome": "ready",
            "messages": prepared_event["messages"],
            "provenance": prepared_event["provenance"],
        })

        assert validate_seen.wait(2)
        _, validation_event = context_events[1]
        client.send_context_decision({
            "model_turn_request_id": original_request_id,
            "turn_id": validation_event["turn_id"],
            "stage_id": validation_event["stage_id"],
            "stage_sequence": validation_event["stage_sequence"],
            "candidate_revision": validation_event["candidate_revision"],
            "decision": "accept",
        })

        turn_thread.join(timeout=2)
        worker_thread.join(timeout=2)
        assert not turn_thread.is_alive()
        assert not worker_thread.is_alive()
        assert not turn_errors
        assert not worker_errors
        assert turn_result["value"]["status"] == "completed"
        assert [event["type"] for event in public_events] == ["status"]
        assert [event["type"] for _, event in context_events] == [
            "context_prepare", "context_validate"
        ]
        assert all(request_id == original_request_id for request_id, _ in context_events)
    finally:
        client.close()
        worker_socket.close()


def test_context_reply_rejects_mismatched_acknowledgement_correlation():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    context_seen = threading.Event()
    context_event = {}
    turn_result = {}
    turn_errors = []

    def worker():
        try:
            send_frame(worker_socket, ready())
            turn_request = receive_frame(worker_socket)
            turn_id = turn_request["payload"]["turn_id"]
            send_turn_event(worker_socket, turn_request["id"], context_prepare(turn_id))
            reply = receive_frame(worker_socket)
            payload = reply["payload"]
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": reply["id"],
                "ok": True,
                "result": {
                    "accepted": True,
                    "model_turn_request_id": payload["model_turn_request_id"],
                    "turn_id": payload["turn_id"],
                    "stage_id": "wrong-stage",
                    "stage_sequence": payload["stage_sequence"],
                    "candidate_revision": payload["candidate_revision"],
                },
            })
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": turn_request["id"],
                "ok": True,
                "result": {"status": "completed", "turn_id": turn_id},
            })
        except BaseException as exc:
            turn_errors.append(exc)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        client.wait_ready(timeout=1)

        def on_context(request_id, event):
            context_event["request_id"] = request_id
            context_event["event"] = event
            context_seen.set()

        def run_turn():
            try:
                turn_result["value"] = client.request_model_turn(
                    {"turn_id": "turn-ack", "messages": [{"role": "user", "content": "hello"}]},
                    on_event=lambda _event: None,
                    on_context_event=on_context,
                )
            except BaseException as exc:
                turn_errors.append(exc)

        turn_thread = threading.Thread(target=run_turn, daemon=True)
        turn_thread.start()
        assert context_seen.wait(2)
        event = context_event["event"]
        payload = {
            "model_turn_request_id": context_event["request_id"],
            "turn_id": event["turn_id"],
            "stage_id": event["stage_id"],
            "stage_sequence": event["stage_sequence"],
            "candidate_revision": event["candidate_revision"],
            "outcome": "ready",
            "messages": [],
            "provenance": [],
        }
        with pytest.raises(WorkerIPCProtocolError, match="mismatched correlation"):
            client.send_context_prepared(payload)
        turn_thread.join(timeout=2)
        assert not turn_thread.is_alive()
        assert turn_result["value"]["status"] == "completed"
        assert not turn_errors
    finally:
        client.close()
        worker_socket.close()


def test_ipc_reader_remains_responsive_while_context_handler_is_busy():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    handler_started = threading.Event()
    release_handler = threading.Event()
    public_status_seen = threading.Event()
    turn_result = {}
    turn_errors = []
    worker_errors = []

    def submit_prepared(payload):
        return client.send_context_prepared(payload)

    def submit_decision(payload):
        return client.send_context_decision(payload)

    def handler(_request_id, _event):
        handler_started.set()
        assert release_handler.wait(2)
        return {"outcome": "ready", "messages": [], "provenance": []}

    executor = ContextEventExecutor(
        submit_prepared=submit_prepared,
        submit_decision=submit_decision,
        handler=handler,
    )
    executor.start()

    def worker():
        try:
            send_frame(worker_socket, ready())
            turn_request = receive_frame(worker_socket)
            request_id = turn_request["id"]
            turn_id = turn_request["payload"]["turn_id"]
            send_turn_event(worker_socket, request_id, context_prepare(turn_id))
            send_turn_event(worker_socket, request_id, {
                "type": "status",
                "turn_id": turn_id,
                "sequence": 2,
                "status": "still_streaming",
            })
            reply = receive_frame(worker_socket)
            assert reply["command"] == "context_prepared"
            send_ack(worker_socket, reply, reply["payload"])
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": request_id,
                "ok": True,
                "result": {"status": "completed", "turn_id": turn_id},
            })
        except BaseException as exc:
            worker_errors.append(exc)

    worker_thread = threading.Thread(target=worker, daemon=True)
    worker_thread.start()
    try:
        client.wait_ready(timeout=1)

        def run_turn():
            try:
                turn_result["value"] = client.request_model_turn(
                    {"turn_id": "turn-reader", "messages": [{"role": "user", "content": "hello"}]},
                    on_event=lambda event: public_status_seen.set()
                    if event.get("type") == "status" else None,
                    on_context_event=executor.enqueue,
                )
            except BaseException as exc:
                turn_errors.append(exc)

        turn_thread = threading.Thread(target=run_turn, daemon=True)
        turn_thread.start()
        assert handler_started.wait(2)
        # This event arrives after context_prepare while its handler is blocked.
        # It must still be dispatched by the same IPC reader thread.
        assert public_status_seen.wait(2)
        release_handler.set()
        turn_thread.join(timeout=2)
        worker_thread.join(timeout=2)
        assert not turn_thread.is_alive()
        assert not worker_thread.is_alive()
        assert not turn_errors
        assert not worker_errors
        assert turn_result["value"]["status"] == "completed"
    finally:
        release_handler.set()
        executor.stop_accepting_and_fail_pending()
        executor.join()
        client.close()
        worker_socket.close()


def test_context_reply_surfaces_native_rejection_without_closing_ipc():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    worker_errors = []

    def worker():
        try:
            send_frame(worker_socket, ready())
            reply = receive_frame(worker_socket)
            assert reply["command"] == "context_decision"
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": reply["id"],
                "ok": False,
                "error": {
                    "code": "context_wrong_gate",
                    "message": "The Context reply command does not match the pending gate.",
                },
            })
            follow_up = receive_frame(worker_socket)
            assert follow_up["command"] == "props"
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": follow_up["id"],
                "ok": True,
                "result": {"ready": True},
            })
        except BaseException as exc:
            worker_errors.append(exc)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        client.wait_ready(timeout=1)
        payload = {
            "model_turn_request_id": 41,
            "turn_id": "turn-1",
            "stage_id": "stage-1",
            "stage_sequence": 1,
            "candidate_revision": 0,
            "decision": "accept",
        }
        with pytest.raises(WorkerIPCRemoteError, match="does not match the pending gate") as caught:
            client.send_context_decision(payload)
        assert caught.value.code == "context_wrong_gate"
        assert client.is_ready
        assert client.request("props", timeout=1) == {"ready": True}
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert not worker_errors
    finally:
        client.close()
        worker_socket.close()


def test_peer_disconnect_wakes_pending_context_reply_request():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    worker_errors = []

    def worker():
        try:
            send_frame(worker_socket, ready())
            reply = receive_frame(worker_socket)
            assert reply["command"] == "context_prepared"
            worker_socket.close()
        except BaseException as exc:
            worker_errors.append(exc)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        client.wait_ready(timeout=1)
        payload = {
            "model_turn_request_id": 41,
            "turn_id": "turn-disconnect",
            "stage_id": "stage-1",
            "stage_sequence": 1,
            "candidate_revision": 0,
            "outcome": "ready",
            "messages": [],
            "provenance": [],
        }
        with pytest.raises(WorkerIPCUnavailable, match="closed|channel"):
            client.send_context_prepared(payload)
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert not worker_errors
    finally:
        client.close()
        worker_socket.close()


def test_cancellation_keeps_original_model_turn_request_identity_during_context_event():
    client_socket, worker_socket = socket.socketpair()
    cancel_client, cancel_worker = socket.socketpair()
    client = WorkerIPCClient(client_socket, control_channel=cancel_client)
    context_seen = threading.Event()
    context_ids = []
    worker_errors = []
    turn_errors = []

    def worker():
        try:
            send_frame(worker_socket, ready())
            turn_request = receive_frame(worker_socket)
            request_id = turn_request["id"]
            send_turn_event(
                worker_socket,
                request_id,
                context_prepare(turn_request["payload"]["turn_id"]),
            )
            cancelled_id = struct.unpack("!Q", receive_exact(cancel_worker, 8))[0]
            context_ids.append((request_id, cancelled_id))
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": request_id,
                "ok": False,
                "error": {"code": "cancelled", "message": "cancelled during Context wait"},
            })
        except BaseException as exc:
            worker_errors.append(exc)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        client.wait_ready(timeout=1)

        def run_turn():
            try:
                client.request_model_turn(
                    {"turn_id": "turn-cancel", "messages": [{"role": "user", "content": "hello"}]},
                    on_event=lambda _event: None,
                    on_context_event=lambda request_id, _event: context_seen.set(),
                    request_tag=77,
                )
            except BaseException as exc:
                turn_errors.append(exc)

        turn_thread = threading.Thread(target=run_turn, daemon=True)
        turn_thread.start()
        assert context_seen.wait(2)
        assert client.cancel_request_tag(77)
        turn_thread.join(timeout=2)
        thread.join(timeout=2)
        assert not turn_thread.is_alive()
        assert not thread.is_alive()
        assert len(context_ids) == 1
        assert context_ids[0][0] == context_ids[0][1]
        assert turn_errors
        assert not worker_errors
    finally:
        client.close()
        worker_socket.close()
        cancel_worker.close()
