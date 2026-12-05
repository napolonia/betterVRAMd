"""Mock-only tests for retained SLEEP 2.0 / WAKE orchestration."""

from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vramd.core.lifecycle import LifecycleController


@pytest.fixture
def controller():
    """Build a lifecycle controller shell without starting a worker."""
    instance = LifecycleController.__new__(LifecycleController)
    instance._lock = RLock()
    instance.registry = Mock()
    instance.registry.get.return_value = object()
    instance.cache = Mock()
    instance.metadata_inspector = Mock()
    instance.layer_selector = Mock()
    instance.config = SimpleNamespace(gpu_offload="auto")
    instance.worker = Mock()
    instance.worker.is_running = True
    instance.worker.is_quarantined = False
    instance.worker.backend = object()
    instance.worker.is_asleep = True
    instance._active_model = "example"
    instance._active_gpu_layers = 4
    instance._active_gpu_policy = "auto"
    instance.inspect_model = Mock(return_value={"metadata": {}})
    return instance


def test_prepare_same_retained_model_wakes_worker_without_reload(controller):
    controller.shutdown = Mock()
    controller._load_with_recovery = Mock()
    estimate = SimpleNamespace(estimated_vram_mb=500)
    controller.layer_selector.estimator.estimate.return_value = estimate
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    backend = controller.prepare_model_for_inference(
        "example", budget, gpu="auto"
    )

    assert backend is controller.worker.backend
    controller.worker.wake_model.assert_called_once_with()
    controller.shutdown.assert_not_called()
    controller._load_with_recovery.assert_not_called()


def test_failed_retained_wake_falls_back_to_full_reload(controller):
    estimate = SimpleNamespace(estimated_vram_mb=500)
    controller.layer_selector.estimator.estimate.return_value = estimate
    controller.worker.wake_model.side_effect = RuntimeError("wake failed")
    controller.shutdown = Mock()
    recovered_backend = object()
    controller._load_with_recovery = Mock(return_value=recovered_backend)
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    backend = controller.prepare_model_for_inference(
        "example", budget, gpu="auto"
    )

    assert backend is recovered_backend
    controller.shutdown.assert_called_once_with()
    controller._load_with_recovery.assert_called_once_with(
        name="example", budget=budget, gpu="auto"
    )


def test_sleep_failure_shuts_down_retained_worker(controller, caplog):
    controller.worker.sleep_model.side_effect = RuntimeError("sleep failed")
    controller.shutdown = Mock()

    result = controller.sleep_model("example")

    assert result is False
    controller.worker.sleep_model.assert_called_once_with()
    controller.shutdown.assert_called_once_with()
    assert "Retained sleep failed for model example" in caplog.text
    assert "sleep failed" in caplog.text


def test_sleep_success_retains_worker(controller):
    controller.shutdown = Mock()

    result = controller.sleep_model("example")

    assert result is True
    controller.worker.sleep_model.assert_called_once_with()
    controller.shutdown.assert_not_called()


@pytest.fixture
def worker():
    """Create a running worker shell without spawning a subprocess."""
    from vramd.worker.process import WorkerProcess

    instance = WorkerProcess.__new__(WorkerProcess)
    instance.config = None
    instance._process = Mock()
    instance._process.poll.return_value = None
    instance._backend = Mock()
    instance._port = 8080
    instance._model_state = "awake"
    instance._quarantined = False
    return instance


def test_worker_sleep_transitions_to_sleeping_without_stopping_process(worker):
    process = worker.process

    worker.sleep_model()

    assert worker.model_state == "sleeping"
    assert worker.is_asleep is True
    assert worker.process is process
    worker.backend.sleep_model.assert_called_once_with()


def test_worker_sleep_failure_quarantines_worker(worker):
    from vramd.worker.process import WorkerProcessError

    worker.backend.sleep_model.side_effect = RuntimeError("sleep failed")

    with pytest.raises(WorkerProcessError, match="quarantined"):
        worker.sleep_model()

    assert worker.model_state == "failed"
    assert worker.is_quarantined is True


def test_worker_wake_transitions_to_awake_without_restarting_process(worker):
    worker._model_state = "sleeping"
    process = worker.process

    worker.wake_model()

    assert worker.model_state == "awake"
    assert worker.is_asleep is False
    assert worker.process is process
    worker.backend.wake_model.assert_called_once_with()


def test_worker_wake_failure_quarantines_worker(worker):
    from vramd.worker.process import WorkerProcessError

    worker._model_state = "sleeping"
    worker.backend.wake_model.side_effect = RuntimeError("wake failed")

    with pytest.raises(WorkerProcessError, match="quarantined"):
        worker.wake_model()

    assert worker.model_state == "failed"
    assert worker.is_quarantined is True


def test_server_command_disables_native_idle_sleep_timer(tmp_path):
    from vramd.inference.llama_cpp import LlamaCppBackend

    executable = tmp_path / "llama-server"
    executable.write_text("#!/bin/sh\\n")
    executable.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock")

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.config = SimpleNamespace(
        llama_server=str(executable),
        context_size=2048,
        threads=2,
        server_max_parallel_requests=1,
    )
    backend.host = "127.0.0.1"
    backend.port = 8080
    backend.api_key_file = None

    command = backend.build_command(model, gpu_layers=4, port=8080)

    timer_index = command.index("--sleep-idle-seconds")
    assert command[timer_index + 1] == "-1"


@pytest.mark.parametrize(
    ("method_name", "endpoint", "expected_state"),
    [
        ("sleep_model", "/internal/sleep", "sleeping"),
        ("wake_model", "/internal/wake", "awake"),
    ],
)
def test_backend_lifecycle_endpoint_contract(
    method_name, endpoint, expected_state
):
    from unittest.mock import MagicMock, patch

    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.base_url = "http://127.0.0.1:8080"
    backend.request_timeout = 5
    backend.api_key = "test-key"

    response = Mock()
    response.status = 200
    response.read.return_value = (
        ('{"status":"' + expected_state + '"}').encode("utf-8")
    )
    response_context = MagicMock()
    response_context.__enter__.return_value = response
    response_context.__exit__.return_value = False

    with patch(
        "vramd.inference.llama_cpp.urlopen",
        return_value=response_context,
    ) as open_url:
        getattr(backend, method_name)()

    request = open_url.call_args.args[0]
    assert request.full_url == backend.base_url + endpoint
    assert request.method == "POST"
    assert request.get_header("Authorization") == "Bearer test-key"
    open_url.assert_called_once_with(request, timeout=5)


def test_backend_lifecycle_rejects_unexpected_server_state():
    from unittest.mock import MagicMock, patch

    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.base_url = "http://127.0.0.1:8080"
    backend.request_timeout = 5
    backend.api_key = None

    response = Mock()
    response.status = 200
    response.read.return_value = b'{"status":"awake"}'
    response_context = MagicMock()
    response_context.__enter__.return_value = response
    response_context.__exit__.return_value = False

    with patch(
        "vramd.inference.llama_cpp.urlopen",
        return_value=response_context,
    ):
        with pytest.raises(BackendUnavailableError, match="unexpected lifecycle response"):
            backend.sleep_model()


def test_worker_stop_keeps_state_when_process_group_does_not_exit(
    worker, monkeypatch
):
    from vramd.worker.process import WorkerProcess, WorkerShutdownError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    process = worker.process
    monkeypatch.setattr(WorkerProcess, "_send_signal", staticmethod(Mock()))
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: False),
    )

    with pytest.raises(WorkerShutdownError, match="process remains tracked"):
        worker.stop()

    assert worker.process is process
    assert worker.backend is not None
    assert worker.port == 8080
    assert worker.model_state == "awake"


def test_worker_stop_clears_state_only_after_process_group_exit(
    worker, monkeypatch
):
    from vramd.worker.process import WorkerProcess

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    process = worker.process
    monkeypatch.setattr(WorkerProcess, "_send_signal", staticmethod(Mock()))
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: True),
    )

    worker.stop()

    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is None
    assert worker.backend is None
    assert worker.port is None
    assert worker.model_state == "unloaded"


@pytest.mark.parametrize(
    ("failure", "message"),
    [
        ("http", "HTTP 503"),
        ("timeout", "timed out"),
    ],
)
def test_backend_lifecycle_reports_http_and_timeout_failures(failure, message):
    import io
    import socket
    from urllib.error import HTTPError
    from unittest.mock import patch

    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.base_url = "http://127.0.0.1:8080"
    backend.request_timeout = 5
    backend.api_key = None

    error = (
        HTTPError(backend.base_url + "/internal/sleep", 503, "unavailable", None, io.BytesIO(b""))
        if failure == "http"
        else socket.timeout("timed out")
    )

    with patch("vramd.inference.llama_cpp.urlopen", side_effect=error):
        with pytest.raises(BackendUnavailableError, match=message):
            backend.sleep_model()



def test_backend_lifecycle_reports_connection_errors():
    from urllib.error import URLError
    from unittest.mock import patch

    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.base_url = "http://127.0.0.1:8080"
    backend.request_timeout = 5
    backend.api_key = None

    with patch(
        "vramd.inference.llama_cpp.urlopen",
        side_effect=URLError("connection refused"),
    ):
        with pytest.raises(
            BackendUnavailableError,
            match="Could not communicate with llama-server",
        ):
            backend.wake_model()



def test_worker_start_captures_server_output_in_configured_log(
    tmp_path, monkeypatch
):
    import subprocess
    from types import SimpleNamespace
    from unittest.mock import Mock

    from vramd.worker.process import WorkerProcess

    config = SimpleNamespace(
        server_host="127.0.0.1",
        server_dynamic_port=False,
        server_port=8080,
        log_directory=tmp_path,
        logging_enabled=True,
        file_logging=True,
        max_ram_mb=4096,
        memory_reserve_mb=2048,
        max_vram_mb=1800,
        minimum_free_vram_mb=512,
    )
    backend = Mock()
    backend.build_command.return_value = ["llama-server"]
    process = SimpleNamespace(pid=12345, poll=lambda: None)
    popen = Mock(return_value=process)

    monkeypatch.setattr(
        "vramd.worker.process.LlamaCppBackend",
        lambda config, port: backend,
    )
    monkeypatch.setattr(
        "vramd.worker.process.subprocess.Popen",
        popen,
    )
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_until_ready",
        lambda self: None,
    )

    worker = WorkerProcess(config)
    worker.start(tmp_path / "model.gguf", gpu_layers=1)

    popen_kwargs = popen.call_args.kwargs
    log_path = tmp_path / "llama-server.log"

    assert popen_kwargs["stdout"].name == str(log_path)
    assert popen_kwargs["stdout"].closed
    assert popen_kwargs["stderr"] == subprocess.STDOUT
    assert "llama-server launch" in log_path.read_text()


def test_explicit_lifecycle_load_uses_shared_prepare_path(controller):
    controller.prepare_model_for_inference = Mock(return_value="backend")
    budget = object()

    result = controller.load_model("example", budget, gpu="auto")

    assert result == "backend"
    controller.registry.get.assert_called_once_with("example")
    controller.prepare_model_for_inference.assert_called_once_with(
        name="example",
        budget=budget,
        gpu="auto",
        force=False,
    )


def test_definite_projector_mismatch_requires_force(controller):
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=Path("/tmp/projector.gguf")
    )
    controller.inspect_model.return_value = {
        "mmproj_compatibility": "definite_mismatch",
        "mmproj_compatibility_reasons": ["projection dimensions differ"],
    }
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    with pytest.raises(RuntimeError, match="Use --force"):
        controller.prepare_model_for_inference("example", budget, gpu="auto")

    controller.worker.wake_model.assert_not_called()
    controller.layer_selector.estimator.estimate.assert_not_called()


def test_force_bypasses_projector_mismatch_but_still_checks_vram(controller):
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=Path("/tmp/projector.gguf")
    )
    controller.inspect_model.return_value = {
        "mmproj_compatibility": "definite_mismatch",
        "mmproj_compatibility_reasons": ["projection dimensions differ"],
    }
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=999
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=False)
    )
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    with pytest.raises(RuntimeError, match="not feasible"):
        controller.prepare_model_for_inference(
            "example", budget, gpu="auto", force=True
        )

    controller.select_model_configuration.assert_called_once_with(
        name="example", budget=budget, gpu="auto"
    )
    controller.worker.wake_model.assert_not_called()


def test_forced_backend_rejection_is_reported_as_projector_load_failure(
    controller,
):
    controller._active_model = None
    controller.worker.is_running = False
    controller.worker.backend = None
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=Path("/tmp/projector.gguf")
    )
    controller.inspect_model.return_value = {
        "mmproj_compatibility": "definite_mismatch",
        "mmproj_compatibility_reasons": ["projection dimensions differ"],
    }
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=1)
    )
    controller.cache.list_cached.return_value = []
    controller._has_tracked_worker = Mock(return_value=False)
    controller._load_with_recovery = Mock(
        side_effect=RuntimeError("llama-server rejected projector")
    )

    with pytest.raises(RuntimeError, match="llama.cpp could not load"):
        controller.prepare_model_for_inference(
            "example",
            SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700),
            gpu="auto",
            force=True,
        )


def test_mmproj_http_409_refusal_quarantines_and_fully_unloads_worker(
    worker
):
    import io
    from threading import RLock
    from urllib.error import HTTPError
    from unittest.mock import Mock, patch

    from vramd.core.lifecycle import LifecycleController
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.base_url = "http://127.0.0.1:8080"
    backend.request_timeout = 5
    backend.api_key = None
    worker._backend = backend

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle._active_model = "vision-model"
    lifecycle.worker = worker
    lifecycle.shutdown = Mock()

    refusal = HTTPError(
        backend.base_url + "/internal/sleep",
        409,
        "Conflict",
        None,
        io.BytesIO(
            b'{"error":{"code":409,"message":"model sleep is unavailable; unload the worker"}}'
        ),
    )
    with patch("vramd.inference.llama_cpp.urlopen", side_effect=refusal):
        assert lifecycle.sleep_model("vision-model") is False

    assert worker.is_quarantined is True
    assert worker.model_state == "failed"
    lifecycle.shutdown.assert_called_once_with()


def test_mmproj_cpu_only_worker_command_disables_projector_gpu_offload(tmp_path):
    from vramd.inference.llama_cpp import LlamaCppBackend

    executable = tmp_path / "llama-server"
    executable.write_text("#!/bin/sh\n")
    executable.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock")
    mmproj = tmp_path / "mmproj-model.gguf"
    mmproj.write_bytes(b"mock projector")

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.config = SimpleNamespace(
        llama_server=str(executable),
        context_size=2048,
        threads=2,
        server_max_parallel_requests=1,
    )
    backend.host = "127.0.0.1"
    backend.port = 8080
    backend.api_key_file = None

    cpu_command = backend.build_command(
        model, gpu_layers=0, port=8080, mmproj_path=mmproj
    )
    gpu_command = backend.build_command(
        model, gpu_layers=1, port=8080, mmproj_path=mmproj
    )

    assert "--no-mmproj-offload" in cpu_command
    assert "--no-mmproj-offload" not in gpu_command


def test_model_configuration_includes_mmproj_file_size_in_estimate(
    controller, tmp_path
):
    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector weights")
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    estimate = object()
    controller.layer_selector.select.return_value = estimate
    budget = object()

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is estimate
    passed_metadata = controller.layer_selector.select.call_args.kwargs[
        "metadata"
    ]
    assert passed_metadata["auxiliary_weight_bytes"] == projector.stat().st_size
    assert "auxiliary_weight_bytes" not in controller.inspect_model.return_value


def test_model_configuration_fails_closed_when_registered_mmproj_is_missing(
    controller, tmp_path
):
    missing_projector = tmp_path / "missing-mmproj.gguf"
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=missing_projector
    )
    controller.inspect_model.return_value = {"metadata": {}}

    with pytest.raises(FileNotFoundError, match="projector not found"):
        controller.select_model_configuration("vision-model", object())

    controller.layer_selector.select.assert_not_called()



def test_worker_stop_escalates_to_sigkill_and_clears_after_group_exit(
    worker, monkeypatch
):
    import signal
    from unittest.mock import call

    from vramd.worker.process import WorkerProcess

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=True,
    )
    process = worker.process
    send_signal = Mock()
    wait_results = iter((False, True))
    monkeypatch.setattr(
        WorkerProcess, "_send_signal", staticmethod(send_signal)
    )
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: next(wait_results)),
    )

    worker.stop()

    assert send_signal.call_args_list == [
        call(process, signal.SIGTERM),
        call(process, signal.SIGKILL),
    ]
    assert worker.process is None
    assert worker.backend is None
    assert worker.port is None
    assert worker.model_state == "unloaded"
    process.wait.assert_called_once_with(timeout=0)


def test_worker_stop_retains_state_when_sigkill_cannot_clear_group(
    worker, monkeypatch
):
    import signal
    from unittest.mock import call

    from vramd.worker.process import WorkerProcess, WorkerShutdownError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=True,
    )
    process = worker.process
    send_signal = Mock()
    wait_results = iter((False, False))
    monkeypatch.setattr(
        WorkerProcess, "_send_signal", staticmethod(send_signal)
    )
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: next(wait_results)),
    )

    with pytest.raises(WorkerShutdownError, match="process remains tracked"):
        worker.stop()

    assert send_signal.call_args_list == [
        call(process, signal.SIGTERM),
        call(process, signal.SIGKILL),
    ]
    assert worker.process is process
    assert worker.backend is not None
    assert worker.port == 8080
    assert worker.model_state == "awake"
    process.wait.assert_not_called()


def test_process_group_diagnostics_report_d_state_and_wait_channel(
    tmp_path, monkeypatch
):
    from vramd.worker import process as worker_process_module
    from vramd.worker.process import WorkerProcess

    proc_root = tmp_path / "proc"
    proc_root.mkdir()
    member = proc_root / "4242"
    member.mkdir()
    # Linux /proc/PID/stat: state, ppid, pgrp follow the comm field.
    (member / "stat").write_text(
        "4242 (llama-server) D 1 4242 4242 0 0 0"
    )
    (member / "wchan").write_text("dxgvmb_send_sync_msg")

    unrelated = proc_root / "4343"
    unrelated.mkdir()
    (unrelated / "stat").write_text(
        "4343 (python) S 1 4343 4343 0 0 0"
    )
    (unrelated / "wchan").write_text("ep_poll")

    monkeypatch.setattr(worker_process_module, "PROC_ROOT", proc_root)

    detail = WorkerProcess._describe_process_group(4242)

    assert "pid=4242" in detail
    assert "comm=llama-server" in detail
    assert "state=D" in detail
    assert "wchan=dxgvmb_send_sync_msg" in detail
    assert "4343" not in detail


def test_process_group_diagnostics_handle_unavailable_procfs(
    tmp_path, monkeypatch
):
    from vramd.worker import process as worker_process_module
    from vramd.worker.process import WorkerProcess

    missing_proc_root = tmp_path / "missing-proc"
    monkeypatch.setattr(
        worker_process_module, "PROC_ROOT", missing_proc_root
    )

    detail = WorkerProcess._describe_process_group(4242)

    assert "diagnostics unavailable" in detail



def test_worker_stop_failure_includes_process_group_diagnostics(
    worker, monkeypatch
):
    from vramd.worker.process import WorkerProcess, WorkerShutdownError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    process = worker.process
    monkeypatch.setattr(
        WorkerProcess, "_send_signal", staticmethod(Mock())
    )
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: False),
    )
    monkeypatch.setattr(
        WorkerProcess,
        "_shutdown_failure_detail",
        staticmethod(
            lambda proc: (
                f"PID/PGID {proc.pid}; process-group members: "
                "pid=4242,comm=llama-server,state=D,"
                "wchan=dxgvmb_send_sync_msg"
            )
        ),
    )
    process.pid = 4242

    with pytest.raises(WorkerShutdownError) as error:
        worker.stop()

    message = str(error.value)
    assert "PID/PGID 4242" in message
    assert "comm=llama-server" in message
    assert "state=D" in message
    assert "wchan=dxgvmb_send_sync_msg" in message
    assert worker.process is process
    assert worker.backend is not None
    assert worker.port == 8080


def _startup_failure_worker_config():
    """Return the minimal worker configuration used by startup mocks."""
    from pathlib import Path
    from types import SimpleNamespace

    return SimpleNamespace(
        server_host="127.0.0.1",
        server_dynamic_port=False,
        server_port=8080,
        logging_enabled=False,
        file_logging=False,
        log_directory=Path("."),
        max_ram_mb=4096,
        memory_reserve_mb=512,
        max_vram_mb=1800,
        minimum_free_vram_mb=512,
        shutdown_timeout_seconds=0.1,
    )


def test_worker_start_clears_state_after_failed_readiness_cleanup(
    tmp_path, monkeypatch
):
    """A failed startup leaves no mapping when its process group exits."""
    from unittest.mock import Mock

    from vramd.worker.process import WorkerProcess, WorkerStartupError

    config = _startup_failure_worker_config()
    backend = Mock()
    backend.build_command.return_value = ["llama-server"]
    process = Mock()
    process.pid = 12345
    process.poll.return_value = None
    popen = Mock(return_value=process)

    monkeypatch.setattr(
        "vramd.worker.process.LlamaCppBackend",
        lambda config, port: backend,
    )
    monkeypatch.setattr("vramd.worker.process.subprocess.Popen", popen)

    def fail_readiness(self):
        raise WorkerStartupError("readiness check failed")

    monkeypatch.setattr(WorkerProcess, "_wait_until_ready", fail_readiness)
    send_signal = Mock()
    monkeypatch.setattr(
        WorkerProcess, "_send_signal", staticmethod(send_signal)
    )
    wait_for_group = Mock(return_value=True)
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: wait_for_group(proc, timeout)),
    )

    worker = WorkerProcess(config)
    with pytest.raises(WorkerStartupError, match="readiness check failed"):
        worker.start(tmp_path / "model.gguf", gpu_layers=1)

    send_signal.assert_called_once()
    wait_for_group.assert_called_once_with(
        process, config.shutdown_timeout_seconds
    )
    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is None
    assert worker.backend is None
    assert worker.port is None
    assert worker.model_state == "unloaded"
    assert worker.is_quarantined is False


def test_worker_start_retains_quarantined_state_when_failed_cleanup_times_out(
    tmp_path, monkeypatch
):
    """A startup cleanup timeout must retain every handle needed for recovery."""
    from unittest.mock import Mock

    from vramd.worker.process import WorkerProcess, WorkerStartupError

    config = _startup_failure_worker_config()
    backend = Mock()
    backend.build_command.return_value = ["llama-server"]
    process = Mock()
    process.pid = 12345
    process.poll.return_value = None

    monkeypatch.setattr(
        "vramd.worker.process.LlamaCppBackend",
        lambda config, port: backend,
    )
    monkeypatch.setattr(
        "vramd.worker.process.subprocess.Popen",
        Mock(return_value=process),
    )

    def fail_readiness(self):
        raise WorkerStartupError("readiness check failed")

    monkeypatch.setattr(WorkerProcess, "_wait_until_ready", fail_readiness)
    send_signal = Mock()
    monkeypatch.setattr(
        WorkerProcess, "_send_signal", staticmethod(send_signal)
    )
    wait_for_group = Mock(return_value=False)
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: wait_for_group(proc, timeout)),
    )
    monkeypatch.setattr(
        WorkerProcess,
        "_shutdown_failure_detail",
        staticmethod(lambda process: "PID/PGID 12345; mock process-group detail"),
    )

    worker = WorkerProcess(config)
    with pytest.raises(
        WorkerStartupError, match="startup failed and process cleanup also failed"
    ):
        worker.start(tmp_path / "model.gguf", gpu_layers=1)

    send_signal.assert_called_once()
    wait_for_group.assert_called_once_with(
        process, config.shutdown_timeout_seconds
    )
    process.wait.assert_not_called()
    assert worker.process is process
    assert worker.backend is backend
    assert worker.port == config.server_port
    assert worker.model_state == "failed"
    assert worker.is_quarantined is True


def test_lifecycle_shutdown_failure_preserves_active_mapping(controller):
    """A failed worker stop must not clear active identity or model mappings."""
    controller.worker.process = Mock()
    controller.worker.stop.side_effect = RuntimeError(
        "process group remains tracked"
    )
    controller._active_gpu_layers = 4
    controller._active_gpu_policy = "auto"

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.shutdown()

    assert controller._active_model == "example"
    assert controller._active_gpu_layers == 4
    assert controller._active_gpu_policy == "auto"
    controller.cache.clear.assert_not_called()


def test_worker_stop_retains_state_when_direct_child_cannot_be_reaped(
    worker, monkeypatch
):
    """Group disappearance alone is insufficient without direct-child reap."""
    import subprocess

    from vramd.worker.process import WorkerProcess, WorkerShutdownError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    process = worker.process
    process.wait.side_effect = subprocess.TimeoutExpired(
        cmd="llama-server", timeout=0
    )
    monkeypatch.setattr(
        WorkerProcess, "_send_signal", staticmethod(Mock())
    )
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: True),
    )

    with pytest.raises(
        WorkerShutdownError, match="Failed to completely stop llama-server"
    ):
        worker.stop()

    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is process
    assert worker.backend is not None
    assert worker.port == 8080
    assert worker.model_state == "awake"


def test_unload_model_preserves_mapping_when_worker_stop_fails(controller):
    """An unload cannot release the mapped model before worker exit."""
    controller.worker.stop.side_effect = RuntimeError(
        "process group remains tracked"
    )

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.unload_model("example")

    assert controller.active_model == "example"
    assert controller._active_gpu_layers == 4
    assert controller._active_gpu_policy == "auto"
    controller.cache.unload.assert_not_called()


def test_unregister_model_does_not_unregister_after_unload_failure(controller):
    """Registry identity remains intact when active worker cleanup fails."""
    controller.cache.list_cached.return_value = []
    controller.worker.stop.side_effect = RuntimeError(
        "process group remains tracked"
    )

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.unregister_model("example")

    assert controller.active_model == "example"
    controller.registry.unregister.assert_not_called()
    controller.cache.unload.assert_not_called()
