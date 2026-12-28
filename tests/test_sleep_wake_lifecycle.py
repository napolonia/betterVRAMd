"""Mock-only tests for retained SLEEP 2.0 / WAKE orchestration."""

from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vramd.core.budget import ResourceBudget
from vramd.core.lifecycle import LifecycleController
from vramd.worker.pool import WorkerPool


@pytest.fixture
def controller():
    """Build a lifecycle controller shell without starting a worker."""
    instance = LifecycleController.__new__(LifecycleController)
    instance._lock = RLock()
    instance.registry = Mock()
    instance.registry.get.return_value = SimpleNamespace(mmproj_path=None)
    instance.cache = Mock()
    instance.cache.list_cached.return_value = []
    instance.metadata_inspector = Mock()
    instance.layer_selector = Mock()
    instance.config = SimpleNamespace(
        gpu_offload="auto",
        context_size=2048,
        worker_max_parallel_requests=1,
        threads=4,
    )
    instance.worker = Mock()
    instance.worker.config = SimpleNamespace(
        gpu_offload="auto",
        context_size=2048,
        worker_max_parallel_requests=1,
        threads=4,
        kv_cache_placement="gpu",
    )
    instance.worker.is_running = True
    instance.worker.is_quarantined = False
    instance.worker.backend = object()
    instance.worker.is_asleep = True
    instance._active_model = "example"
    instance._active_gpu_layers = 4
    instance._active_gpu_policy = "auto"
    instance.inspect_model = Mock(return_value={"metadata": {}})
    return instance


def test_model_gpu_policy_is_available_without_a_retained_worker(controller):
    controller._model_gpu_policy = {"example": "off"}

    assert controller.get_model_gpu_policy("example") == "off"


def test_model_context_size_is_available_without_a_retained_worker(controller):
    controller._model_context_size = {"example": 4096}

    assert controller.get_model_context_size("example") == 4096


def test_model_kv_cache_placement_is_available_without_a_retained_worker(controller):
    controller._model_kv_cache_placement = {"example": "ram"}

    assert controller.get_model_kv_cache_placement("example") == "ram"


def test_internal_worker_unload_preserves_model_gpu_policy_for_recovery(controller):
    worker = SimpleNamespace(
        process=object(),
        is_running=False,
        is_asleep=True,
        is_quarantined=False,
        stop=Mock(side_effect=lambda: setattr(worker, "process", None)),
    )
    controller.worker = worker
    controller._active_model = "example"
    controller._model_gpu_layers = {"example": 4}
    controller._model_gpu_policy = {"example": "off"}
    controller._model_context_size = {"example": 4096}
    controller._model_kv_cache_placement = {"example": "ram"}
    controller._model_multimodal_admission = {}
    controller._model_last_used = {}
    controller._worker_for = lambda _name, create=False: worker

    controller._unload_model("example")

    assert worker.process is None
    assert controller.get_model_gpu_policy("example") == "off"
    assert controller.get_model_context_size("example") == 4096
    assert controller.get_model_kv_cache_placement("example") == "ram"


def test_explicit_unload_clears_model_gpu_policy(controller):
    controller._model_gpu_policy = {"example": "off"}
    controller._model_context_size = {"example": 4096}
    controller._model_kv_cache_placement = {"example": "ram"}

    assert controller.unload_model("example") == "example"
    assert controller.get_model_gpu_policy("example") is None
    assert controller.get_model_context_size("example") is None
    assert controller.get_model_kv_cache_placement("example") is None


def _budget():
    return ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=100,
        available_vram_mb=3996,
        allocatable_vram_mb=700,
        total_ram_mb=16384,
        available_ram_mb=8192,
        allocatable_ram_mb=4096,
        gpu_allowed=True,
        warnings=[],
    )


def configure_retained_wake_admission(controller):
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048,
        parallel_requests=1,
        safety_margin=1.15,
        estimate=Mock(),
    )
    controller.layer_selector.select.return_value = SimpleNamespace(
        feasible=True,
        gpu_layers=4,
    )


def test_retention_maintenance_reaps_dead_sleeping_worker_even_without_limit(controller):
    class DeadWorker:
        def __init__(self):
            self.process = Mock()
            self.is_running = False
            self.is_asleep = True
            self.is_quarantined = False
            self.stop_calls = 0

        def stop(self):
            self.stop_calls += 1
            self.process = None

    dead = DeadWorker()
    pool = WorkerPool(lambda: None)
    pool.add("dead-model", dead)
    controller.worker_pool = pool
    controller.config.max_retained_sleeping_workers = None

    evicted = controller._enforce_retained_worker_limit()

    assert evicted == []
    assert dead.stop_calls == 1
    assert pool.get("dead-model") is None


def test_retention_maintenance_preserves_live_quarantined_worker(controller):
    class QuarantinedWorker:
        process = Mock()
        is_running = True
        is_asleep = False
        is_quarantined = True

        def stop(self):
            raise AssertionError("live quarantined worker must not be evicted")

    pool = WorkerPool(lambda: None)
    pool.add("quarantined-model", QuarantinedWorker())
    controller.worker_pool = pool
    controller.config.max_retained_sleeping_workers = 0

    evicted = controller._enforce_retained_worker_limit()

    assert evicted == []
    assert pool.get("quarantined-model") is not None


def test_model_switch_unloads_quarantined_worker_without_sleep(controller):
    worker = controller.worker
    worker.is_quarantined = True
    worker.process = Mock()
    worker.stop.side_effect = lambda: setattr(worker, "process", None)

    controller.sleep_active_model_for_switch("next-model")

    worker.sleep_model.assert_not_called()
    worker.stop.assert_called_once_with()
    assert controller._active_model is None
    assert controller.worker is None


def test_model_switch_keeps_quarantined_worker_tracked_when_stop_fails(controller):
    controller.worker.is_quarantined = True
    controller.worker.process = Mock()
    controller.worker.stop.side_effect = RuntimeError("process group remains tracked")

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.sleep_active_model_for_switch("next-model")

    controller.worker.sleep_model.assert_not_called()
    controller.worker.stop.assert_called_once_with()
    assert controller._active_model == "example"
    assert controller.worker is not None
    controller.cache.unload.assert_not_called()


def test_model_switch_unloads_dead_active_worker_before_admission(controller):
    worker = controller.worker
    worker.is_running = False
    worker.process = Mock()
    worker.stop = Mock()

    controller.sleep_active_model_for_switch("next-model")

    worker.stop.assert_called_once_with()
    assert controller._active_model is None
    assert controller.worker is None
    controller.cache.unload.assert_not_called()


def test_model_switch_preserves_dead_worker_identity_when_reaping_fails(controller):
    controller.worker.is_running = False
    controller.worker.process = Mock()
    controller.worker.stop = Mock(
        side_effect=RuntimeError("process group remains tracked")
    )

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.sleep_active_model_for_switch("next-model")

    assert controller._active_model == "example"
    assert controller.worker is not None
    controller.cache.unload.assert_not_called()


def test_model_switch_clears_missing_active_worker_before_admission(controller):
    controller.worker = None

    controller.sleep_active_model_for_switch("next-model")

    assert controller._active_model is None
    assert controller._active_gpu_layers is None
    assert controller._active_gpu_policy is None
    assert controller.worker is None


def test_prepare_same_retained_cpu_only_model_reuses_worker_without_reload(controller):
    controller._model_gpu_layers = {"example": 0}
    controller._model_gpu_policy = {"example": "auto"}
    controller._active_gpu_layers = 0
    controller._active_gpu_policy = "auto"
    controller.worker.wake_model = Mock()
    controller.worker.stop = Mock()
    controller.shutdown = Mock()
    controller._load_with_recovery = Mock()

    backend = controller.prepare_model_for_inference(
        "example", _budget(), gpu="auto"
    )

    assert backend is controller.worker.backend
    controller.worker.wake_model.assert_called_once_with()
    controller.worker.stop.assert_not_called()
    controller.shutdown.assert_not_called()
    controller._load_with_recovery.assert_not_called()
    controller.layer_selector.select.assert_not_called()
    assert controller._active_model == "example"
    assert controller._active_gpu_layers == 0





def test_sleeping_worker_is_woken_before_backend_readiness_probe(controller):
    configure_retained_wake_admission(controller)
    worker = controller.worker
    worker.config = SimpleNamespace(
        gpu_offload="auto",
        context_size=2048,
        worker_max_parallel_requests=1,
        threads=4,
    )
    worker._gpu_layers = 4
    worker.is_running = True
    worker.is_asleep = True
    worker.is_quarantined = False
    worker.process = object()
    worker.backend = Mock()
    worker.backend.is_ready.return_value = False
    worker.wake_model.side_effect = lambda: setattr(worker, "is_asleep", False)
    worker.stop = Mock()
    controller._model_gpu_layers = {"example": 4}
    controller._model_gpu_policy = {"example": "auto"}
    controller._active_gpu_layers = 4
    controller._active_gpu_policy = "auto"
    controller._load_with_recovery = Mock()

    backend = controller.prepare_model_for_inference(
        "example", _budget(), gpu="auto"
    )

    assert backend is worker.backend
    worker.backend.is_ready.assert_not_called()
    worker.wake_model.assert_called_once_with()
    worker.stop.assert_not_called()
    controller._load_with_recovery.assert_not_called()
    assert worker.is_asleep is False


def test_gpu_retained_worker_keeps_gpu_placement_after_cpu_only_model_was_active(
    controller,
):
    configure_retained_wake_admission(controller)
    cpu_worker = Mock()
    cpu_worker.is_running = True
    cpu_worker.is_asleep = False
    cpu_worker.is_quarantined = False
    cpu_worker.process = object()
    cpu_worker.sleep_model.side_effect = lambda: setattr(
        cpu_worker, "is_asleep", True
    )

    gpu_worker = controller.worker
    gpu_worker.config = SimpleNamespace(
        gpu_offload="auto",
        context_size=2048,
        worker_max_parallel_requests=1,
        threads=4,
    )
    gpu_worker._gpu_layers = 4
    gpu_worker.is_running = True
    gpu_worker.is_asleep = True
    gpu_worker.is_quarantined = False
    gpu_worker.process = object()
    gpu_worker.wake_model.side_effect = lambda: setattr(
        gpu_worker, "is_asleep", False
    )

    pool = WorkerPool(lambda: None)
    pool.add("cpu-model", cpu_worker)
    pool.add("example", gpu_worker)
    controller.worker_pool = pool
    controller.worker = cpu_worker
    controller._active_model = "cpu-model"
    controller._active_gpu_layers = 0
    controller._active_gpu_policy = "auto"
    controller._model_gpu_layers = {"example": 0}
    controller._model_gpu_policy = {
        "cpu-model": "auto",
        "example": "auto",
    }

    backend = controller.prepare_model_for_inference(
        "example", _budget(), gpu="auto"
    )

    assert backend is gpu_worker.backend
    cpu_worker.sleep_model.assert_called_once_with()
    gpu_worker.wake_model.assert_called_once_with()
    controller.layer_selector.estimator.estimate.assert_called_once()
    assert controller._active_model == "example"
    assert controller._active_gpu_layers == 4


def test_prepare_same_retained_model_wakes_worker_without_reload(controller):
    configure_retained_wake_admission(controller)
    controller.shutdown = Mock()
    controller._load_with_recovery = Mock()
    # A fresh estimate can differ from the placement already owned by this
    # sleeping Worker. It must not veto WAKE and trigger replacement.
    controller.select_model_configuration = Mock(return_value=SimpleNamespace(
        feasible=False,
        gpu_layers=0,
    ))
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    backend = controller.prepare_model_for_inference(
        "example", budget, gpu="auto"
    )

    assert backend is controller.worker.backend
    controller.select_model_configuration.assert_not_called()
    controller.worker.wake_model.assert_called_once_with()
    controller.shutdown.assert_not_called()
    controller._load_with_recovery.assert_not_called()


def test_auto_policy_wakes_retained_cpu_only_worker(controller):
    configure_retained_wake_admission(controller)
    controller.worker._gpu_layers = 0
    controller._model_gpu_layers = {"example": 0}
    controller._model_gpu_policy = {"example": "off"}
    controller._active_gpu_layers = 0
    controller._active_gpu_policy = "off"
    controller.shutdown = Mock()
    controller._load_with_recovery = Mock()
    controller.select_model_configuration = Mock(return_value=SimpleNamespace(
        feasible=True,
        gpu_layers=4,
    ))
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    backend = controller.prepare_model_for_inference(
        "example", budget, gpu="auto"
    )

    assert backend is controller.worker.backend
    controller.worker.wake_model.assert_called_once_with()
    controller.select_model_configuration.assert_not_called()
    controller.shutdown.assert_not_called()
    controller._load_with_recovery.assert_not_called()
    assert controller._active_gpu_layers == 0
    assert controller._active_gpu_policy == "off"


def test_failed_retained_wake_falls_back_to_full_reload(controller):
    configure_retained_wake_admission(controller)
    estimate = SimpleNamespace(estimated_vram_mb=500, feasible=True)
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
        name="example", budget=budget, gpu="auto", context_size=2048,
        parallel_requests=1, threads=4, kv_cache_placement="gpu"
    )


def test_explicit_sleep_unloads_quarantined_worker_without_sleep(controller):
    worker = controller.worker
    worker.is_quarantined = True
    worker.stop = Mock()

    result = controller.sleep_model("example")

    assert result is False
    worker.sleep_model.assert_not_called()
    worker.stop.assert_called_once_with()
    assert controller._active_model is None
    assert controller.worker is None


def test_explicit_sleep_preserves_quarantined_worker_when_unload_fails(controller):
    controller.worker.is_quarantined = True
    controller.worker.stop = Mock(
        side_effect=RuntimeError("process group remains tracked")
    )

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.sleep_model("example")

    controller.worker.sleep_model.assert_not_called()
    controller.worker.stop.assert_called_once_with()
    assert controller._active_model == "example"
    assert controller.worker is not None
    controller.cache.unload.assert_not_called()


def _calibration_candidate_fixture(gpu_layers=4):
    from vramd.core.calibration import CalibrationCandidate

    return CalibrationCandidate.from_profile({
        "profile_id": "retained-worker-probe",
        "identity": {"gpu": {"uuid": "fixture"}, "model": {"sha256": "fixture"}},
        "max_images": 1,
        "max_total_bytes": 4096,
        "max_pixels_per_image": 4096,
        "max_total_pixels": 4096,
        "mime_types": {"image/jpeg"},
        "additional_vram_headroom_mb": 1,
        "gpu_layers": gpu_layers,
    })


def _prepare_retained_calibration_worker(controller):
    worker = controller.worker
    worker.is_running = True
    worker.is_asleep = True
    worker.is_quarantined = False
    worker.process = SimpleNamespace(pid=12345)
    worker.config = controller.config
    worker.backend = object()
    worker.wake_model = Mock()
    worker.quarantine = Mock()
    controller._worker_for = lambda name, create=False: worker
    controller._model_gpu_layers = {"example": 4}
    controller._model_gpu_policy = {"example": "auto"}
    controller._model_multimodal_admission = {}
    controller._active_model = "example"
    controller._active_gpu_layers = 4
    controller._active_gpu_policy = "auto"
    controller.validate_calibration_candidate = Mock(return_value={
        "profile_id": "retained-worker-probe",
        "additional_vram_headroom_mb": 1,
        "gpu_layers": 4,
    })
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    controller._unload_model = Mock()
    controller._load_with_recovery = Mock()
    return worker


def test_calibration_candidate_may_retarget_gpu_layers_of_healthy_sleeping_worker(controller):
    from vramd.core.calibration import CalibrationCandidate

    worker_config = SimpleNamespace(
        llama_server="/runtime/llama-server",
        llama_fit_params=None,
        context_size=2048,
        worker_max_parallel_requests=1,
        threads=4,
        gpu_offload="auto",
        device_index=0,
        max_vram_mb=1800,
        minimum_free_vram_mb=512,
        runtime_overhead_reserve_mb=512,
        automatic_budget=True,
        allow_gpu_overcommit=False,
        gpu_enabled=True,
        estimate_safety_multiplier=1.15,
    )
    worker = SimpleNamespace(
        process=object(),
        is_running=True,
        is_quarantined=False,
        config=worker_config,
    )
    controller.registry.get.return_value = SimpleNamespace(
        path="/models/model.gguf",
        mmproj_path="/models/mmproj.gguf",
    )
    controller.gpu_identity_provider = lambda: {
        "uuid": "GPU-fixture",
        "pci_bus_id": "0000:01:00.0",
        "device_name": "Fixture GPU",
        "total_vram_bytes": 4 * 1024**3,
        "driver_version": "fixture-driver",
    }
    controller._worker_for = lambda name, create=False: worker
    controller._file_fingerprint = lambda path: f"fingerprint:{path}"
    controller._model_gpu_layers = {"example": 4}
    identity = controller.current_multimodal_calibration_identity("example")
    candidate = CalibrationCandidate.from_profile({
        "profile_id": "retargeted-calibration",
        "identity": identity,
        "max_images": 1,
        "max_total_bytes": 4096,
        "max_pixels_per_image": 4096,
        "max_total_pixels": 4096,
        "mime_types": {"image/jpeg"},
        "additional_vram_headroom_mb": 64,
        "gpu_layers": 3,
    })

    validated = controller.validate_calibration_candidate("example", candidate)

    assert validated["gpu_layers"] == 3
    assert controller._model_gpu_layers["example"] == 4


def test_calibration_candidate_wakes_existing_retained_worker_without_replacement(controller):
    worker = _prepare_retained_calibration_worker(controller)

    backend = controller.prepare_model_for_inference(
        "example",
        _budget(),
        calibration_candidate=_calibration_candidate_fixture(),
    )

    assert backend is worker.backend
    worker.wake_model.assert_called_once_with()
    worker.stop.assert_not_called()
    controller._unload_model.assert_not_called()
    controller._load_with_recovery.assert_not_called()


def test_calibration_replaces_sleeping_worker_when_safe_gpu_layer_target_changes(controller):
    worker = _prepare_retained_calibration_worker(controller)
    controller.validate_calibration_candidate.return_value = {
        "profile_id": "retained-worker-probe",
        "additional_vram_headroom_mb": 1,
        "gpu_layers": 3,
    }
    controller.select_model_configuration.return_value = SimpleNamespace(
        feasible=True,
        gpu_layers=3,
    )
    recovered_backend = object()

    def load_reconfigured_worker(**_kwargs):
        controller._model_gpu_layers["example"] = 3
        return recovered_backend

    controller._load_with_recovery = Mock(side_effect=load_reconfigured_worker)

    backend = controller.prepare_model_for_inference(
        "example",
        _budget(),
        calibration_candidate=_calibration_candidate_fixture(gpu_layers=3),
    )

    assert backend is recovered_backend
    controller.select_model_configuration.assert_called()
    worker.wake_model.assert_not_called()
    worker.quarantine.assert_not_called()
    controller._unload_model.assert_called_once_with("example")
    controller._load_with_recovery.assert_called_once()
    assert controller._load_with_recovery.call_args.kwargs["exact_gpu_layers"] == 3


def test_calibration_wake_failure_quarantines_existing_worker_without_replacement(controller):
    worker = _prepare_retained_calibration_worker(controller)
    worker.wake_model.side_effect = RuntimeError("wake failed")

    with pytest.raises(RuntimeError, match="quarantined without unloading"):
        controller.prepare_model_for_inference(
            "example",
            _budget(),
            calibration_candidate=_calibration_candidate_fixture(),
        )

    worker.quarantine.assert_called_once()
    worker.stop.assert_not_called()
    controller._unload_model.assert_not_called()
    controller._load_with_recovery.assert_not_called()


def test_calibration_sleep_does_not_run_retention_eviction(controller):
    controller._model_gpu_layers = {"example": 4}
    controller._enforce_retained_worker_limit = Mock()

    assert controller.sleep_model("example", unload_on_failure=False) is True

    controller.worker.sleep_model.assert_called_once_with()
    controller._enforce_retained_worker_limit.assert_not_called()


def test_calibration_sleep_failure_quarantines_without_unloading_retained_worker(controller):
    controller.worker.sleep_model.side_effect = RuntimeError("sleep failed")
    controller.worker.quarantine = Mock()
    controller._model_gpu_layers = {"example": 4}
    controller._unload_model = Mock()
    controller.shutdown = Mock()

    with pytest.raises(RuntimeError, match="preserved without unloading"):
        controller.sleep_model("example", unload_on_failure=False)

    controller.worker.quarantine.assert_called_once()
    controller._unload_model.assert_not_called()
    controller.shutdown.assert_not_called()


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
    instance.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    instance._process = Mock()
    instance._process.poll.return_value = None
    instance._backend = Mock()
    instance._model_state = "awake"
    instance._quarantined = False
    instance._gpu_layers = 4
    instance._context_event_executor = None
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


def test_worker_command_disables_native_idle_sleep_and_has_no_http_listener(tmp_path):
    from vramd.inference.llama_cpp import LlamaCppBackend

    executable = tmp_path / "llama-server"
    executable.write_text("#!/bin/sh\n")
    executable.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock")

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.config = SimpleNamespace(
        llama_server=str(executable),
        context_size=2048,
        threads=2,
        worker_max_parallel_requests=1,
    )
    command = backend.build_command(model, gpu_layers=4)

    timer_index = command.index("--sleep-idle-seconds")
    assert command[timer_index + 1] == "-1"
    assert "--host" not in command
    assert "--port" not in command
    assert "--api-key-file" not in command


@pytest.mark.parametrize(
    ("method_name", "command", "expected_state"),
    [
        ("sleep_model", "sleep", "sleeping"),
        ("wake_model", "wake", "awake"),
    ],
)
def test_backend_lifecycle_ipc_command_contract(
    method_name, command, expected_state
):
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.return_value = {"status": expected_state}

    getattr(backend, method_name)()

    backend.ipc_client.request.assert_called_once_with(
        command, {}, timeout=5
    )


def test_backend_lifecycle_rejects_unexpected_worker_state():
    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.return_value = {"status": "awake"}

    with pytest.raises(BackendUnavailableError, match="unexpected sleep response"):
        backend.sleep_model()


@pytest.mark.parametrize(
    ("failure", "expected_exception", "message"),
    [
        ("remote", "request", "sleep failed"),
        ("timeout", "timeout", "timed out"),
    ],
)
def test_backend_lifecycle_reports_remote_and_timeout_failures(
    failure, expected_exception, message
):
    from vramd.inference.base import InferenceRequestError, InferenceTimeoutError
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCRemoteError, WorkerIPCTimeout

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = (
        WorkerIPCRemoteError("sleep failed", code="sleep_failed")
        if failure == "remote"
        else WorkerIPCTimeout("timed out")
    )
    exception = InferenceRequestError if expected_exception == "request" else InferenceTimeoutError

    with pytest.raises(exception, match=message):
        backend.sleep_model()


def test_backend_lifecycle_reports_disconnected_worker():
    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCUnavailable

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = WorkerIPCUnavailable("peer closed")

    with pytest.raises(BackendUnavailableError, match="Could not communicate with the llama.cpp worker"):
        backend.wake_model()


def test_worker_stop_keeps_state_when_process_group_does_not_exit(
    worker, monkeypatch
):
    from vramd.worker.process import WorkerProcess, WorkerShutdownError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    process = worker.process
    backend = worker.backend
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
    assert worker.port is None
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
    backend = worker.backend
    monkeypatch.setattr(WorkerProcess, "_send_signal", staticmethod(Mock()))
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: True),
    )

    worker.stop()

    backend.shutdown.assert_called_once_with()
    backend.close.assert_called()
    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is None
    assert worker.backend is None
    assert worker.port is None
    assert worker.model_state == "unloaded"



def test_worker_start_captures_server_output_in_configured_log(
    tmp_path, monkeypatch
):
    import subprocess
    from types import SimpleNamespace
    from unittest.mock import Mock

    from vramd.worker.process import WorkerProcess

    config = SimpleNamespace(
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
        lambda config, ipc_client: backend,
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
    assert "llama.cpp worker launch" in log_path.read_text()
    assert len(popen_kwargs["pass_fds"]) == 2
    assert popen_kwargs["env"]["VRAMD_CONTROL_FD"] == str(popen_kwargs["pass_fds"][0])
    assert popen_kwargs["env"]["VRAMD_CANCEL_FD"] == str(popen_kwargs["pass_fds"][1])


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
        context_size=2048,
        parallel_requests=1,
        threads=4,
        kv_cache_placement="gpu",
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
        estimated_vram_mb=999,
        feasible=False,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=False)
    )
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    with pytest.raises(RuntimeError, match="not feasible"):
        controller.prepare_model_for_inference(
            "example", budget, gpu="auto", force=True
        )

    assert controller.select_model_configuration.call_count == 2
    retained_check, replacement_check = (
        item.kwargs
        for item in controller.select_model_configuration.call_args_list
    )
    assert retained_check == {
        "name": "example",
        "budget": budget,
        "gpu": "auto",
        "context_size": None,
        "parallel_requests": 1,
        "threads": None,
    }
    assert replacement_check == {
        "name": "example",
        "budget": budget,
        "gpu": "auto",
        "threads": 4,
    }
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


def test_mmproj_worker_sleep_refusal_quarantines_and_fully_unloads_worker(worker):
    from threading import RLock
    from unittest.mock import Mock

    from vramd.core.lifecycle import LifecycleController
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCRemoteError

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = WorkerIPCRemoteError(
        "model sleep is unavailable; unload the worker", code="sleep_unavailable"
    )
    worker._backend = backend

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle._active_model = "vision-model"
    lifecycle.worker = worker
    lifecycle.shutdown = Mock()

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
        worker_max_parallel_requests=1,
    )
    cpu_command = backend.build_command(
        model, gpu_layers=0, mmproj_path=mmproj
    )
    gpu_command = backend.build_command(
        model, gpu_layers=1, mmproj_path=mmproj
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



def test_model_configuration_uses_llama_cpp_fit_estimate_to_reduce_auto_gpu_layers(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "vision.gguf"
    model_path.write_bytes(b"model")
    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )

    def estimate(gpu_layers, vram, ram):
        return ModelMemoryEstimate(
            mode="gpu" if gpu_layers == 33 else "hybrid",
            gpu_layers=gpu_layers,
            total_layers=33,
            context_size=2048,
            effective_context_size=2048,
            parallel_requests=1,
            estimated_ram_mb=ram,
            estimated_vram_mb=vram,
            estimated_kv_ram_mb=0,
            estimated_kv_vram_mb=64,
            estimated_auxiliary_ram_mb=0,
            estimated_auxiliary_vram_mb=644,
            estimated_recurrent_ram_mb=0,
            estimated_recurrent_vram_mb=50,
            kv_cache_estimated=True,
            recurrent_state_estimated=True,
            available_ram_mb=3584,
            available_vram_mb=3445,
            feasible=True,
            warnings=[],
        )

    full = estimate(33, 3330, 497)
    hybrid = estimate(20, 2500, 900)
    controller.layer_selector.select.side_effect = [full, hybrid]
    controller.config = SimpleNamespace(
        gpu_offload="auto",
        allow_gpu_overcommit=False,
        gpu_enabled=True,
        threads=4,
    )

    class FakeLlamaEstimator:
        def __init__(self):
            self.results = iter((
                {
                    "available": True,
                    "estimated_ram_mb": 543,
                    "estimated_vram_mb": 4059,
                    "warnings": [],
                },
                {
                    "available": True,
                    "estimated_ram_mb": 900,
                    "estimated_vram_mb": 3300,
                    "warnings": [],
                },
            ))

        def estimate(self, *args, **kwargs):
            return next(self.results)

    controller.llama_cpp_estimator = FakeLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=139,
        available_vram_mb=3957,
        allocatable_vram_mb=3445,
        total_ram_mb=9900,
        available_ram_mb=5600,
        allocatable_ram_mb=3584,
        gpu_allowed=True,
        warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is hybrid
    assert result.gpu_layers == 20
    assert result.estimated_vram_mb == 3300
    assert result.estimated_ram_mb == 900
    assert result.available_vram_mb == budget.allocatable_vram_mb
    assert result.feasible is True
    assert result.llama_cpp["estimated_vram_mb"] == 3300
    assert len(controller.layer_selector.select.call_args_list) == 2
    adjusted_budget = controller.layer_selector.select.call_args_list[1].kwargs["budget"]
    assert adjusted_budget.allocatable_vram_mb < budget.allocatable_vram_mb
    assert any("higher placement" in warning for warning in result.warnings)


def test_model_configuration_rejects_explicit_gpu_when_llama_fit_estimate_exceeds_budget(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    controller.layer_selector.select.return_value = ModelMemoryEstimate(
        mode="gpu", gpu_layers=33, total_layers=33,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=497, estimated_vram_mb=2685,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=64,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=50,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3584, available_vram_mb=3445,
        feasible=True, warnings=[],
    )
    controller.config = SimpleNamespace(
        gpu_offload="max", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class FakeLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": True,
                "estimated_ram_mb": 519,
                "estimated_vram_mb": 4059,
                "warnings": [],
            }

    controller.llama_cpp_estimator = FakeLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=139, available_vram_mb=3957,
        allocatable_vram_mb=3445, total_ram_mb=9900, available_ram_mb=5600,
        allocatable_ram_mb=3584, gpu_allowed=True, warnings=[],
    )

    with pytest.raises(RuntimeError, match="llama.cpp no-allocation estimate exceeds"):
        controller.select_model_configuration("vision-model", budget, gpu="max")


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
    wait_results = iter((False, False, True))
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
    wait_results = iter((False, False, False))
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
    assert worker.port is None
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
    assert worker.port is None


def _startup_failure_worker_config():
    """Return the minimal worker configuration used by startup mocks."""
    from pathlib import Path
    from types import SimpleNamespace

    return SimpleNamespace(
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
        lambda config, ipc_client: backend,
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
        lambda config, ipc_client: backend,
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
    assert worker.port is None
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
        WorkerShutdownError, match="Failed to completely stop the llama.cpp worker"
    ):
        worker.stop()

    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is process
    assert worker.backend is not None
    assert worker.port is None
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


def test_worker_stop_closes_busy_ipc_channel_without_waiting(worker):
    from vramd.inference.base import BackendUnavailableError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    worker.backend.is_ready.return_value = True
    backend = worker.backend
    backend.shutdown.side_effect = BackendUnavailableError(
        "Worker IPC channel is busy with another operation."
    )
    worker._wait_for_process_group_exit = Mock(return_value=True)

    worker.stop()

    backend.shutdown.assert_called_once_with()
    backend.close.assert_called()
    assert worker.process is None



def test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker(
    controller, worker, tmp_path
):
    """A retained MTMD/projector reconstruction failure must replace its worker."""
    from vramd.worker.pool import WorkerPool

    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "metadata": {},
        "mmproj_compatibility": "structurally_compatible_unverified",
    }
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=500,
        feasible=True,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    controller.cache.list_cached.return_value = [{"name": "example"}]

    worker._model_state = "sleeping"
    worker.backend.wake_model.side_effect = RuntimeError(
        "MTMD projector reconstruction failed"
    )
    quarantined_at_stop = []

    def stop_quarantined_worker():
        quarantined_at_stop.append(worker.is_quarantined)
        worker._clear_state()

    worker.stop = Mock(side_effect=stop_quarantined_worker)

    pool = WorkerPool(lambda: worker)
    pool.add("example", worker)
    controller.worker_pool = pool
    controller.worker = worker
    controller._load_with_recovery = Mock(return_value=object())
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    backend = controller.prepare_model_for_inference(
        "example", budget, gpu="auto"
    )

    assert backend is controller._load_with_recovery.return_value
    assert quarantined_at_stop == [True]
    assert worker.model_state == "unloaded"
    worker.stop.assert_called_once_with()
    assert pool.get("example") is None
    controller.cache.unload.assert_called_once_with("example")
    controller._load_with_recovery.assert_called_once_with(
        name="example", budget=budget, gpu="auto", context_size=2048,
        parallel_requests=1, threads=4, kv_cache_placement="gpu"
    )



def test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping(
    controller, worker, tmp_path
):
    """Do not release the mapping or start a replacement if worker stop fails."""
    from vramd.worker.pool import WorkerPool

    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "metadata": {},
        "mmproj_compatibility": "structurally_compatible_unverified",
    }
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=500,
        feasible=True,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    controller.cache.list_cached.return_value = [{"name": "example"}]

    worker._model_state = "sleeping"
    worker.backend.wake_model.side_effect = RuntimeError(
        "MTMD projector reconstruction failed"
    )
    worker.stop = Mock(
        side_effect=RuntimeError("process group remains tracked")
    )

    pool = WorkerPool(lambda: worker)
    pool.add("example", worker)
    controller.worker_pool = pool
    controller.worker = worker
    controller._load_with_recovery = Mock(return_value=object())
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.prepare_model_for_inference(
            "example", budget, gpu="auto"
        )

    assert worker.is_quarantined is True
    assert pool.get("example") is worker
    controller.cache.unload.assert_not_called()
    controller._load_with_recovery.assert_not_called()



def test_model_configuration_keeps_primary_admission_when_fit_estimate_unavailable(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class UnavailableLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": False,
                "estimated_ram_mb": None,
                "estimated_vram_mb": None,
                "warnings": ["fit helper timed out"],
            }

    controller.llama_cpp_estimator = UnavailableLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.llama_cpp["available"] is False
    assert any("fit helper timed out" in warning for warning in result.warnings)


def test_model_configuration_uses_max_not_sum_when_fit_estimate_is_lower(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class LowerLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": True,
                "estimated_ram_mb": 400,
                "estimated_vram_mb": 900,
                "warnings": [],
            }

    controller.llama_cpp_estimator = LowerLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.llama_cpp["estimated_ram_mb"] == 400
    assert result.llama_cpp["estimated_vram_mb"] == 900
    assert result.warnings == []


def test_model_configuration_retains_primary_projector_allowance_when_fit_row_missing(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    projector_path = tmp_path / "mmproj-vision.gguf"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector-bytes")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=projector_path
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=250,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class FitWithoutProjectorRow:
        def estimate(self, *args, **kwargs):
            assert kwargs["mmproj_path"] == projector_path
            return {
                "available": True,
                "estimated_ram_mb": 400,
                "estimated_vram_mb": 900,
                "projector_included": False,
                "projector_estimated_ram_mb": None,
                "projector_estimated_vram_mb": None,
                "warnings": [
                    "fit helper omitted MMProj row; primary projector file-size allowance retained"
                ],
            }

    controller.llama_cpp_estimator = FitWithoutProjectorRow()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.estimated_auxiliary_vram_mb == 250
    assert result.llama_cpp["projector_included"] is False
    assert any("primary projector file-size allowance retained" in warning
               for warning in result.warnings)



def test_multimodal_profile_headroom_is_applied_to_retained_wake_and_preserved(
    controller,
):
    configure_retained_wake_admission(controller)
    controller._model_multimodal_admission = {
        "example": {
            "profile_id": "vision-v1",
            "additional_vram_headroom_mb": 128,
            "gpu_layers": 4,
        }
    }
    controller.resolve_multimodal_admission_profile = Mock(return_value={
        "profile_id": "vision-v1",
        "additional_vram_headroom_mb": 128,
        "gpu_layers": 4,
    })
    # Recheck the exact retained placement against the profile-adjusted budget.
    controller.select_model_configuration = Mock(return_value=SimpleNamespace(
        feasible=True,
        gpu_layers=4,
    ))
    budget = ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=1000,
        available_vram_mb=3096,
        allocatable_vram_mb=700,
        total_ram_mb=16384,
        available_ram_mb=8192,
        allocatable_ram_mb=4096,
        gpu_allowed=True,
        warnings=[],
    )

    backend = controller.prepare_model_for_inference(
        "example",
        budget,
        multimodal_admission_profile_id="vision-v1",
        additional_vram_headroom_mb=128,
        multimodal_admission_gpu_layers=4,
    )

    assert backend is controller.worker.backend
    controller.select_model_configuration.assert_called_once()
    admission_args, admission_kwargs = (
        controller.select_model_configuration.call_args
    )
    assert admission_args[0] == "example"
    assert admission_args[1].allocatable_vram_mb == 572
    assert admission_kwargs["exact_gpu_layers"] == 4
    assert budget.allocatable_vram_mb == 700
    assert controller._model_multimodal_admission["example"] == {
        "profile_id": "vision-v1",
        "additional_vram_headroom_mb": 128,
        "gpu_layers": 4,
    }
    controller.worker.wake_model.assert_called_once_with()
    controller.worker.is_running = False
    controller.worker.process = Mock()
    controller.worker.stop = Mock()

    controller.sleep_active_model_for_switch("next-model")

    controller.worker.stop.assert_called_once_with()
    assert controller._active_model is None
    assert controller.worker is None
    controller.cache.unload.assert_not_called()


def test_model_switch_preserves_dead_worker_identity_when_reaping_fails(controller):
    controller.worker.is_running = False
    controller.worker.process = Mock()
    controller.worker.stop = Mock(
        side_effect=RuntimeError("process group remains tracked")
    )

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.sleep_active_model_for_switch("next-model")

    assert controller._active_model == "example"
    assert controller.worker is not None
    controller.cache.unload.assert_not_called()


def test_model_switch_clears_missing_active_worker_before_admission(controller):
    controller.worker = None

    controller.sleep_active_model_for_switch("next-model")

    assert controller._active_model is None
    assert controller._active_gpu_layers is None
    assert controller._active_gpu_policy is None
    assert controller.worker is None


def test_prepare_same_retained_model_wakes_worker_without_reload(controller):
    configure_retained_wake_admission(controller)
    controller.shutdown = Mock()
    controller._load_with_recovery = Mock()
    estimate = SimpleNamespace(estimated_vram_mb=500, feasible=True)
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
    configure_retained_wake_admission(controller)
    estimate = SimpleNamespace(estimated_vram_mb=500, feasible=True)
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
        name="example", budget=budget, gpu="auto", context_size=2048,
        parallel_requests=1, threads=4, kv_cache_placement="gpu"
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
    instance.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    instance._process = Mock()
    instance._process.poll.return_value = None
    instance._backend = Mock()
    instance._model_state = "awake"
    instance._quarantined = False
    instance._gpu_layers = 4
    instance._context_event_executor = None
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


def test_worker_command_disables_native_idle_sleep_and_has_no_http_listener(tmp_path):
    from vramd.inference.llama_cpp import LlamaCppBackend

    executable = tmp_path / "llama-server"
    executable.write_text("#!/bin/sh\n")
    executable.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock")

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.config = SimpleNamespace(
        llama_server=str(executable),
        context_size=2048,
        threads=2,
        worker_max_parallel_requests=1,
    )
    command = backend.build_command(model, gpu_layers=4)

    timer_index = command.index("--sleep-idle-seconds")
    assert command[timer_index + 1] == "-1"
    assert "--host" not in command
    assert "--port" not in command
    assert "--api-key-file" not in command


@pytest.mark.parametrize(
    ("method_name", "command", "expected_state"),
    [
        ("sleep_model", "sleep", "sleeping"),
        ("wake_model", "wake", "awake"),
    ],
)
def test_backend_lifecycle_ipc_command_contract(
    method_name, command, expected_state
):
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.return_value = {"status": expected_state}

    getattr(backend, method_name)()

    backend.ipc_client.request.assert_called_once_with(
        command, {}, timeout=5
    )


def test_backend_lifecycle_rejects_unexpected_worker_state():
    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.return_value = {"status": "awake"}

    with pytest.raises(BackendUnavailableError, match="unexpected sleep response"):
        backend.sleep_model()


@pytest.mark.parametrize(
    ("failure", "expected_exception", "message"),
    [
        ("remote", "request", "sleep failed"),
        ("timeout", "timeout", "timed out"),
    ],
)
def test_backend_lifecycle_reports_remote_and_timeout_failures(
    failure, expected_exception, message
):
    from vramd.inference.base import InferenceRequestError, InferenceTimeoutError
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCRemoteError, WorkerIPCTimeout

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = (
        WorkerIPCRemoteError("sleep failed", code="sleep_failed")
        if failure == "remote"
        else WorkerIPCTimeout("timed out")
    )
    exception = InferenceRequestError if expected_exception == "request" else InferenceTimeoutError

    with pytest.raises(exception, match=message):
        backend.sleep_model()


def test_backend_lifecycle_reports_disconnected_worker():
    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCUnavailable

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = WorkerIPCUnavailable("peer closed")

    with pytest.raises(BackendUnavailableError, match="Could not communicate with the llama.cpp worker"):
        backend.wake_model()


def test_worker_stop_keeps_state_when_process_group_does_not_exit(
    worker, monkeypatch
):
    from vramd.worker.process import WorkerProcess, WorkerShutdownError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    process = worker.process
    backend = worker.backend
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
    assert worker.port is None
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
    backend = worker.backend
    monkeypatch.setattr(WorkerProcess, "_send_signal", staticmethod(Mock()))
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: True),
    )

    worker.stop()

    backend.shutdown.assert_called_once_with()
    backend.close.assert_called()
    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is None
    assert worker.backend is None
    assert worker.port is None
    assert worker.model_state == "unloaded"



def test_worker_start_captures_server_output_in_configured_log(
    tmp_path, monkeypatch
):
    import subprocess
    from types import SimpleNamespace
    from unittest.mock import Mock

    from vramd.worker.process import WorkerProcess

    config = SimpleNamespace(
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
        lambda config, ipc_client: backend,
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
    assert "llama.cpp worker launch" in log_path.read_text()
    assert len(popen_kwargs["pass_fds"]) == 2
    assert popen_kwargs["env"]["VRAMD_CONTROL_FD"] == str(popen_kwargs["pass_fds"][0])
    assert popen_kwargs["env"]["VRAMD_CANCEL_FD"] == str(popen_kwargs["pass_fds"][1])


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
        context_size=2048,
        parallel_requests=1,
        threads=4,
        kv_cache_placement="gpu",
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
        estimated_vram_mb=999,
        feasible=False,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=False)
    )
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    with pytest.raises(RuntimeError, match="not feasible"):
        controller.prepare_model_for_inference(
            "example", budget, gpu="auto", force=True
        )

    assert controller.select_model_configuration.call_count == 2
    retained_check, replacement_check = (
        item.kwargs
        for item in controller.select_model_configuration.call_args_list
    )
    assert retained_check == {
        "name": "example",
        "budget": budget,
        "gpu": "auto",
        "context_size": None,
        "parallel_requests": 1,
        "threads": None,
    }
    assert replacement_check == {
        "name": "example",
        "budget": budget,
        "gpu": "auto",
        "threads": 4,
    }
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


def test_mmproj_worker_sleep_refusal_quarantines_and_fully_unloads_worker(worker):
    from threading import RLock
    from unittest.mock import Mock

    from vramd.core.lifecycle import LifecycleController
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCRemoteError

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = WorkerIPCRemoteError(
        "model sleep is unavailable; unload the worker", code="sleep_unavailable"
    )
    worker._backend = backend

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle._active_model = "vision-model"
    lifecycle.worker = worker
    lifecycle.shutdown = Mock()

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
        worker_max_parallel_requests=1,
    )
    cpu_command = backend.build_command(
        model, gpu_layers=0, mmproj_path=mmproj
    )
    gpu_command = backend.build_command(
        model, gpu_layers=1, mmproj_path=mmproj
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



def test_model_configuration_uses_llama_cpp_fit_estimate_to_reduce_auto_gpu_layers(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "vision.gguf"
    model_path.write_bytes(b"model")
    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )

    def estimate(gpu_layers, vram, ram):
        return ModelMemoryEstimate(
            mode="gpu" if gpu_layers == 33 else "hybrid",
            gpu_layers=gpu_layers,
            total_layers=33,
            context_size=2048,
            effective_context_size=2048,
            parallel_requests=1,
            estimated_ram_mb=ram,
            estimated_vram_mb=vram,
            estimated_kv_ram_mb=0,
            estimated_kv_vram_mb=64,
            estimated_auxiliary_ram_mb=0,
            estimated_auxiliary_vram_mb=644,
            estimated_recurrent_ram_mb=0,
            estimated_recurrent_vram_mb=50,
            kv_cache_estimated=True,
            recurrent_state_estimated=True,
            available_ram_mb=3584,
            available_vram_mb=3445,
            feasible=True,
            warnings=[],
        )

    full = estimate(33, 3330, 497)
    hybrid = estimate(20, 2500, 900)
    controller.layer_selector.select.side_effect = [full, hybrid]
    controller.config = SimpleNamespace(
        gpu_offload="auto",
        allow_gpu_overcommit=False,
        gpu_enabled=True,
        threads=4,
    )

    class FakeLlamaEstimator:
        def __init__(self):
            self.results = iter((
                {
                    "available": True,
                    "estimated_ram_mb": 543,
                    "estimated_vram_mb": 4059,
                    "warnings": [],
                },
                {
                    "available": True,
                    "estimated_ram_mb": 900,
                    "estimated_vram_mb": 3300,
                    "warnings": [],
                },
            ))

        def estimate(self, *args, **kwargs):
            return next(self.results)

    controller.llama_cpp_estimator = FakeLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=139,
        available_vram_mb=3957,
        allocatable_vram_mb=3445,
        total_ram_mb=9900,
        available_ram_mb=5600,
        allocatable_ram_mb=3584,
        gpu_allowed=True,
        warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is hybrid
    assert result.gpu_layers == 20
    assert result.estimated_vram_mb == 3300
    assert result.estimated_ram_mb == 900
    assert result.available_vram_mb == budget.allocatable_vram_mb
    assert result.feasible is True
    assert result.llama_cpp["estimated_vram_mb"] == 3300
    assert len(controller.layer_selector.select.call_args_list) == 2
    adjusted_budget = controller.layer_selector.select.call_args_list[1].kwargs["budget"]
    assert adjusted_budget.allocatable_vram_mb < budget.allocatable_vram_mb
    assert any("higher placement" in warning for warning in result.warnings)


def test_model_configuration_rejects_explicit_gpu_when_llama_fit_estimate_exceeds_budget(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    controller.layer_selector.select.return_value = ModelMemoryEstimate(
        mode="gpu", gpu_layers=33, total_layers=33,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=497, estimated_vram_mb=2685,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=64,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=50,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3584, available_vram_mb=3445,
        feasible=True, warnings=[],
    )
    controller.config = SimpleNamespace(
        gpu_offload="max", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class FakeLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": True,
                "estimated_ram_mb": 519,
                "estimated_vram_mb": 4059,
                "warnings": [],
            }

    controller.llama_cpp_estimator = FakeLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=139, available_vram_mb=3957,
        allocatable_vram_mb=3445, total_ram_mb=9900, available_ram_mb=5600,
        allocatable_ram_mb=3584, gpu_allowed=True, warnings=[],
    )

    with pytest.raises(RuntimeError, match="llama.cpp no-allocation estimate exceeds"):
        controller.select_model_configuration("vision-model", budget, gpu="max")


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
    wait_results = iter((False, False, True))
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
    wait_results = iter((False, False, False))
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
    assert worker.port is None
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
    assert worker.port is None


def _startup_failure_worker_config():
    """Return the minimal worker configuration used by startup mocks."""
    from pathlib import Path
    from types import SimpleNamespace

    return SimpleNamespace(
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
        lambda config, ipc_client: backend,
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
        lambda config, ipc_client: backend,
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
    assert worker.port is None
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
        WorkerShutdownError, match="Failed to completely stop the llama.cpp worker"
    ):
        worker.stop()

    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is process
    assert worker.backend is not None
    assert worker.port is None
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


def test_worker_stop_closes_busy_ipc_channel_without_waiting(worker):
    from vramd.inference.base import BackendUnavailableError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    worker.backend.is_ready.return_value = True
    backend = worker.backend
    backend.shutdown.side_effect = BackendUnavailableError(
        "Worker IPC channel is busy with another operation."
    )
    worker._wait_for_process_group_exit = Mock(return_value=True)

    worker.stop()

    backend.shutdown.assert_called_once_with()
    backend.close.assert_called()
    assert worker.process is None



def test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker(
    controller, worker, tmp_path
):
    """A retained MTMD/projector reconstruction failure must replace its worker."""
    from vramd.worker.pool import WorkerPool

    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "metadata": {},
        "mmproj_compatibility": "structurally_compatible_unverified",
    }
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=500,
        feasible=True,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    controller.cache.list_cached.return_value = [{"name": "example"}]

    worker._model_state = "sleeping"
    worker.backend.wake_model.side_effect = RuntimeError(
        "MTMD projector reconstruction failed"
    )
    quarantined_at_stop = []

    def stop_quarantined_worker():
        quarantined_at_stop.append(worker.is_quarantined)
        worker._clear_state()

    worker.stop = Mock(side_effect=stop_quarantined_worker)

    pool = WorkerPool(lambda: worker)
    pool.add("example", worker)
    controller.worker_pool = pool
    controller.worker = worker
    controller._load_with_recovery = Mock(return_value=object())
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    backend = controller.prepare_model_for_inference(
        "example", budget, gpu="auto"
    )

    assert backend is controller._load_with_recovery.return_value
    assert quarantined_at_stop == [True]
    assert worker.model_state == "unloaded"
    worker.stop.assert_called_once_with()
    assert pool.get("example") is None
    controller.cache.unload.assert_called_once_with("example")
    controller._load_with_recovery.assert_called_once_with(
        name="example", budget=budget, gpu="auto", parallel_requests=1,
        kv_cache_placement="gpu"
    )



def test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping(
    controller, worker, tmp_path
):
    """Do not release the mapping or start a replacement if worker stop fails."""
    from vramd.worker.pool import WorkerPool

    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "metadata": {},
        "mmproj_compatibility": "structurally_compatible_unverified",
    }
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=500,
        feasible=True,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    controller.cache.list_cached.return_value = [{"name": "example"}]

    worker._model_state = "sleeping"
    worker.backend.wake_model.side_effect = RuntimeError(
        "MTMD projector reconstruction failed"
    )
    worker.stop = Mock(
        side_effect=RuntimeError("process group remains tracked")
    )

    pool = WorkerPool(lambda: worker)
    pool.add("example", worker)
    controller.worker_pool = pool
    controller.worker = worker
    controller._load_with_recovery = Mock(return_value=object())
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.prepare_model_for_inference(
            "example", budget, gpu="auto"
        )

    assert worker.is_quarantined is True
    assert pool.get("example") is worker
    controller.cache.unload.assert_not_called()
    controller._load_with_recovery.assert_not_called()



def test_model_configuration_keeps_primary_admission_when_fit_estimate_unavailable(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class UnavailableLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": False,
                "estimated_ram_mb": None,
                "estimated_vram_mb": None,
                "warnings": ["fit helper timed out"],
            }

    controller.llama_cpp_estimator = UnavailableLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.llama_cpp["available"] is False
    assert any("fit helper timed out" in warning for warning in result.warnings)


def test_model_configuration_uses_max_not_sum_when_fit_estimate_is_lower(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class LowerLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": True,
                "estimated_ram_mb": 400,
                "estimated_vram_mb": 900,
                "warnings": [],
            }

    controller.llama_cpp_estimator = LowerLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.llama_cpp["estimated_ram_mb"] == 400
    assert result.llama_cpp["estimated_vram_mb"] == 900
    assert result.warnings == []


def test_model_configuration_retains_primary_projector_allowance_when_fit_row_missing(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    projector_path = tmp_path / "mmproj-vision.gguf"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector-bytes")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=projector_path
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=250,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class FitWithoutProjectorRow:
        def estimate(self, *args, **kwargs):
            assert kwargs["mmproj_path"] == projector_path
            return {
                "available": True,
                "estimated_ram_mb": 400,
                "estimated_vram_mb": 900,
                "projector_included": False,
                "projector_estimated_ram_mb": None,
                "projector_estimated_vram_mb": None,
                "warnings": [
                    "fit helper omitted MMProj row; primary projector file-size allowance retained"
                ],
            }

    controller.llama_cpp_estimator = FitWithoutProjectorRow()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.estimated_auxiliary_vram_mb == 250
    assert result.llama_cpp["projector_included"] is False
    assert any("primary projector file-size allowance retained" in warning
               for warning in result.warnings)



def test_multimodal_profile_headroom_is_applied_to_retained_wake_and_preserved(
    controller,
):
    configure_retained_wake_admission(controller)
    controller._model_multimodal_admission = {
        "example": {
            "profile_id": "vision-v1",
            "additional_vram_headroom_mb": 128,
            "gpu_layers": 4,
        }
    }
    controller.resolve_multimodal_admission_profile = Mock(return_value={
        "profile_id": "vision-v1",
        "additional_vram_headroom_mb": 128,
        "gpu_layers": 4,
    })
    # Recheck the retained launch-time placement against the profile-adjusted budget.
    controller.select_model_configuration = Mock(return_value=SimpleNamespace(
        feasible=True,
        gpu_layers=4,
    ))
    budget = ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=1000,
        available_vram_mb=3096,
        allocatable_vram_mb=700,
        total_ram_mb=16384,
        available_ram_mb=8192,
        allocatable_ram_mb=4096,
        gpu_allowed=True,
        warnings=[],
    )

    backend = controller.prepare_model_for_inference(
        "example",
        budget,
        multimodal_admission_profile_id="vision-v1",
        additional_vram_headroom_mb=128,
        multimodal_admission_gpu_layers=4,
    )

    assert backend is controller.worker.backend
    controller.select_model_configuration.assert_called_once()
    admission_args, admission_kwargs = (
        controller.select_model_configuration.call_args
    )
    assert admission_args[0] == "example"
    assert admission_args[1].allocatable_vram_mb == 572
    assert admission_kwargs["exact_gpu_layers"] == 4
    assert budget.allocatable_vram_mb == 700
    assert controller._model_multimodal_admission["example"] == {
        "profile_id": "vision-v1",
        "additional_vram_headroom_mb": 128,
        "gpu_layers": 4,
    }
    controller.worker.wake_model.assert_called_once_with()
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
    instance.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    instance._process = Mock()
    instance._process.poll.return_value = None
    instance._backend = Mock()
    instance._model_state = "awake"
    instance._quarantined = False
    instance._gpu_layers = 4
    instance._context_event_executor = None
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


def test_worker_command_disables_native_idle_sleep_and_has_no_http_listener(tmp_path):
    from vramd.inference.llama_cpp import LlamaCppBackend

    executable = tmp_path / "llama-server"
    executable.write_text("#!/bin/sh\n")
    executable.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock")

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.config = SimpleNamespace(
        llama_server=str(executable),
        context_size=2048,
        threads=2,
        worker_max_parallel_requests=1,
    )
    command = backend.build_command(model, gpu_layers=4)

    timer_index = command.index("--sleep-idle-seconds")
    assert command[timer_index + 1] == "-1"
    assert "--host" not in command
    assert "--port" not in command
    assert "--api-key-file" not in command


@pytest.mark.parametrize(
    ("method_name", "command", "expected_state"),
    [
        ("sleep_model", "sleep", "sleeping"),
        ("wake_model", "wake", "awake"),
    ],
)
def test_backend_lifecycle_ipc_command_contract(
    method_name, command, expected_state
):
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.return_value = {"status": expected_state}

    getattr(backend, method_name)()

    backend.ipc_client.request.assert_called_once_with(
        command, {}, timeout=5
    )


def test_backend_lifecycle_rejects_unexpected_worker_state():
    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.return_value = {"status": "awake"}

    with pytest.raises(BackendUnavailableError, match="unexpected sleep response"):
        backend.sleep_model()


@pytest.mark.parametrize(
    ("failure", "expected_exception", "message"),
    [
        ("remote", "request", "sleep failed"),
        ("timeout", "timeout", "timed out"),
    ],
)
def test_backend_lifecycle_reports_remote_and_timeout_failures(
    failure, expected_exception, message
):
    from vramd.inference.base import InferenceRequestError, InferenceTimeoutError
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCRemoteError, WorkerIPCTimeout

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = (
        WorkerIPCRemoteError("sleep failed", code="sleep_failed")
        if failure == "remote"
        else WorkerIPCTimeout("timed out")
    )
    exception = InferenceRequestError if expected_exception == "request" else InferenceTimeoutError

    with pytest.raises(exception, match=message):
        backend.sleep_model()


def test_backend_lifecycle_reports_disconnected_worker():
    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCUnavailable

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = WorkerIPCUnavailable("peer closed")

    with pytest.raises(BackendUnavailableError, match="Could not communicate with the llama.cpp worker"):
        backend.wake_model()


def test_worker_stop_keeps_state_when_process_group_does_not_exit(
    worker, monkeypatch
):
    from vramd.worker.process import WorkerProcess, WorkerShutdownError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    process = worker.process
    backend = worker.backend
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
    assert worker.port is None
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
    backend = worker.backend
    monkeypatch.setattr(WorkerProcess, "_send_signal", staticmethod(Mock()))
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: True),
    )

    worker.stop()

    backend.shutdown.assert_called_once_with()
    backend.close.assert_called()
    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is None
    assert worker.backend is None
    assert worker.port is None
    assert worker.model_state == "unloaded"



def test_worker_start_captures_server_output_in_configured_log(
    tmp_path, monkeypatch
):
    import subprocess
    from types import SimpleNamespace
    from unittest.mock import Mock

    from vramd.worker.process import WorkerProcess

    config = SimpleNamespace(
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
        lambda config, ipc_client: backend,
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
    assert "llama.cpp worker launch" in log_path.read_text()
    assert len(popen_kwargs["pass_fds"]) == 2
    assert popen_kwargs["env"]["VRAMD_CONTROL_FD"] == str(popen_kwargs["pass_fds"][0])
    assert popen_kwargs["env"]["VRAMD_CANCEL_FD"] == str(popen_kwargs["pass_fds"][1])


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
        context_size=2048,
        parallel_requests=1,
        threads=4,
        kv_cache_placement="gpu",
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
        estimated_vram_mb=999,
        feasible=False,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=False)
    )
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    with pytest.raises(RuntimeError, match="not feasible"):
        controller.prepare_model_for_inference(
            "example", budget, gpu="auto", force=True
        )

    assert controller.select_model_configuration.call_count == 2
    retained_check, replacement_check = (
        item.kwargs
        for item in controller.select_model_configuration.call_args_list
    )
    assert retained_check == {
        "name": "example",
        "budget": budget,
        "gpu": "auto",
        "context_size": None,
        "parallel_requests": None,
        "threads": None,
        "exact_gpu_layers": None,
    }
    assert replacement_check == {
        "name": "example",
        "budget": budget,
        "gpu": "auto",
        "threads": 4,
    }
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


def test_mmproj_worker_sleep_refusal_quarantines_and_fully_unloads_worker(worker):
    from threading import RLock
    from unittest.mock import Mock

    from vramd.core.lifecycle import LifecycleController
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCRemoteError

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = WorkerIPCRemoteError(
        "model sleep is unavailable; unload the worker", code="sleep_unavailable"
    )
    worker._backend = backend

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle._active_model = "vision-model"
    lifecycle.worker = worker
    lifecycle.shutdown = Mock()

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
        worker_max_parallel_requests=1,
    )
    cpu_command = backend.build_command(
        model, gpu_layers=0, mmproj_path=mmproj
    )
    gpu_command = backend.build_command(
        model, gpu_layers=1, mmproj_path=mmproj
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



def test_model_configuration_uses_llama_cpp_fit_estimate_to_reduce_auto_gpu_layers(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "vision.gguf"
    model_path.write_bytes(b"model")
    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )

    def estimate(gpu_layers, vram, ram):
        return ModelMemoryEstimate(
            mode="gpu" if gpu_layers == 33 else "hybrid",
            gpu_layers=gpu_layers,
            total_layers=33,
            context_size=2048,
            effective_context_size=2048,
            parallel_requests=1,
            estimated_ram_mb=ram,
            estimated_vram_mb=vram,
            estimated_kv_ram_mb=0,
            estimated_kv_vram_mb=64,
            estimated_auxiliary_ram_mb=0,
            estimated_auxiliary_vram_mb=644,
            estimated_recurrent_ram_mb=0,
            estimated_recurrent_vram_mb=50,
            kv_cache_estimated=True,
            recurrent_state_estimated=True,
            available_ram_mb=3584,
            available_vram_mb=3445,
            feasible=True,
            warnings=[],
        )

    full = estimate(33, 3330, 497)
    hybrid = estimate(20, 2500, 900)
    controller.layer_selector.select.side_effect = [full, hybrid]
    controller.config = SimpleNamespace(
        gpu_offload="auto",
        allow_gpu_overcommit=False,
        gpu_enabled=True,
        threads=4,
    )

    class FakeLlamaEstimator:
        def __init__(self):
            self.results = iter((
                {
                    "available": True,
                    "estimated_ram_mb": 543,
                    "estimated_vram_mb": 4059,
                    "warnings": [],
                },
                {
                    "available": True,
                    "estimated_ram_mb": 900,
                    "estimated_vram_mb": 3300,
                    "warnings": [],
                },
            ))

        def estimate(self, *args, **kwargs):
            return next(self.results)

    controller.llama_cpp_estimator = FakeLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=139,
        available_vram_mb=3957,
        allocatable_vram_mb=3445,
        total_ram_mb=9900,
        available_ram_mb=5600,
        allocatable_ram_mb=3584,
        gpu_allowed=True,
        warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is hybrid
    assert result.gpu_layers == 20
    assert result.estimated_vram_mb == 3300
    assert result.estimated_ram_mb == 900
    assert result.available_vram_mb == budget.allocatable_vram_mb
    assert result.feasible is True
    assert result.llama_cpp["estimated_vram_mb"] == 3300
    assert len(controller.layer_selector.select.call_args_list) == 2
    adjusted_budget = controller.layer_selector.select.call_args_list[1].kwargs["budget"]
    assert adjusted_budget.allocatable_vram_mb < budget.allocatable_vram_mb
    assert any("higher placement" in warning for warning in result.warnings)


def test_model_configuration_rejects_explicit_gpu_when_llama_fit_estimate_exceeds_budget(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    controller.layer_selector.select.return_value = ModelMemoryEstimate(
        mode="gpu", gpu_layers=33, total_layers=33,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=497, estimated_vram_mb=2685,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=64,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=50,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3584, available_vram_mb=3445,
        feasible=True, warnings=[],
    )
    controller.config = SimpleNamespace(
        gpu_offload="max", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class FakeLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": True,
                "estimated_ram_mb": 519,
                "estimated_vram_mb": 4059,
                "warnings": [],
            }

    controller.llama_cpp_estimator = FakeLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=139, available_vram_mb=3957,
        allocatable_vram_mb=3445, total_ram_mb=9900, available_ram_mb=5600,
        allocatable_ram_mb=3584, gpu_allowed=True, warnings=[],
    )

    with pytest.raises(RuntimeError, match="llama.cpp no-allocation estimate exceeds"):
        controller.select_model_configuration("vision-model", budget, gpu="max")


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
    wait_results = iter((False, False, True))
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
    wait_results = iter((False, False, False))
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
    assert worker.port is None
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
    assert worker.port is None


def _startup_failure_worker_config():
    """Return the minimal worker configuration used by startup mocks."""
    from pathlib import Path
    from types import SimpleNamespace

    return SimpleNamespace(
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
        lambda config, ipc_client: backend,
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
        lambda config, ipc_client: backend,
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
    assert worker.port is None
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
        WorkerShutdownError, match="Failed to completely stop the llama.cpp worker"
    ):
        worker.stop()

    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is process
    assert worker.backend is not None
    assert worker.port is None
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


def test_worker_stop_closes_busy_ipc_channel_without_waiting(worker):
    from vramd.inference.base import BackendUnavailableError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    worker.backend.is_ready.return_value = True
    backend = worker.backend
    backend.shutdown.side_effect = BackendUnavailableError(
        "Worker IPC channel is busy with another operation."
    )
    worker._wait_for_process_group_exit = Mock(return_value=True)

    worker.stop()

    backend.shutdown.assert_called_once_with()
    backend.close.assert_called()
    assert worker.process is None



def test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker(
    controller, worker, tmp_path
):
    """A retained MTMD/projector reconstruction failure must replace its worker."""
    from vramd.worker.pool import WorkerPool

    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "metadata": {},
        "mmproj_compatibility": "structurally_compatible_unverified",
    }
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=500,
        feasible=True,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    controller.cache.list_cached.return_value = [{"name": "example"}]

    worker._model_state = "sleeping"
    worker.backend.wake_model.side_effect = RuntimeError(
        "MTMD projector reconstruction failed"
    )
    quarantined_at_stop = []

    def stop_quarantined_worker():
        quarantined_at_stop.append(worker.is_quarantined)
        worker._clear_state()

    worker.stop = Mock(side_effect=stop_quarantined_worker)

    pool = WorkerPool(lambda: worker)
    pool.add("example", worker)
    controller.worker_pool = pool
    controller.worker = worker
    controller._load_with_recovery = Mock(return_value=object())
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    backend = controller.prepare_model_for_inference(
        "example", budget, gpu="auto"
    )

    assert backend is controller._load_with_recovery.return_value
    assert quarantined_at_stop == [True]
    assert worker.model_state == "unloaded"
    worker.stop.assert_called_once_with()
    assert pool.get("example") is None
    controller.cache.unload.assert_called_once_with("example")
    controller._load_with_recovery.assert_called_once_with(
        name="example", budget=budget, gpu="auto",
        kv_cache_placement="gpu"
    )



def test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping(
    controller, worker, tmp_path
):
    """Do not release the mapping or start a replacement if worker stop fails."""
    from vramd.worker.pool import WorkerPool

    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "metadata": {},
        "mmproj_compatibility": "structurally_compatible_unverified",
    }
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=500,
        feasible=True,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    controller.cache.list_cached.return_value = [{"name": "example"}]

    worker._model_state = "sleeping"
    worker.backend.wake_model.side_effect = RuntimeError(
        "MTMD projector reconstruction failed"
    )
    worker.stop = Mock(
        side_effect=RuntimeError("process group remains tracked")
    )

    pool = WorkerPool(lambda: worker)
    pool.add("example", worker)
    controller.worker_pool = pool
    controller.worker = worker
    controller._load_with_recovery = Mock(return_value=object())
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.prepare_model_for_inference(
            "example", budget, gpu="auto"
        )

    assert worker.is_quarantined is True
    assert pool.get("example") is worker
    controller.cache.unload.assert_not_called()
    controller._load_with_recovery.assert_not_called()



def test_model_configuration_keeps_primary_admission_when_fit_estimate_unavailable(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class UnavailableLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": False,
                "estimated_ram_mb": None,
                "estimated_vram_mb": None,
                "warnings": ["fit helper timed out"],
            }

    controller.llama_cpp_estimator = UnavailableLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.llama_cpp["available"] is False
    assert any("fit helper timed out" in warning for warning in result.warnings)


def test_model_configuration_uses_max_not_sum_when_fit_estimate_is_lower(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class LowerLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": True,
                "estimated_ram_mb": 400,
                "estimated_vram_mb": 900,
                "warnings": [],
            }

    controller.llama_cpp_estimator = LowerLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.llama_cpp["estimated_ram_mb"] == 400
    assert result.llama_cpp["estimated_vram_mb"] == 900
    assert result.warnings == []


def test_model_configuration_retains_primary_projector_allowance_when_fit_row_missing(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    projector_path = tmp_path / "mmproj-vision.gguf"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector-bytes")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=projector_path
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=250,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class FitWithoutProjectorRow:
        def estimate(self, *args, **kwargs):
            assert kwargs["mmproj_path"] == projector_path
            return {
                "available": True,
                "estimated_ram_mb": 400,
                "estimated_vram_mb": 900,
                "projector_included": False,
                "projector_estimated_ram_mb": None,
                "projector_estimated_vram_mb": None,
                "warnings": [
                    "fit helper omitted MMProj row; primary projector file-size allowance retained"
                ],
            }

    controller.llama_cpp_estimator = FitWithoutProjectorRow()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.estimated_auxiliary_vram_mb == 250
    assert result.llama_cpp["projector_included"] is False
    assert any("primary projector file-size allowance retained" in warning
               for warning in result.warnings)



def test_multimodal_profile_headroom_is_applied_to_retained_wake_and_preserved(
    controller,
):
    configure_retained_wake_admission(controller)
    controller._model_multimodal_admission = {
        "example": {
            "profile_id": "vision-v1",
            "additional_vram_headroom_mb": 128,
            "gpu_layers": 4,
        }
    }
    controller.resolve_multimodal_admission_profile = Mock(return_value={
        "profile_id": "vision-v1",
        "additional_vram_headroom_mb": 128,
        "gpu_layers": 4,
    })
    # Retained placement was admitted when this Worker was created.
    # A new snapshot must not force a different placement or a reload.
    controller.select_model_configuration = Mock(return_value=SimpleNamespace(
        feasible=False,
        gpu_layers=0,
    ))
    budget = ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=1000,
        available_vram_mb=3096,
        allocatable_vram_mb=700,
        total_ram_mb=16384,
        available_ram_mb=8192,
        allocatable_ram_mb=4096,
        gpu_allowed=True,
        warnings=[],
    )

    backend = controller.prepare_model_for_inference(
        "example",
        budget,
        multimodal_admission_profile_id="vision-v1",
        additional_vram_headroom_mb=128,
        multimodal_admission_gpu_layers=4,
    )

    assert backend is controller.worker.backend
    controller.select_model_configuration.assert_not_called()
    assert budget.allocatable_vram_mb == 700
    assert controller._model_multimodal_admission["example"] == {
        "profile_id": "vision-v1",
        "additional_vram_headroom_mb": 128,
        "gpu_layers": 4,
    }
    controller.worker.wake_model.assert_called_once_with()
    controller.worker.is_running = False
    controller.worker.process = Mock()
    controller.worker.stop = Mock()

    controller.sleep_active_model_for_switch("next-model")

    controller.worker.stop.assert_called_once_with()
    assert controller._active_model is None
    assert controller.worker is None
    controller.cache.unload.assert_not_called()


def test_model_switch_preserves_dead_worker_identity_when_reaping_fails(controller):
    controller.worker.is_running = False
    controller.worker.process = Mock()
    controller.worker.stop = Mock(
        side_effect=RuntimeError("process group remains tracked")
    )

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.sleep_active_model_for_switch("next-model")

    assert controller._active_model == "example"
    assert controller.worker is not None
    controller.cache.unload.assert_not_called()


def test_model_switch_clears_missing_active_worker_before_admission(controller):
    controller.worker = None

    controller.sleep_active_model_for_switch("next-model")

    assert controller._active_model is None
    assert controller._active_gpu_layers is None
    assert controller._active_gpu_policy is None
    assert controller.worker is None


def test_prepare_same_retained_model_wakes_worker_without_reload(controller):
    configure_retained_wake_admission(controller)
    controller.shutdown = Mock()
    controller._load_with_recovery = Mock()
    estimate = SimpleNamespace(estimated_vram_mb=500, feasible=True)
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
    configure_retained_wake_admission(controller)
    estimate = SimpleNamespace(estimated_vram_mb=500, feasible=True)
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
        name="example", budget=budget, gpu="auto", context_size=2048,
        parallel_requests=1, threads=4, kv_cache_placement="gpu"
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
    instance.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    instance._process = Mock()
    instance._process.poll.return_value = None
    instance._backend = Mock()
    instance._model_state = "awake"
    instance._quarantined = False
    instance._gpu_layers = 4
    instance._context_event_executor = None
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


def test_worker_command_disables_native_idle_sleep_and_has_no_http_listener(tmp_path):
    from vramd.inference.llama_cpp import LlamaCppBackend

    executable = tmp_path / "llama-server"
    executable.write_text("#!/bin/sh\n")
    executable.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"mock")

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.config = SimpleNamespace(
        llama_server=str(executable),
        context_size=2048,
        threads=2,
        worker_max_parallel_requests=1,
    )
    command = backend.build_command(model, gpu_layers=4)

    timer_index = command.index("--sleep-idle-seconds")
    assert command[timer_index + 1] == "-1"
    assert "--host" not in command
    assert "--port" not in command
    assert "--api-key-file" not in command


@pytest.mark.parametrize(
    ("method_name", "command", "expected_state"),
    [
        ("sleep_model", "sleep", "sleeping"),
        ("wake_model", "wake", "awake"),
    ],
)
def test_backend_lifecycle_ipc_command_contract(
    method_name, command, expected_state
):
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.return_value = {"status": expected_state}

    getattr(backend, method_name)()

    backend.ipc_client.request.assert_called_once_with(
        command, {}, timeout=5
    )


def test_backend_lifecycle_rejects_unexpected_worker_state():
    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.return_value = {"status": "awake"}

    with pytest.raises(BackendUnavailableError, match="unexpected sleep response"):
        backend.sleep_model()


@pytest.mark.parametrize(
    ("failure", "expected_exception", "message"),
    [
        ("remote", "request", "sleep failed"),
        ("timeout", "timeout", "timed out"),
    ],
)
def test_backend_lifecycle_reports_remote_and_timeout_failures(
    failure, expected_exception, message
):
    from vramd.inference.base import InferenceRequestError, InferenceTimeoutError
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCRemoteError, WorkerIPCTimeout

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = (
        WorkerIPCRemoteError("sleep failed", code="sleep_failed")
        if failure == "remote"
        else WorkerIPCTimeout("timed out")
    )
    exception = InferenceRequestError if expected_exception == "request" else InferenceTimeoutError

    with pytest.raises(exception, match=message):
        backend.sleep_model()


def test_backend_lifecycle_reports_disconnected_worker():
    from vramd.inference.base import BackendUnavailableError
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCUnavailable

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = WorkerIPCUnavailable("peer closed")

    with pytest.raises(BackendUnavailableError, match="Could not communicate with the llama.cpp worker"):
        backend.wake_model()


def test_worker_stop_keeps_state_when_process_group_does_not_exit(
    worker, monkeypatch
):
    from vramd.worker.process import WorkerProcess, WorkerShutdownError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    process = worker.process
    backend = worker.backend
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
    assert worker.port is None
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
    backend = worker.backend
    monkeypatch.setattr(WorkerProcess, "_send_signal", staticmethod(Mock()))
    monkeypatch.setattr(
        WorkerProcess,
        "_wait_for_process_group_exit",
        classmethod(lambda cls, proc, timeout: True),
    )

    worker.stop()

    backend.shutdown.assert_called_once_with()
    backend.close.assert_called()
    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is None
    assert worker.backend is None
    assert worker.port is None
    assert worker.model_state == "unloaded"



def test_worker_start_captures_server_output_in_configured_log(
    tmp_path, monkeypatch
):
    import subprocess
    from types import SimpleNamespace
    from unittest.mock import Mock

    from vramd.worker.process import WorkerProcess

    config = SimpleNamespace(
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
        lambda config, ipc_client: backend,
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
    assert "llama.cpp worker launch" in log_path.read_text()
    assert len(popen_kwargs["pass_fds"]) == 2
    assert popen_kwargs["env"]["VRAMD_CONTROL_FD"] == str(popen_kwargs["pass_fds"][0])
    assert popen_kwargs["env"]["VRAMD_CANCEL_FD"] == str(popen_kwargs["pass_fds"][1])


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
        context_size=2048,
        parallel_requests=1,
        threads=4,
        kv_cache_placement="gpu",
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
        estimated_vram_mb=999,
        feasible=False,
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
        "example",
        budget,
        gpu="auto",
        context_size=2048,
        parallel_requests=1,
        threads=4,
        kv_cache_placement="gpu",
        exact_gpu_layers=4,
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


def test_mmproj_worker_sleep_refusal_quarantines_and_fully_unloads_worker(worker):
    from threading import RLock
    from unittest.mock import Mock

    from vramd.core.lifecycle import LifecycleController
    from vramd.inference.llama_cpp import LlamaCppBackend
    from vramd.worker.ipc import WorkerIPCRemoteError

    backend = LlamaCppBackend.__new__(LlamaCppBackend)
    backend.request_timeout = 5
    backend.ipc_client = Mock()
    backend.ipc_client.request.side_effect = WorkerIPCRemoteError(
        "model sleep is unavailable; unload the worker", code="sleep_unavailable"
    )
    worker._backend = backend

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle._active_model = "vision-model"
    lifecycle.worker = worker
    lifecycle.shutdown = Mock()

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
        worker_max_parallel_requests=1,
    )
    cpu_command = backend.build_command(
        model, gpu_layers=0, mmproj_path=mmproj
    )
    gpu_command = backend.build_command(
        model, gpu_layers=1, mmproj_path=mmproj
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



def test_model_configuration_uses_llama_cpp_fit_estimate_to_reduce_auto_gpu_layers(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "vision.gguf"
    model_path.write_bytes(b"model")
    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )

    def estimate(gpu_layers, vram, ram):
        return ModelMemoryEstimate(
            mode="gpu" if gpu_layers == 33 else "hybrid",
            gpu_layers=gpu_layers,
            total_layers=33,
            context_size=2048,
            effective_context_size=2048,
            parallel_requests=1,
            estimated_ram_mb=ram,
            estimated_vram_mb=vram,
            estimated_kv_ram_mb=0,
            estimated_kv_vram_mb=64,
            estimated_auxiliary_ram_mb=0,
            estimated_auxiliary_vram_mb=644,
            estimated_recurrent_ram_mb=0,
            estimated_recurrent_vram_mb=50,
            kv_cache_estimated=True,
            recurrent_state_estimated=True,
            available_ram_mb=3584,
            available_vram_mb=3445,
            feasible=True,
            warnings=[],
        )

    full = estimate(33, 3330, 497)
    hybrid = estimate(20, 2500, 900)
    controller.layer_selector.select.side_effect = [full, hybrid]
    controller.config = SimpleNamespace(
        gpu_offload="auto",
        allow_gpu_overcommit=False,
        gpu_enabled=True,
        threads=4,
    )

    class FakeLlamaEstimator:
        def __init__(self):
            self.results = iter((
                {
                    "available": True,
                    "estimated_ram_mb": 543,
                    "estimated_vram_mb": 4059,
                    "warnings": [],
                },
                {
                    "available": True,
                    "estimated_ram_mb": 900,
                    "estimated_vram_mb": 3300,
                    "warnings": [],
                },
            ))

        def estimate(self, *args, **kwargs):
            return next(self.results)

    controller.llama_cpp_estimator = FakeLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=139,
        available_vram_mb=3957,
        allocatable_vram_mb=3445,
        total_ram_mb=9900,
        available_ram_mb=5600,
        allocatable_ram_mb=3584,
        gpu_allowed=True,
        warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is hybrid
    assert result.gpu_layers == 20
    assert result.estimated_vram_mb == 3300
    assert result.estimated_ram_mb == 900
    assert result.available_vram_mb == budget.allocatable_vram_mb
    assert result.feasible is True
    assert result.llama_cpp["estimated_vram_mb"] == 3300
    assert len(controller.layer_selector.select.call_args_list) == 2
    adjusted_budget = controller.layer_selector.select.call_args_list[1].kwargs["budget"]
    assert adjusted_budget.allocatable_vram_mb < budget.allocatable_vram_mb
    assert any("higher placement" in warning for warning in result.warnings)


def test_model_configuration_rejects_explicit_gpu_when_llama_fit_estimate_exceeds_budget(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    controller.layer_selector.select.return_value = ModelMemoryEstimate(
        mode="gpu", gpu_layers=33, total_layers=33,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=497, estimated_vram_mb=2685,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=64,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=50,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3584, available_vram_mb=3445,
        feasible=True, warnings=[],
    )
    controller.config = SimpleNamespace(
        gpu_offload="max", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class FakeLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": True,
                "estimated_ram_mb": 519,
                "estimated_vram_mb": 4059,
                "warnings": [],
            }

    controller.llama_cpp_estimator = FakeLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=139, available_vram_mb=3957,
        allocatable_vram_mb=3445, total_ram_mb=9900, available_ram_mb=5600,
        allocatable_ram_mb=3584, gpu_allowed=True, warnings=[],
    )

    with pytest.raises(RuntimeError, match="llama.cpp no-allocation estimate exceeds"):
        controller.select_model_configuration("vision-model", budget, gpu="max")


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
    wait_results = iter((False, False, True))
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
    wait_results = iter((False, False, False))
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
    assert worker.port is None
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
    assert worker.port is None


def _startup_failure_worker_config():
    """Return the minimal worker configuration used by startup mocks."""
    from pathlib import Path
    from types import SimpleNamespace

    return SimpleNamespace(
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
        lambda config, ipc_client: backend,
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
        lambda config, ipc_client: backend,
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
    assert worker.port is None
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
        WorkerShutdownError, match="Failed to completely stop the llama.cpp worker"
    ):
        worker.stop()

    process.wait.assert_called_once_with(timeout=0)
    assert worker.process is process
    assert worker.backend is not None
    assert worker.port is None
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


def test_worker_stop_closes_busy_ipc_channel_without_waiting(worker):
    from vramd.inference.base import BackendUnavailableError

    worker.config = SimpleNamespace(
        shutdown_timeout_seconds=0.1,
        force_termination=False,
    )
    worker.backend.is_ready.return_value = True
    backend = worker.backend
    backend.shutdown.side_effect = BackendUnavailableError(
        "Worker IPC channel is busy with another operation."
    )
    worker._wait_for_process_group_exit = Mock(return_value=True)

    worker.stop()

    backend.shutdown.assert_called_once_with()
    backend.close.assert_called()
    assert worker.process is None



def test_mmproj_wake_reconstruction_failure_quarantines_and_reloads_pool_worker(
    controller, worker, tmp_path
):
    """A retained MTMD/projector reconstruction failure must replace its worker."""
    from vramd.worker.pool import WorkerPool

    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "metadata": {},
        "mmproj_compatibility": "structurally_compatible_unverified",
    }
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=500,
        feasible=True,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    controller.cache.list_cached.return_value = [{"name": "example"}]

    worker._model_state = "sleeping"
    worker.backend.wake_model.side_effect = RuntimeError(
        "MTMD projector reconstruction failed"
    )
    quarantined_at_stop = []

    def stop_quarantined_worker():
        quarantined_at_stop.append(worker.is_quarantined)
        worker._clear_state()

    worker.stop = Mock(side_effect=stop_quarantined_worker)

    pool = WorkerPool(lambda: worker)
    pool.add("example", worker)
    controller.worker_pool = pool
    controller.worker = worker
    controller._load_with_recovery = Mock(return_value=object())
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    backend = controller.prepare_model_for_inference(
        "example", budget, gpu="auto"
    )

    assert backend is controller._load_with_recovery.return_value
    assert quarantined_at_stop == [True]
    assert worker.model_state == "unloaded"
    worker.stop.assert_called_once_with()
    assert pool.get("example") is None
    controller.cache.unload.assert_called_once_with("example")
    controller._load_with_recovery.assert_called_once_with(
        name="example", budget=budget, gpu="auto", parallel_requests=1,
        kv_cache_placement="gpu"
    )



def test_mmproj_wake_cleanup_failure_keeps_quarantined_worker_and_mapping(
    controller, worker, tmp_path
):
    """Do not release the mapping or start a replacement if worker stop fails."""
    from vramd.worker.pool import WorkerPool

    projector = tmp_path / "mmproj-vision.gguf"
    projector.write_bytes(b"projector")
    controller.registry.get.return_value = SimpleNamespace(
        mmproj_path=projector
    )
    controller.inspect_model.return_value = {
        "metadata": {},
        "mmproj_compatibility": "structurally_compatible_unverified",
    }
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        estimated_vram_mb=500,
        feasible=True,
    )
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=4)
    )
    controller.cache.list_cached.return_value = [{"name": "example"}]

    worker._model_state = "sleeping"
    worker.backend.wake_model.side_effect = RuntimeError(
        "MTMD projector reconstruction failed"
    )
    worker.stop = Mock(
        side_effect=RuntimeError("process group remains tracked")
    )

    pool = WorkerPool(lambda: worker)
    pool.add("example", worker)
    controller.worker_pool = pool
    controller.worker = worker
    controller._load_with_recovery = Mock(return_value=object())
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=700)

    with pytest.raises(RuntimeError, match="process group remains tracked"):
        controller.prepare_model_for_inference(
            "example", budget, gpu="auto"
        )

    assert worker.is_quarantined is True
    assert pool.get("example") is worker
    controller.cache.unload.assert_not_called()
    controller._load_with_recovery.assert_not_called()



def test_model_configuration_keeps_primary_admission_when_fit_estimate_unavailable(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class UnavailableLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": False,
                "estimated_ram_mb": None,
                "estimated_vram_mb": None,
                "warnings": ["fit helper timed out"],
            }

    controller.llama_cpp_estimator = UnavailableLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.llama_cpp["available"] is False
    assert any("fit helper timed out" in warning for warning in result.warnings)


def test_model_configuration_uses_max_not_sum_when_fit_estimate_is_lower(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    model_path.write_bytes(b"model")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=None
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class LowerLlamaEstimator:
        def estimate(self, *args, **kwargs):
            return {
                "available": True,
                "estimated_ram_mb": 400,
                "estimated_vram_mb": 900,
                "warnings": [],
            }

    controller.llama_cpp_estimator = LowerLlamaEstimator()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.llama_cpp["estimated_ram_mb"] == 400
    assert result.llama_cpp["estimated_vram_mb"] == 900
    assert result.warnings == []


def test_model_configuration_retains_primary_projector_allowance_when_fit_row_missing(
    controller, tmp_path
):
    from vramd.models.estimator import ModelMemoryEstimate
    from vramd.core.budget import ResourceBudget

    model_path = tmp_path / "model.gguf"
    projector_path = tmp_path / "mmproj-vision.gguf"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector-bytes")
    controller.registry.get.return_value = SimpleNamespace(
        path=model_path, mmproj_path=projector_path
    )
    controller.inspect_model.return_value = {
        "architecture": "test",
        "tensor_bytes": 100,
        "metadata": {},
        "tensors": [],
    }
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048, parallel_requests=1, safety_margin=1.0
    )
    primary = ModelMemoryEstimate(
        mode="gpu", gpu_layers=4, total_layers=4,
        context_size=2048, effective_context_size=2048, parallel_requests=1,
        estimated_ram_mb=500, estimated_vram_mb=1200,
        estimated_kv_ram_mb=0, estimated_kv_vram_mb=100,
        estimated_auxiliary_ram_mb=0, estimated_auxiliary_vram_mb=250,
        estimated_recurrent_ram_mb=0, estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True, recurrent_state_estimated=True,
        available_ram_mb=3000, available_vram_mb=2000,
        feasible=True, warnings=[],
    )
    controller.layer_selector.select.return_value = primary
    controller.config = SimpleNamespace(
        gpu_offload="auto", allow_gpu_overcommit=False,
        gpu_enabled=True, threads=4,
    )

    class FitWithoutProjectorRow:
        def estimate(self, *args, **kwargs):
            assert kwargs["mmproj_path"] == projector_path
            return {
                "available": True,
                "estimated_ram_mb": 400,
                "estimated_vram_mb": 900,
                "projector_included": False,
                "projector_estimated_ram_mb": None,
                "projector_estimated_vram_mb": None,
                "warnings": [
                    "fit helper omitted MMProj row; primary projector file-size allowance retained"
                ],
            }

    controller.llama_cpp_estimator = FitWithoutProjectorRow()
    budget = ResourceBudget(
        total_vram_mb=4096, used_vram_mb=100, available_vram_mb=3996,
        allocatable_vram_mb=2000, total_ram_mb=8192, available_ram_mb=4096,
        allocatable_ram_mb=3000, gpu_allowed=True, warnings=[],
    )

    result = controller.select_model_configuration(
        "vision-model", budget, gpu="auto"
    )

    assert result is primary
    assert result.feasible is True
    assert result.estimated_ram_mb == 500
    assert result.estimated_vram_mb == 1200
    assert result.estimated_auxiliary_vram_mb == 250
    assert result.llama_cpp["projector_included"] is False
    assert any("primary projector file-size allowance retained" in warning
               for warning in result.warnings)



def test_multimodal_profile_headroom_is_applied_to_retained_wake_and_preserved(
    controller,
):
    configure_retained_wake_admission(controller)
    controller._model_multimodal_admission = {
        "example": {
            "profile_id": "vision-v1",
            "additional_vram_headroom_mb": 128,
            "gpu_layers": 4,
        }
    }
    controller.resolve_multimodal_admission_profile = Mock(return_value={
        "profile_id": "vision-v1",
        "additional_vram_headroom_mb": 128,
        "gpu_layers": 4,
    })
    # Recheck the retained launch-time placement against the profile-adjusted budget.
    controller.select_model_configuration = Mock(return_value=SimpleNamespace(
        feasible=True,
        gpu_layers=4,
    ))
    budget = ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=1000,
        available_vram_mb=3096,
        allocatable_vram_mb=700,
        total_ram_mb=16384,
        available_ram_mb=8192,
        allocatable_ram_mb=4096,
        gpu_allowed=True,
        warnings=[],
    )

    backend = controller.prepare_model_for_inference(
        "example",
        budget,
        multimodal_admission_profile_id="vision-v1",
        additional_vram_headroom_mb=128,
        multimodal_admission_gpu_layers=4,
    )

    assert backend is controller.worker.backend
    controller.select_model_configuration.assert_called_once()
    admission_args, admission_kwargs = (
        controller.select_model_configuration.call_args
    )
    assert admission_args[0] == "example"
    assert admission_args[1].allocatable_vram_mb == 572
    assert admission_kwargs["exact_gpu_layers"] == 4
    assert budget.allocatable_vram_mb == 700
    assert controller._model_multimodal_admission["example"] == {
        "profile_id": "vision-v1",
        "additional_vram_headroom_mb": 128,
        "gpu_layers": 4,
    }
    controller.worker.wake_model.assert_called_once_with()



def test_cpu_only_worker_sleep_and_wake_are_logical_state_transitions(worker):
    worker._gpu_layers = 0
    process = worker.process
    backend = worker.backend

    worker.sleep_model()

    assert worker.model_state == "sleeping"
    assert worker.is_asleep is True
    assert worker.process is process
    backend.sleep_model.assert_not_called()

    worker.wake_model()

    assert worker.model_state == "awake"
    assert worker.process is process
    backend.wake_model.assert_not_called()


def test_lifecycle_accepts_cpu_only_sleep_without_unloading(controller):
    controller.worker.is_asleep = False
    controller.worker.sleep_model = Mock()
    controller.worker.stop = Mock()
    controller._model_gpu_layers = {"example": 0}

    assert controller.sleep_model("example") is True

    controller.worker.sleep_model.assert_called_once_with()
    controller.worker.stop.assert_not_called()
    assert controller.worker.is_quarantined is False



def _shutdown_lifecycle_with_workers(workers, *, sleep_before_unload):
    from threading import RLock
    from vramd.core.lifecycle import LifecycleController

    lifecycle = LifecycleController.__new__(LifecycleController)
    lifecycle._lock = RLock()
    lifecycle.config = SimpleNamespace(sleep_before_unload=sleep_before_unload)
    lifecycle.worker_pool = Mock()
    lifecycle.worker_pool.items.return_value = list(workers.items())
    lifecycle.worker_pool.shutdown_all = Mock()
    lifecycle.worker_pool.remove = Mock()
    lifecycle.worker = None
    lifecycle._active_model = None
    lifecycle._active_gpu_layers = None
    lifecycle._active_gpu_policy = None
    lifecycle._model_gpu_layers = {}
    lifecycle._model_gpu_policy = {}
    lifecycle._model_multimodal_admission = {}
    lifecycle._model_last_used = {}
    lifecycle.cache = Mock()
    return lifecycle


def _shutdown_worker(*, gpu_layers=0, asleep=False, quarantined=False, running=True):
    worker = SimpleNamespace(
        process=object() if running else None,
        is_running=running,
        is_asleep=asleep,
        is_quarantined=quarantined,
        sleep_model=Mock(),
        gpu_layers=gpu_layers,
    )
    return worker


def test_shutdown_sleeps_every_healthy_retained_worker_when_enabled():
    cpu_worker = _shutdown_worker(gpu_layers=0)
    gpu_worker = _shutdown_worker(gpu_layers=4)
    already_asleep = _shutdown_worker(asleep=True)
    quarantined = _shutdown_worker(quarantined=True)
    stopped = _shutdown_worker(running=False)
    lifecycle = _shutdown_lifecycle_with_workers(
        {
            "cpu": cpu_worker,
            "gpu": gpu_worker,
            "asleep": already_asleep,
            "quarantined": quarantined,
            "stopped": stopped,
        },
        sleep_before_unload=True,
    )

    lifecycle.shutdown()

    cpu_worker.sleep_model.assert_called_once_with()
    gpu_worker.sleep_model.assert_called_once_with()
    already_asleep.sleep_model.assert_not_called()
    quarantined.sleep_model.assert_not_called()
    stopped.sleep_model.assert_not_called()
    lifecycle.worker_pool.shutdown_all.assert_called_once_with()
    lifecycle.cache.clear.assert_called_once_with()


def test_shutdown_preserves_configured_behavior_when_sleep_before_unload_disabled():
    cpu_worker = _shutdown_worker(gpu_layers=0)
    gpu_worker = _shutdown_worker(gpu_layers=4)
    lifecycle = _shutdown_lifecycle_with_workers(
        {"cpu": cpu_worker, "gpu": gpu_worker},
        sleep_before_unload=False,
    )

    lifecycle.shutdown()

    cpu_worker.sleep_model.assert_not_called()
    gpu_worker.sleep_model.assert_not_called()
    lifecycle.worker_pool.shutdown_all.assert_called_once_with()
