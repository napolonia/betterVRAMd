"""Subprocess-level integration checks for worker IPC cancellation and teardown."""

import json
import struct
import subprocess
import sys
import threading
import time
from unittest.mock import Mock

import pytest
from types import SimpleNamespace

from vramd.core.config import VRAMdConfig
from vramd.inference.llama_cpp import LlamaCppBackend
from vramd.worker.ipc import WorkerIPCRemoteError
from vramd.worker.process import WorkerProcess
import vramd.worker.process as worker_process_module


_FAKE_WORKER = r"""
import json
import os
import socket
import struct

def receive_exact(channel, size):
    chunks = []
    remaining = size
    while remaining:
        chunk = channel.recv(remaining)
        if not chunk:
            raise EOFError("channel closed")
        chunks.append(chunk)
        remaining -= len(chunk)
    return b"".join(chunks)

def receive_frame(channel):
    size = struct.unpack("!I", receive_exact(channel, 4))[0]
    return json.loads(receive_exact(channel, size).decode("utf-8"))

def send_frame(channel, message):
    payload = json.dumps(message, separators=(",", ":")).encode("utf-8")
    channel.sendall(struct.pack("!I", len(payload)) + payload)

control = socket.socket(fileno=int(os.environ["VRAMD_CONTROL_FD"]))
cancel = socket.socket(fileno=int(os.environ["VRAMD_CANCEL_FD"]))
send_frame(control, {"version": 1, "type": "ready", "status": "awake"})

completion = receive_frame(control)
cancelled_id = struct.unpack("!Q", receive_exact(cancel, 8))[0]
assert cancelled_id == completion["id"]
send_frame(control, {
    "version": 1,
    "id": completion["id"],
    "ok": False,
    "error": {"code": "cancelled", "message": "cancelled by test"},
})

shutdown = receive_frame(control)
assert shutdown["command"] == "shutdown"
send_frame(control, {
    "version": 1,
    "id": shutdown["id"],
    "ok": True,
    "result": {"status": "stopping"},
})
control.close()
cancel.close()
"""



def test_worker_context_summary_passes_parent_request_tag_to_backend():
    worker = WorkerProcess(VRAMdConfig())
    backend = SimpleNamespace(generate_summary=Mock(return_value="summary"))
    worker._backend = backend
    messages = [{"role": "user", "content": "source"}]

    result = worker._generate_context_summary(
        messages,
        context_capacity=4096,
        max_input_tokens=3500,
        max_tokens=512,
        request_tag=901,
    )

    assert result == "summary"
    backend.generate_summary.assert_called_once_with(
        messages,
        context_capacity=4096,
        max_input_tokens=3500,
        max_tokens=512,
        request_tag=901,
        on_progress=None,
    )


def test_tool_result_summary_uses_dedicated_ipc_when_strategy4_is_enabled():
    config = VRAMdConfig(
        context_management_mode="managed",
        context_message_summaries_enabled=True,
        context_summary_strategy4_enabled=True,
    )
    worker = WorkerProcess(config, context_database_provider=lambda: object())
    backend = SimpleNamespace(
        generate_summary_message=Mock(return_value="dedicated summary"),
        generate_summary=Mock(return_value="chat summary"),
    )
    worker._backend = backend

    result = worker._generate_tool_result_summary(
        [{"role": "user", "content": "summary prompt"}],
        source_material='{"tool_name":"lookup","result_content":{"ready":true}}',
        context_capacity=4096,
        max_input_tokens=3500,
        max_tokens=512,
        request_tag=902,
    )

    assert result == "dedicated summary"
    backend.generate_summary_message.assert_called_once_with(
        '{"tool_name":"lookup","result_content":{"ready":true}}',
        role="user",
        request_tag=902,
        on_progress=None,
    )
    backend.generate_summary.assert_not_called()


def test_tool_result_summary_uses_normal_chat_ipc_when_strategy4_is_disabled():
    config = VRAMdConfig(context_summary_strategy4_enabled=False)
    worker = WorkerProcess(config)
    backend = SimpleNamespace(
        generate_summary_message=Mock(),
        generate_summary=Mock(return_value="chat summary"),
    )
    worker._backend = backend
    messages = [{"role": "user", "content": "summary prompt"}]

    result = worker._generate_tool_result_summary(
        messages,
        source_material='{"tool_name":"lookup","result_content":{"ready":true}}',
        context_capacity=4096,
        max_input_tokens=3500,
        max_tokens=512,
        request_tag=903,
    )

    assert result == "chat summary"
    backend.generate_summary.assert_called_once_with(
        messages,
        context_capacity=4096,
        max_input_tokens=3500,
        max_tokens=512,
        request_tag=903,
        on_progress=None,
    )
    backend.generate_summary_message.assert_not_called()


@pytest.mark.parametrize("file_logging", [False, True])
def test_worker_subprocess_receives_cancel_and_is_reaped(monkeypatch, tmp_path, file_logging):
    """Cancellation crosses the real FD channel before process teardown."""
    launched = []
    real_popen = worker_process_module.subprocess.Popen

    def capture_popen(command, *args, **kwargs):
        launched.append((command, kwargs))
        return real_popen(command, *args, **kwargs)

    monkeypatch.setattr(worker_process_module.subprocess, "Popen", capture_popen)
    monkeypatch.setattr(
        LlamaCppBackend,
        "build_command",
        lambda self, **_kwargs: [sys.executable, "-c", _FAKE_WORKER],
    )
    config = VRAMdConfig(
        worker_startup_timeout_seconds=2,
        shutdown_timeout_seconds=2,
        force_termination=False,
        context_management_mode="managed",
        debug=True,
        logging_enabled=True,
        console_logging=True,
        file_logging=file_logging,
        log_directory=tmp_path / "logs",
    )
    worker = WorkerProcess(config)
    backend = worker.start(tmp_path / "fake-model.gguf", gpu_layers=0)
    process = worker.process
    assert process is not None
    assert process.poll() is None
    assert "--verbose" in launched[0][0]
    if file_logging:
        assert launched[0][1]["stdout"].name == str(
            tmp_path / "logs" / "llama-server.log"
        )
        log_content = (
            tmp_path / "logs" / "llama-server.log"
        ).read_text(encoding="utf-8")
        assert "llama.cpp worker launch" in log_content
    else:
        assert launched[0][1]["stdout"] is None
    assert launched[0][1]["stderr"] == subprocess.STDOUT

    failures = []

    def issue_completion():
        try:
            backend.ipc_client.request(
                "completion",
                {"prompt": "interrupt me"},
                timeout=3,
                request_tag=77,
            )
        except WorkerIPCRemoteError as exc:
            failures.append(exc)
        except Exception as exc:
            failures.append(exc)

    request_thread = threading.Thread(target=issue_completion)
    request_thread.start()
    try:
        deadline = time.monotonic() + 2
        while not backend.ipc_client.active_request_ids and time.monotonic() < deadline:
            time.sleep(0.005)
        assert backend.ipc_client.active_request_ids
        assert backend.cancel_active(77) is True

        request_thread.join(timeout=3)
        assert not request_thread.is_alive()
        assert len(failures) == 1
        assert isinstance(failures[0], WorkerIPCRemoteError)
        assert failures[0].code == "cancelled"

        session_store = worker._context_session_store
        assert session_store is not None
        session_store._sessions["cancelled-turn"] = {
            "turn_id": "cancelled-turn",
            "active_tool_result_sources": {"call-1": {"message": {"content": "original"}}},
            "active_tool_summary_attempted_call_ids": ["call-1"],
        }
        worker.stop()
        assert session_store.active_turn_ids == ()
        assert process.poll() == 0
        assert worker.process is None
        assert worker.backend is None
        assert worker.model_state == "unloaded"
    finally:
        if worker.process is not None:
            worker.stop()
        request_thread.join(timeout=1)




def test_worker_context_event_uses_trusted_per_tool_summary_preferences():
    worker = WorkerProcess(VRAMdConfig(context_management_mode="managed"))
    captured = []
    worker._context_session_store = SimpleNamespace(
        handle_event=lambda request_id, event: captured.append((request_id, event)) or event
    )
    worker._active_tool_summary_preferences[("turn-1", "call-enabled")] = True
    worker._active_tool_summary_preferences[("turn-1", "call-disabled")] = False

    event = {
        "type": "context_prepare",
        "turn_id": "turn-1",
        "active_tool_results": [
            {"tool_call_id": "call-enabled", "status": "completed", "summary_enabled": False},
            {"tool_call_id": "call-disabled", "status": "completed", "summary_enabled": True},
            {"tool_call_id": "call-unknown", "status": "completed", "summary_enabled": True},
        ],
    }
    result = worker._handle_managed_context_event(91, event)

    assert result["active_tool_results"] == [
        {"tool_call_id": "call-enabled", "status": "completed", "summary_enabled": True},
        {"tool_call_id": "call-disabled", "status": "completed", "summary_enabled": False},
        {"tool_call_id": "call-unknown", "status": "completed", "summary_enabled": False},
    ]
    assert event["active_tool_results"][0]["summary_enabled"] is False
    assert captured[0][0] == 91


def test_worker_tool_result_keeps_summary_preference_out_of_native_payload():
    worker = WorkerProcess(VRAMdConfig())
    backend = SimpleNamespace(
        is_ready=lambda: True,
        submit_tool_result=Mock(return_value={"accepted": True}),
    )
    worker._process = SimpleNamespace(poll=lambda: None)
    worker._backend = backend

    result = worker.submit_tool_result({
        "turn_id": "turn-1",
        "tool_call_id": "call-1",
        "status": "completed",
        "content": '{"value":1}',
        "summary_enabled": True,
    })

    assert result == {"accepted": True}
    backend.submit_tool_result.assert_called_once_with({
        "turn_id": "turn-1",
        "tool_call_id": "call-1",
        "status": "completed",
        "content": '{"value":1}',
    })
    assert worker._active_tool_summary_preferences[("turn-1", "call-1")] is True


def test_worker_readiness_requires_live_process_awake_state_and_ready_backend():
    config = VRAMdConfig()
    worker = WorkerProcess(config)
    worker._process = SimpleNamespace(poll=lambda: None)
    worker._backend = SimpleNamespace(is_ready=lambda: True)
    worker._model_state = "awake"

    assert worker.is_ready_for_inference() is True

    worker._model_state = "sleeping"
    assert worker.is_ready_for_inference() is False

    worker._model_state = "awake"
    worker._backend = SimpleNamespace(is_ready=lambda: False)
    assert worker.is_ready_for_inference() is False

    worker._backend = SimpleNamespace(is_ready=lambda: True)
    worker._quarantined = True
    assert worker.is_ready_for_inference() is False


def test_worker_readiness_rejects_exited_process_even_with_ready_backend():
    config = VRAMdConfig()
    worker = WorkerProcess(config)
    worker._process = SimpleNamespace(poll=lambda: 17)
    worker._backend = SimpleNamespace(is_ready=lambda: True)
    worker._model_state = "awake"

    assert worker.is_ready_for_inference() is False


@pytest.mark.parametrize("dispatch_error", [None, RuntimeError("cancelled by test")])
def test_logical_turn_cleanup_discards_transient_context_state(dispatch_error):
    """Successful and cancelled/failed logical turns release active summary sources."""
    config = VRAMdConfig(context_management_mode="managed")
    worker = WorkerProcess(config)
    turn_id = "turn-cleanup"
    store = worker._context_session_store
    assert store is not None
    worker._active_tool_summary_preferences[(turn_id, "call-1")] = True
    store._sessions[turn_id] = {
        "turn_id": turn_id,
        "policy": {
            "history_retention": "maximum",
            "safety_margin_percent": 5.0,
            "protected_recent_turns": 0,
        },
        "active_tool_result_sources": {
            "call-1": {
                "message": {"role": "tool", "tool_call_id": "call-1", "content": "original"},
                "provenance": {"origin": "native_tool_result", "status": "completed"},
                "tool_name": "lookup",
            }
        },
        "active_tool_summary_attempted_call_ids": ["call-1"],
        "active_tool_summary_attempted_stage_keys": ["1:call-1"],
    }

    def dispatch(*_args, **_kwargs):
        if dispatch_error is not None:
            raise dispatch_error
        return {"status": "completed"}

    worker._process = SimpleNamespace(poll=lambda: None)
    worker._backend = SimpleNamespace(is_ready=lambda: True, run_model_turn=dispatch)
    worker._model_state = "awake"
    worker._context_event_executor = SimpleNamespace(
        is_running=True,
        enqueue=lambda _event: None,
    )

    if dispatch_error is None:
        result = worker.run_model_turn({"turn_id": turn_id})
        assert result["status"] == "completed"
    else:
        with pytest.raises(RuntimeError, match="cancelled by test"):
            worker.run_model_turn({"turn_id": turn_id})

    assert store.get_session(turn_id) is None
    assert turn_id not in store.active_turn_ids
    assert (turn_id, "call-1") not in worker._active_tool_summary_preferences
