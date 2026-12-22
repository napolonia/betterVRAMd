"""Mock-only tests for the private worker IPC framing and client."""
from __future__ import annotations

import json
import socket
import struct
import threading
import time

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
    diagnostics = {
        "model_position_count": 4200,
        "usable_input_budget": 4000,
        "slot_context_capacity": 8192,
    }

    def worker():
        send_frame(worker_socket, ready_message())
        request = receive_frame(worker_socket)
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": request["id"],
            "ok": False,
            "error": {
                "code": "context_budget_exceeded",
                "message": "The candidate exceeds the usable context budget.",
                "details": diagnostics,
            },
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
        with pytest.raises(WorkerIPCRemoteError, match="usable context budget") as caught:
            client.request("sleep", timeout=1)
        assert caught.value.code == "context_budget_exceeded"
        assert caught.value.details == diagnostics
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


def test_worker_ipc_timeout_cancels_only_its_request():
    client_socket, worker_socket = socket.socketpair()
    control_client, control_worker = socket.socketpair()
    client = WorkerIPCClient(client_socket, control_channel=control_client)
    results = {}
    failures = {}
    release_worker = threading.Event()

    def worker():
        send_frame(worker_socket, ready_message())
        requests = [receive_frame(worker_socket), receive_frame(worker_socket)]
        slow = next(item for item in requests if item["payload"]["marker"] == "slow")
        control_worker.settimeout(1)
        cancelled_id = struct.unpack("!Q", receive_exact(control_worker, 8))[0]
        assert cancelled_id == slow["id"]
        fast = next(item for item in requests if item["payload"]["marker"] == "fast")
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": fast["id"],
            "ok": True,
            "result": {"marker": "fast"},
        })
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": slow["id"],
            "ok": False,
            "error": {"code": "cancelled", "message": "cancelled"},
        })
        release_worker.wait(timeout=1)
        worker_socket.close()
        control_worker.close()

    def issue(marker, command, timeout):
        try:
            results[marker] = client.request(
                command,
                {"marker": marker},
                timeout=timeout,
            )
        except WorkerIPCTimeout:
            failures[marker] = "timeout"

    thread = threading.Thread(target=worker)
    thread.start()
    slow_thread = threading.Thread(target=issue, args=("slow", "completion", 0.1))
    fast_thread = threading.Thread(target=issue, args=("fast", "chat_completion", 2))
    try:
        client.wait_ready(timeout=1)
        slow_thread.start()
        fast_thread.start()
        slow_thread.join(timeout=2)
        fast_thread.join(timeout=2)
        assert not slow_thread.is_alive()
        assert not fast_thread.is_alive()
        assert failures == {"slow": "timeout"}
        assert results == {"fast": {"marker": "fast"}}
        assert client.is_ready
        assert not client.is_closed
    finally:
        release_worker.set()
        client.close()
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


def test_worker_ipc_multiplexes_concurrent_requests_and_correlates_responses():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    errors = []

    def worker():
        try:
            send_frame(worker_socket, ready_message())
            first = receive_frame(worker_socket)
            second = receive_frame(worker_socket)
            assert first["id"] != second["id"]
            # Deliberately return in the opposite order from submission.
            for request in (second, first):
                send_frame(worker_socket, {
                    "version": PROTOCOL_VERSION,
                    "id": request["id"],
                    "ok": True,
                    "result": {"command": request["command"]},
                })
        except Exception as exc:
            errors.append(exc)
        finally:
            worker_socket.close()

    thread = threading.Thread(target=worker)
    thread.start()
    results = {}
    failures = []

    def issue(command):
        try:
            results[command] = client.request(command, timeout=2)
        except Exception as exc:
            failures.append(exc)

    try:
        client.wait_ready(timeout=1)
        first = threading.Thread(target=issue, args=("status",))
        second = threading.Thread(target=issue, args=("props",))
        first.start()
        second.start()
        first.join(timeout=2)
        second.join(timeout=2)
        assert not first.is_alive()
        assert not second.is_alive()
        assert not failures
        assert results == {
            "status": {"command": "status"},
            "props": {"command": "props"},
        }
        assert not client.is_busy
    finally:
        client.close()
        thread.join(timeout=1)
    assert not errors


def test_worker_ipc_cancels_one_tagged_request_while_another_is_active():
    client_socket, worker_socket = socket.socketpair()
    control_client, control_worker = socket.socketpair()
    client = WorkerIPCClient(client_socket, control_channel=control_client)
    errors = []

    def worker():
        try:
            send_frame(worker_socket, ready_message())
            requests = [receive_frame(worker_socket), receive_frame(worker_socket)]
            target = next(item for item in requests if item["payload"]["marker"] == "two")
            control_worker.settimeout(1)
            cancelled_id = struct.unpack("!Q", receive_exact(control_worker, 8))[0]
            assert cancelled_id == target["id"]
            for item in requests:
                if item["id"] == cancelled_id:
                    send_frame(worker_socket, {
                        "version": PROTOCOL_VERSION,
                        "id": item["id"],
                        "ok": False,
                        "error": {"code": "cancelled", "message": "cancelled"},
                    })
                else:
                    send_frame(worker_socket, {
                        "version": PROTOCOL_VERSION,
                        "id": item["id"],
                        "ok": True,
                        "result": {"marker": item["payload"]["marker"]},
                    })
        except Exception as exc:
            errors.append(exc)
        finally:
            worker_socket.close()
            control_worker.close()

    thread = threading.Thread(target=worker)
    thread.start()
    results = {}
    failures = {}

    def issue(marker, tag):
        try:
            results[marker] = client.request(
                "chat_completion",
                {"marker": marker},
                timeout=2,
                request_tag=tag,
            )
        except WorkerIPCRemoteError as exc:
            failures[marker] = exc.code

    first = threading.Thread(target=issue, args=("one", 101))
    second = threading.Thread(target=issue, args=("two", 202))
    try:
        client.wait_ready(timeout=1)
        first.start()
        second.start()
        deadline = time.monotonic() + 1
        while len(client.active_request_ids) < 2 and time.monotonic() < deadline:
            threading.Event().wait(0.005)
        assert len(client.active_request_ids) == 2
        assert client.cancel_request_tag(202) is True
        first.join(timeout=2)
        second.join(timeout=2)
        assert not first.is_alive()
        assert not second.is_alive()
        assert results == {"one": {"marker": "one"}}
        assert failures == {"two": "cancelled"}
    finally:
        client.close()
        thread.join(timeout=1)
    assert not errors


def test_worker_ipc_latches_cancel_before_request_registration():
    client_socket, worker_socket = socket.socketpair()
    control_client, control_worker = socket.socketpair()
    client = WorkerIPCClient(client_socket, control_channel=control_client)
    cancel_result = []
    request_errors = []
    cancel_done = threading.Event()

    def worker():
        send_frame(worker_socket, ready_message())
        request = receive_frame(worker_socket)
        cancelled_id = struct.unpack("!Q", receive_exact(control_worker, 8))[0]
        assert cancelled_id == request["id"]
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": request["id"],
            "ok": False,
            "error": {"code": "cancelled", "message": "cancelled"},
        })
        worker_socket.close()
        control_worker.close()

    def cancel():
        cancel_result.append(client.cancel_request_tag(303))
        cancel_done.set()

    def issue():
        try:
            client.request(
                "chat_completion",
                {"prompt": "wait for cancellation"},
                timeout=2,
                request_tag=303,
            )
        except WorkerIPCRemoteError as exc:
            request_errors.append(exc.code)

    worker_thread = threading.Thread(target=worker)
    worker_thread.start()
    try:
        client.wait_ready(timeout=1)
        cancel_thread = threading.Thread(target=cancel)
        cancel_thread.start()
        assert cancel_done.wait(timeout=1)
        assert cancel_result == [True]
        request_thread = threading.Thread(target=issue)
        request_thread.start()
        cancel_thread.join(timeout=2)
        request_thread.join(timeout=2)
        assert not cancel_thread.is_alive()
        assert not request_thread.is_alive()
        assert cancel_result == [True]
        assert request_errors == ["cancelled"]
    finally:
        client.close()
        worker_thread.join(timeout=1)


def test_worker_ipc_close_interrupts_an_in_flight_request():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    request_errors = []

    def worker():
        send_frame(worker_socket, ready_message())
        try:
            receive_frame(worker_socket)
            # Wait until the client closes its end instead of replying.
            worker_socket.recv(1)
        except (EOFError, OSError):
            # close() may race the request write; EOF before a complete frame
            # is the expected signal that the parent aborted the channel.
            pass
        finally:
            worker_socket.close()

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        client.wait_ready(timeout=1)

        def make_request():
            try:
                client.request("completion", {"prompt": "test"}, timeout=5)
            except Exception as exc:
                request_errors.append(exc)

        request_thread = threading.Thread(target=make_request)
        request_thread.start()
        assert client.is_busy
        client.close()
        request_thread.join(timeout=1)
        assert not request_thread.is_alive()
        assert request_errors
        assert isinstance(request_errors[0], WorkerIPCUnavailable)
    finally:
        client.close()
        worker_socket.close()
        thread.join(timeout=1)


@pytest.mark.parametrize("command", ["completion", "chat_completion"])
def test_worker_ipc_cancel_active_uses_independent_channel_and_request_id(command):
    client_socket, worker_socket = socket.socketpair()
    control_client, control_worker = socket.socketpair()
    client = WorkerIPCClient(client_socket, control_channel=control_client)
    errors = []

    def worker():
        try:
            send_frame(worker_socket, ready_message())
            request = receive_frame(worker_socket)
            assert request["command"] == command
            control_worker.settimeout(1)
            request_id = struct.unpack("!Q", receive_exact(control_worker, 8))[0]
            assert request_id == request["id"]
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": request["id"],
                "ok": False,
                "error": {"code": "cancelled", "message": "cancelled"},
            })
        except Exception as exc:
            errors.append(exc)
        finally:
            worker_socket.close()
            control_worker.close()

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        assert client.wait_ready(timeout=1)["status"] == "awake"
        result = []
        request_thread = threading.Thread(
            target=lambda: _capture_remote_error(
                client, result, command
            )
        )
        request_thread.start()
        deadline = threading.Event()
        for _ in range(100):
            if client.cancel_active():
                break
            deadline.wait(0.005)
        else:
            pytest.fail("completion request did not become active")
        request_thread.join(timeout=2)
        assert not request_thread.is_alive()
        assert result == ["cancelled"]
        assert client.cancel_active() is False
    finally:
        client.close()
        thread.join(timeout=1)
    assert not errors


def _capture_remote_error(client, result, command="completion"):
    try:
        client.request(command, {"prompt": "hello"}, timeout=2)
    except WorkerIPCRemoteError as exc:
        result.append(exc.code)


def test_worker_ipc_channel_remains_reusable_after_cancelled_completion():
    client_socket, worker_socket = socket.socketpair()
    control_client, control_worker = socket.socketpair()
    client = WorkerIPCClient(client_socket, control_channel=control_client)
    errors = []

    def worker():
        try:
            send_frame(worker_socket, ready_message())
            completion = receive_frame(worker_socket)
            control_worker.settimeout(1)
            cancelled_id = struct.unpack("!Q", receive_exact(control_worker, 8))[0]
            assert cancelled_id == completion["id"]
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": completion["id"],
                "ok": False,
                "error": {"code": "cancelled", "message": "cancelled"},
            })

            sleep_request = receive_frame(worker_socket)
            assert sleep_request["command"] == "sleep"
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": sleep_request["id"],
                "ok": True,
                "result": {"status": "sleeping"},
            })
            # Keep the worker endpoint alive until the client explicitly closes.
            assert worker_socket.recv(1) == b""
        except Exception as exc:
            errors.append(exc)
        finally:
            worker_socket.close()
            control_worker.close()

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        assert client.wait_ready(timeout=1)["status"] == "awake"
        result = []
        request_thread = threading.Thread(
            target=lambda: _capture_remote_error(client, result)
        )
        request_thread.start()
        for _ in range(100):
            if client.cancel_active():
                break
            threading.Event().wait(0.005)
        else:
            pytest.fail("completion request did not become active")
        request_thread.join(timeout=2)
        assert not request_thread.is_alive()
        assert result == ["cancelled"]

        assert client.request("sleep", {}, timeout=1) == {"status": "sleeping"}
        assert client.is_ready is True
        assert client.is_closed is False
    finally:
        client.close()
        thread.join(timeout=1)
    assert not errors



def test_worker_ipc_stream_delivers_correlated_chunks_before_final_response():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    errors = []

    def worker():
        try:
            send_frame(worker_socket, ready_message())
            request = receive_frame(worker_socket)
            for chunk in ("data: {\"content\":\"hel\"}\\n\\n", "data: {\"content\":\"lo\"}\\n\\n"):
                send_frame(worker_socket, {
                    "version": PROTOCOL_VERSION,
                    "id": request["id"],
                    "event": "chunk",
                    "data": chunk,
                })
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": request["id"],
                "ok": True,
                "result": {"streamed": True},
            })
            # A completed stream does not terminate the worker IPC session.
            assert worker_socket.recv(1) == b""
        except Exception as exc:
            errors.append(exc)
        finally:
            worker_socket.close()

    thread = threading.Thread(target=worker)
    thread.start()
    chunks = []
    try:
        client.wait_ready(timeout=1)
        result = client.request_stream(
            "completion",
            {"stream": True},
            timeout=1,
            on_chunk=chunks.append,
        )
        assert result == {"streamed": True}
        assert chunks == [
            "data: {\"content\":\"hel\"}\\n\\n",
            "data: {\"content\":\"lo\"}\\n\\n",
        ]
        assert client.is_ready and not client.is_closed
    finally:
        client.close()
        thread.join(timeout=1)
    assert not errors


def test_worker_ipc_stream_callback_error_drains_stream_and_preserves_channel():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    errors = []

    def worker():
        try:
            send_frame(worker_socket, ready_message())
            request = receive_frame(worker_socket)
            for chunk in ("first", "second"):
                send_frame(worker_socket, {
                    "version": PROTOCOL_VERSION,
                    "id": request["id"],
                    "event": "chunk",
                    "data": chunk,
                })
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": request["id"],
                "ok": True,
                "result": {"streamed": True},
            })
            status = receive_frame(worker_socket)
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": status["id"],
                "ok": True,
                "result": {"status": "awake"},
            })
        except Exception as exc:
            errors.append(exc)
        finally:
            worker_socket.close()

    thread = threading.Thread(target=worker)
    thread.start()
    calls = []

    def fail_on_first_chunk(chunk):
        calls.append(chunk)
        raise ValueError("consumer failed")

    try:
        client.wait_ready(timeout=1)
        with pytest.raises(ValueError, match="consumer failed"):
            client.request_stream(
                "completion",
                {"stream": True},
                timeout=1,
                on_chunk=fail_on_first_chunk,
            )
        assert calls == ["first"]
        assert client.request("status", timeout=1) == {"status": "awake"}
    finally:
        client.close()
        thread.join(timeout=1)
    assert not errors


def _valid_cuda_diagnostic(phase="mtmd_encode"):
    return {
        "schema_version": 1,
        "phase": phase,
        "monotonic_ns": 123456789,
        "timestamp_unix_ns": 1730000000000000000,
        "cuda_free_bytes": 700 * 1024 * 1024,
        "cuda_total_bytes": 4096 * 1024 * 1024,
        "device_pci_bus_id": "0000:01:00.0",
        "pid": 4321,
    }


def test_worker_ipc_routes_typed_diagnostics_to_matching_request():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    errors = []
    release_worker = threading.Event()

    def worker():
        try:
            send_frame(worker_socket, ready_message())
            request = receive_frame(worker_socket)
            for phase in ("request_start", "mtmd_encode", "output_decode_batch", "request_end"):
                send_frame(worker_socket, {
                    "version": PROTOCOL_VERSION,
                    "id": request["id"],
                    "event": "diagnostic",
                    "data": _valid_cuda_diagnostic(phase),
                })
            send_frame(worker_socket, {
                "version": PROTOCOL_VERSION,
                "id": request["id"],
                "ok": True,
                "result": {"streamed": True},
            })
            # Keep the transport alive until the client-side assertions have
            # observed the completed request. Closing immediately races the
            # reader thread's EOF handling against the readiness assertion.
            release_worker.wait(timeout=2)
        except Exception as exc:
            errors.append(exc)
        finally:
            worker_socket.close()

    thread = threading.Thread(target=worker)
    thread.start()
    chunks = []
    diagnostics = []
    try:
        client.wait_ready(timeout=1)
        result = client.request_stream(
            "completion",
            {"stream": True},
            timeout=1,
            on_chunk=chunks.append,
            on_diagnostic=diagnostics.append,
            request_tag=81,
        )
        assert result == {"streamed": True}
        assert chunks == []
        assert [sample["phase"] for sample in diagnostics] == [
            "request_start", "mtmd_encode", "output_decode_batch", "request_end",
        ]
        assert all(sample["pid"] == 4321 for sample in diagnostics)
        assert client.is_ready and not client.is_closed
    finally:
        client.close()
        release_worker.set()
        thread.join(timeout=1)
    assert not errors


def test_worker_ipc_rejects_diagnostic_event_without_explicit_consumer():
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)

    def worker():
        send_frame(worker_socket, ready_message())
        request = receive_frame(worker_socket)
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": request["id"],
            "event": "diagnostic",
            "data": _valid_cuda_diagnostic(),
        })

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        client.wait_ready(timeout=1)
        with pytest.raises(WorkerIPCProtocolError, match="without a diagnostic consumer"):
            client.request_stream(
                "completion", {"stream": True}, timeout=1, on_chunk=lambda _: None
            )
        assert client.is_closed
    finally:
        client.close()
        worker_socket.close()
        thread.join(timeout=1)


@pytest.mark.parametrize("mutate", [
    lambda sample: sample.update(schema_version=2),
    lambda sample: sample.update(schema_version=True),
    lambda sample: sample.update(phase=[]),
    lambda sample: sample.update(cuda_free_bytes=True),
    lambda sample: sample.update(cuda_free_bytes=5 * 1024 * 1024 * 1024),
    lambda sample: sample.update(device_pci_bus_id="not-a-pci-id"),
    lambda sample: sample.update(device_pci_bus_id="zzzz:01:00.0"),
    lambda sample: sample.update(device_pci_bus_id="0000:01:00.x"),
    lambda sample: sample.update(device_pci_bus_id="0000:01:00.0-extra"),
    lambda sample: sample.update(extra="unexpected"),
])
def test_worker_ipc_rejects_malformed_cuda_diagnostic_events(mutate):
    client_socket, worker_socket = socket.socketpair()
    client = WorkerIPCClient(client_socket)
    sample = _valid_cuda_diagnostic()
    mutate(sample)

    def worker():
        send_frame(worker_socket, ready_message())
        request = receive_frame(worker_socket)
        send_frame(worker_socket, {
            "version": PROTOCOL_VERSION,
            "id": request["id"],
            "event": "diagnostic",
            "data": sample,
        })

    thread = threading.Thread(target=worker)
    thread.start()
    try:
        client.wait_ready(timeout=1)
        with pytest.raises(WorkerIPCProtocolError, match="diagnostic"):
            client.request_stream(
                "completion", {"stream": True}, timeout=1,
                on_chunk=lambda _: None, on_diagnostic=lambda _: None,
            )
        assert client.is_closed
    finally:
        client.close()
        worker_socket.close()
        thread.join(timeout=1)
