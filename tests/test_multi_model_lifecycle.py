"""Mock-only regressions for retaining multiple model workers."""

from pathlib import Path
from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vramd.core.config import VRAMdConfig
from vramd.core.lifecycle import LifecycleController
from vramd.models.cache import RAMCacheManager
from vramd.worker.pool import WorkerPool


class FakeWorker:
    def __init__(self):
        self.running = False
        self.process = None
        self.backend = None
        self.is_quarantined = False
        self.is_asleep = False
        self.sleep_calls = 0
        self.wake_calls = 0
        self.stop_calls = 0

    @property
    def is_running(self):
        return self.running

    @property
    def model_state(self):
        return "sleeping" if self.is_asleep else "awake" if self.running else "unloaded"

    def sleep_model(self):
        self.sleep_calls += 1
        self.is_asleep = True

    def wake_model(self):
        self.wake_calls += 1
        self.is_asleep = False

    def stop(self):
        self.stop_calls += 1
        self.running = False
        self.process = None
        self.backend = None
        self.is_asleep = False


def make_controller():
    created = []
    def factory():
        worker = FakeWorker()
        created.append(worker)
        return worker

    controller = LifecycleController.__new__(LifecycleController)
    controller._lock = RLock()
    controller.worker_pool = WorkerPool(factory)
    controller.worker = None
    controller.registry = Mock()
    controller.registry.get.return_value = SimpleNamespace(mmproj_path=None)
    controller.cache = Mock()
    controller.cache.list_cached.return_value = []
    controller.metadata_inspector = Mock()
    controller.layer_selector = Mock()
    controller.config = VRAMdConfig(gpu_offload="auto")
    controller._active_model = None
    controller._active_gpu_layers = None
    controller._active_gpu_policy = None
    controller._model_gpu_layers = {}
    controller._model_gpu_policy = {}
    controller.inspect_model = Mock(return_value={})
    return controller, created


def test_model_context_size_prefers_the_retained_workers_actual_configuration():
    controller, _ = make_controller()
    worker = controller._worker_for("alpha")
    worker.running = True
    worker.config = SimpleNamespace(context_size=4096)
    controller._model_context_size = {"alpha": 2048}

    assert controller.get_model_context_size("alpha") == 4096


def test_model_context_size_uses_saved_selection_when_worker_is_not_running():
    controller, _ = make_controller()
    worker = controller._worker_for("alpha")
    worker.running = False
    worker.config = SimpleNamespace(context_size=4096)
    controller._model_context_size = {"alpha": 2048}

    assert controller.get_model_context_size("alpha") == 2048


def test_lifecycle_owns_distinct_stable_worker_per_model():
    controller, created = make_controller()

    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")

    assert alpha is controller._worker_for("alpha")
    assert beta is controller._worker_for("beta")
    assert alpha is not beta
    assert controller.worker_pool.models() == ("alpha", "beta")
    assert len(created) == 2


def test_switching_models_sleeps_previous_worker_before_loading_next():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    alpha.running = True
    alpha.backend = object()
    alpha.is_asleep = False
    controller._active_model = "alpha"
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=3)
    )
    backend = object()
    controller._load_with_recovery = Mock(return_value=backend)
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=1024)

    result = controller.prepare_model_for_inference(
        "beta", budget, gpu="auto"
    )

    assert result is backend
    assert alpha.sleep_calls == 1
    assert alpha.running is True
    assert alpha.is_asleep is True
    assert beta.sleep_calls == 0
    assert controller.active_model == "beta"
    controller._load_with_recovery.assert_called_once_with(
        name="beta",
        budget=budget,
        gpu="auto",
        context_size=2048,
        parallel_requests=1,
        threads=4,
        kv_cache_placement="gpu",
    )


def test_switch_preflight_sleeps_previous_worker_before_budget_snapshot():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    alpha.running = True
    alpha.backend = object()
    controller._active_model = "alpha"

    controller.sleep_active_model_for_switch("beta")

    assert alpha.sleep_calls == 1
    assert alpha.is_asleep is True
    assert alpha.running is True
    assert controller.active_model == "alpha"


def test_switch_preflight_unloads_only_previous_worker_when_sleep_fails():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    alpha.running = True
    alpha.backend = object()
    alpha.sleep_model = Mock(side_effect=RuntimeError("sleep failed"))
    controller._active_model = "alpha"
    controller._unload_model = Mock()

    controller.sleep_active_model_for_switch("beta")

    controller._unload_model.assert_called_once_with("alpha")
    assert beta.stop_calls == 0


def test_switch_preflight_sleeps_cpu_only_worker_without_vmm_operation():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    alpha.running = True
    alpha.backend = object()
    controller._active_model = "alpha"
    controller._model_gpu_layers["alpha"] = 0
    controller._unload_model = Mock()

    controller.sleep_active_model_for_switch("beta")

    assert alpha.sleep_calls == 1
    assert alpha.is_asleep is True
    assert alpha.running is True
    controller._unload_model.assert_not_called()


def test_post_inference_cpu_only_cleanup_sleeps_without_vmm_operation():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    alpha.running = True
    alpha.backend = object()
    controller._model_gpu_layers["alpha"] = 0
    controller._unload_model = Mock()

    result = controller.sleep_model("alpha")

    assert result is True
    assert alpha.sleep_calls == 1
    assert alpha.is_asleep is True
    assert alpha.running is True
    controller._unload_model.assert_not_called()


def test_failed_model_admission_preserves_previous_worker_pointer():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    alpha.running = True
    alpha.process = object()
    alpha.backend = object()
    alpha.is_asleep = True
    controller.worker = alpha
    controller._active_model = "alpha"
    controller.select_model_configuration = Mock(
        side_effect=RuntimeError("no feasible resource configuration")
    )

    try:
        controller.prepare_model_for_inference(
            "beta",
            SimpleNamespace(
                gpu_allowed=False,
                allocatable_vram_mb=0,
                allocatable_ram_mb=128,
            ),
            gpu="auto",
        )
    except RuntimeError as exc:
        assert "no feasible resource configuration" in str(exc)
    else:
        raise AssertionError("infeasible model admission unexpectedly succeeded")

    assert controller.active_model == "alpha"
    assert controller.worker is alpha
    assert controller.worker_pool.get("beta") is None
    assert controller.get_status()["model_state"] == "sleeping"
    assert controller.get_status()["worker_running"] is True


def test_model_list_exposes_worker_placement_and_cache_diagnostics(tmp_path: Path):
    controller, _ = make_controller()
    model_path = tmp_path / "alpha.gguf"
    model_path.write_bytes(b"alpha model")
    model = SimpleNamespace(
        name="alpha",
        path=model_path,
        mmproj_path=None,
        chat_capabilities=None,
        size_bytes=model_path.stat().st_size,
        size_mb=0.01,
    )
    controller.registry.models = {"alpha": model}
    worker = controller._worker_for("alpha")
    worker.running = True
    worker.process = SimpleNamespace(pid=4321)
    worker.backend = object()
    controller._active_model = "alpha"
    controller._model_gpu_layers["alpha"] = 12
    controller._model_gpu_policy["alpha"] = "auto"
    controller.cache.list_cached.return_value = [{
        "name": "alpha",
        "size_bytes": 11,
        "warmed": True,
    }]

    result = controller.list_models()[0]

    assert result["state"] == "running"
    assert result["active"] is True
    assert result["worker_retained"] is True
    assert result["worker_running"] is True
    assert result["worker_tracked"] is True
    assert result["worker_pid"] == 4321
    assert result["cached"] is True
    assert result["cache_size_bytes"] == 11
    assert result["cache_warmed"] is True
    assert result["gpu_layers"] == 12
    assert result["gpu_policy"] == "auto"


def test_memory_pressure_rejection_preserves_sleeping_retained_worker():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    alpha.running = True
    alpha.process = object()
    alpha.backend = object()
    alpha.is_asleep = True
    controller._model_gpu_layers["alpha"] = 8
    controller._model_gpu_policy["alpha"] = "auto"
    controller.layer_selector.estimator.estimate.return_value = SimpleNamespace(
        feasible=False, estimated_vram_mb=500
    )
    controller.cache.list_cached.return_value = [{"name": "alpha"}]
    controller.select_model_configuration = Mock(
        side_effect=RuntimeError("no feasible configuration under RAM/VRAM pressure")
    )

    try:
        controller.prepare_model_for_inference(
            "alpha",
            SimpleNamespace(
                gpu_allowed=False,
                allocatable_vram_mb=0,
                allocatable_ram_mb=64,
            ),
            gpu="auto",
        )
    except RuntimeError as exc:
        assert "no feasible configuration" in str(exc)
    else:
        raise AssertionError("resource-pressure admission unexpectedly succeeded")

    assert controller.worker_pool.get("alpha") is alpha
    assert alpha.is_running is True
    assert alpha.is_asleep is True
    assert alpha.stop_calls == 0
    controller.cache.unload.assert_not_called()


def test_exited_retained_worker_is_cleaned_and_replaced_on_next_load():
    controller, _ = make_controller()
    stale = controller._worker_for("alpha")
    stale.process = object()
    stale.running = False
    stale.backend = object()
    controller.cache.list_cached.return_value = [{"name": "alpha"}]
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=2)
    )
    replacement_backend = object()
    replacement_workers = []

    def load_replacement(*, name, budget, gpu, **worker_options):
        replacement = controller._worker_for(name)
        replacement.running = True
        replacement.process = object()
        replacement.backend = replacement_backend
        replacement_workers.append(replacement)
        return replacement_backend

    controller._load_with_recovery = Mock(side_effect=load_replacement)

    result = controller.prepare_model_for_inference(
        "alpha",
        SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=512),
        gpu="auto",
    )

    assert result is replacement_backend
    assert stale.stop_calls == 1
    assert controller.cache.unload.call_count == 1
    assert replacement_workers
    assert replacement_workers[0] is not stale
    assert controller.worker_pool.get("alpha") is replacement_workers[0]
    assert controller.active_model == "alpha"


def test_unloading_one_model_preserves_other_retained_worker():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    alpha.running = True
    alpha.process = object()
    beta.running = True
    beta.process = object()
    beta.is_asleep = True
    controller.cache.list_cached.return_value = [
        {"name": "alpha"}, {"name": "beta"}
    ]

    controller._unload_model("alpha")

    assert alpha.stop_calls == 1
    assert beta.stop_calls == 0
    assert controller.worker_pool.get("alpha") is None
    assert controller.worker_pool.get("beta") is beta
    controller.cache.unload.assert_called_once_with("alpha")


def test_shutdown_failure_preserves_all_workers_and_ram_mappings():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    alpha.running = True
    alpha.process = object()
    beta.running = True
    beta.process = object()
    controller._active_model = "beta"
    controller.worker = beta
    controller.cache.list_cached.return_value = [
        {"name": "alpha"}, {"name": "beta"}
    ]
    alpha_stop_attempts = 0

    def stop_alpha():
        nonlocal alpha_stop_attempts
        alpha_stop_attempts += 1
        if alpha_stop_attempts == 1:
            raise RuntimeError("process group still alive")
        FakeWorker.stop(alpha)

    def stop_beta():
        FakeWorker.stop(beta)

    alpha.stop = Mock(side_effect=stop_alpha)
    beta.stop = Mock(side_effect=stop_beta)

    try:
        controller.shutdown()
    except RuntimeError as exc:
        assert "Worker pool shutdown failed" in str(exc)
    else:
        raise AssertionError("shutdown unexpectedly discarded failed worker")

    assert controller.worker_pool.get("alpha") is alpha
    assert controller.worker_pool.get("beta") is beta
    assert alpha.process is not None
    assert beta.process is None
    controller.cache.clear.assert_not_called()

    controller.shutdown()

    assert controller.worker_pool.models() == ()
    controller.cache.clear.assert_called_once_with()
    assert controller.active_model is None


def test_ram_cache_can_retain_multiple_model_mappings(tmp_path: Path):
    cache = RAMCacheManager()
    alpha_path = tmp_path / "alpha.gguf"
    beta_path = tmp_path / "beta.gguf"
    alpha_path.write_bytes(b"alpha model")
    beta_path.write_bytes(b"beta model")

    alpha = cache.load("alpha", SimpleNamespace(path=alpha_path))
    beta = cache.load("beta", SimpleNamespace(path=beta_path))

    assert cache.get("alpha") is alpha
    assert cache.get("beta") is beta
    assert {item["name"] for item in cache.list_cached()} == {"alpha", "beta"}

    cache.unload("alpha")
    assert cache.get("beta") is beta
    cache.clear()


def test_switching_back_wakes_retained_model_after_sleeping_current_one():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    alpha.running = True
    alpha.backend = object()
    alpha.is_asleep = True
    beta.running = True
    beta.backend = object()
    beta.is_asleep = False
    controller._active_model = "beta"
    controller._model_gpu_layers["alpha"] = 4
    controller._model_gpu_policy["alpha"] = "auto"
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048,
        parallel_requests=1,
        safety_margin=1.15,
        estimate=Mock(
            return_value=SimpleNamespace(feasible=True, gpu_layers=4)
        ),
    )
    controller.layer_selector.select.return_value = SimpleNamespace(
        feasible=True,
        gpu_layers=4,
    )
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=512)

    result = controller.prepare_model_for_inference(
        "alpha", budget, gpu="auto"
    )

    assert result is alpha.backend
    assert beta.sleep_calls == 1
    assert beta.is_asleep is True
    assert alpha.wake_calls == 1
    assert alpha.is_asleep is False
    assert controller.active_model == "alpha"



def test_retention_limit_evicts_least_recently_used_sleeping_worker():
    controller, _ = make_controller()
    controller.config.max_retained_sleeping_workers = 1
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    for worker in (alpha, beta):
        worker.running = True
        worker.process = object()
        worker.backend = object()
        worker.is_asleep = True
    controller._model_last_used = {"alpha": 10.0, "beta": 20.0}

    evicted = controller._enforce_retained_worker_limit()

    assert evicted == ["alpha"]
    assert controller.worker_pool.get("alpha") is None
    assert controller.worker_pool.get("beta") is beta
    assert beta.running is True
    assert beta.is_asleep is True


def test_retention_limit_never_evicts_an_awake_worker():
    controller, _ = make_controller()
    controller.config.max_retained_sleeping_workers = 0
    sleeping = controller._worker_for("sleeping")
    awake = controller._worker_for("awake")
    sleeping.running = True
    sleeping.process = object()
    sleeping.backend = object()
    sleeping.is_asleep = True
    awake.running = True
    awake.process = object()
    awake.backend = object()
    awake.is_asleep = False

    evicted = controller._enforce_retained_worker_limit()

    assert evicted == ["sleeping"]
    assert controller.worker_pool.get("sleeping") is None
    assert controller.worker_pool.get("awake") is awake
    assert awake.running is True
    assert awake.is_asleep is False


def test_retention_limit_stop_failure_preserves_worker_for_recovery():
    controller, _ = make_controller()
    controller.config.max_retained_sleeping_workers = 0
    worker = controller._worker_for("alpha")
    worker.running = True
    worker.process = object()
    worker.backend = object()
    worker.is_asleep = True
    worker.stop = Mock(side_effect=RuntimeError("stop failed"))

    try:
        controller._enforce_retained_worker_limit()
    except RuntimeError as exc:
        assert "stop failed" in str(exc)
    else:
        raise AssertionError("retention eviction unexpectedly ignored stop failure")

    assert controller.worker_pool.get("alpha") is worker
    assert worker.process is not None
    assert worker.stop.call_count == 1


def test_retention_limit_does_not_evict_when_sleeping_count_is_within_cap():
    controller, _ = make_controller()
    controller.config.max_retained_sleeping_workers = 2
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    for worker in (alpha, beta):
        worker.running = True
        worker.process = object()
        worker.backend = object()
        worker.is_asleep = True

    assert controller._enforce_retained_worker_limit() == []
    assert controller.worker_pool.models() == ("alpha", "beta")



def test_switch_enforces_sleeping_worker_limit_after_sleep_transition():
    controller, _ = make_controller()
    controller.config.max_retained_sleeping_workers = 0
    alpha = controller._worker_for("alpha")
    alpha.running = True
    alpha.process = object()
    alpha.backend = object()
    controller._active_model = "alpha"
    controller._model_gpu_layers["alpha"] = 4
    controller._model_last_used = {"alpha": 1.0}

    controller.sleep_active_model_for_switch("beta")

    assert alpha.sleep_calls == 1
    assert alpha.stop_calls == 1
    assert controller.worker_pool.get("alpha") is None
    assert controller.active_model is None


def test_eviction_failure_does_not_unload_the_worker_just_slept():
    controller, _ = make_controller()
    controller.config.max_retained_sleeping_workers = 0
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    for worker in (alpha, beta):
        worker.running = True
        worker.process = object()
        worker.backend = object()
        worker.is_asleep = False
    beta.is_asleep = True
    beta.stop = Mock(side_effect=RuntimeError("older worker stop failed"))
    controller._active_model = "alpha"
    controller._model_gpu_layers["alpha"] = 4
    controller._model_last_used = {"alpha": 2.0, "beta": 1.0}

    try:
        controller.sleep_active_model_for_switch("next")
    except RuntimeError as exc:
        assert "older worker stop failed" in str(exc)
    else:
        raise AssertionError("failed LRU eviction was ignored")

    assert alpha.is_asleep is True
    assert alpha.running is True
    assert controller.worker_pool.get("alpha") is alpha
    assert controller.worker_pool.get("beta") is beta
    assert beta.process is not None



def test_unload_without_name_releases_only_the_active_worker():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    alpha.running = True
    alpha.process = object()
    beta.running = True
    beta.process = object()
    beta.is_asleep = True
    controller._active_model = "beta"
    controller.worker = beta
    controller.cache.list_cached.return_value = [
        {"name": "alpha"}, {"name": "beta"}
    ]

    result = controller.unload_model()

    assert result == "beta"
    assert alpha.stop_calls == 0
    assert beta.stop_calls == 1
    assert controller.worker_pool.get("alpha") is alpha
    assert controller.worker_pool.get("beta") is None
    controller.cache.unload.assert_called_once_with("beta")
    assert controller.active_model is None


def test_unload_without_name_releases_all_workers_and_mappings_but_keeps_registry():
    controller, _ = make_controller()
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    alpha.running = True
    alpha.process = object()
    beta.running = True
    beta.process = object()
    beta.is_asleep = True
    controller._active_model = "beta"
    controller.worker = beta
    controller.cache.list_cached.return_value = [
        {"name": "alpha"}, {"name": "beta"}
    ]
    controller.registry.models = {"alpha": object(), "beta": object()}

    result = controller.unload_model(all_models=True)

    assert result is None
    assert alpha.stop_calls == 1
    assert beta.stop_calls == 1
    assert controller.worker_pool.models() == ()
    controller.cache.clear.assert_called_once_with()
    assert set(controller.registry.models) == {"alpha", "beta"}
    assert controller.active_model is None


def test_per_model_context_and_threads_are_forwarded_to_worker_creation():
    controller, _ = make_controller()
    controller.select_model_configuration = Mock(
        return_value=SimpleNamespace(feasible=True, gpu_layers=6)
    )
    backend = object()
    controller._load_with_recovery = Mock(return_value=backend)
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=2048)

    result = controller.prepare_model_for_inference(
        "alpha",
        budget,
        gpu="max",
        context_size=8192,
        threads=8,
    )

    assert result is backend
    controller.select_model_configuration.assert_called_once_with(
        name="alpha",
        budget=budget,
        gpu="max",
        context_size=8192,
        parallel_requests=1,
        threads=8,
        kv_cache_placement="gpu",
    )
    controller._load_with_recovery.assert_called_once_with(
        name="alpha",
        budget=budget,
        gpu="max",
        context_size=8192,
        parallel_requests=1,
        threads=8,
        kv_cache_placement="gpu",
    )


def test_retained_worker_rejects_context_or_thread_changes():
    controller, _ = make_controller()
    worker = controller._worker_for("alpha")
    worker.running = True
    worker.backend = object()
    worker.is_asleep = True
    worker.config = SimpleNamespace(context_size=4096, threads=4)
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048,
        parallel_requests=1,
        safety_margin=1.15,
    )
    controller.layer_selector.select.return_value = SimpleNamespace(
        feasible=True,
        gpu_layers=2,
    )

    with pytest.raises(RuntimeError, match="retained with context_size=4096"):
        controller.prepare_model_for_inference(
            "alpha",
            SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=2048),
            gpu="auto",
            context_size=8192,
        )
    with pytest.raises(RuntimeError, match="retained with threads=4"):
        controller.prepare_model_for_inference(
            "alpha",
            SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=2048),
            gpu="auto",
            threads=8,
        )


def test_retained_worker_keeps_its_gpu_policy_when_woken_without_override():
    controller, _ = make_controller()
    worker = controller._worker_for("alpha")
    worker.running = True
    worker.backend = object()
    worker.is_asleep = True
    worker.config = SimpleNamespace(context_size=2048, threads=4)
    controller._model_gpu_layers["alpha"] = 2
    controller._model_gpu_policy["alpha"] = "max"
    controller.layer_selector.estimator = SimpleNamespace(
        context_size=2048,
        parallel_requests=1,
        safety_margin=1.15,
        estimate=Mock(return_value=SimpleNamespace(estimated_vram_mb=128, feasible=True)),
    )
    controller.layer_selector.select.return_value = SimpleNamespace(
        feasible=True,
        gpu_layers=2,
    )
    budget = SimpleNamespace(gpu_allowed=True, allocatable_vram_mb=512)

    result = controller.prepare_model_for_inference("alpha", budget)

    assert result is worker.backend
    assert worker.wake_calls == 1
    assert controller._active_gpu_policy == "max"


def test_sleep_before_unload_releases_gpu_weights_before_worker_stop():
    controller, _ = make_controller()
    controller.config.sleep_before_unload = True
    worker = controller._worker_for("alpha")
    worker.running = True
    worker.process = object()
    worker.backend = object()
    controller._model_gpu_layers["alpha"] = 12
    events = []
    worker.sleep_model = Mock(side_effect=lambda: (events.append("sleep"), setattr(worker, "is_asleep", True)))
    worker.stop = Mock(side_effect=lambda: (events.append("stop"), setattr(worker, "running", False), setattr(worker, "process", None)))

    controller._unload_model("alpha")

    assert events == ["sleep", "stop"]
    assert worker.sleep_model.call_count == 1
    assert worker.stop.call_count == 1


def test_sleep_before_unload_is_skipped_for_cpu_only_or_already_sleeping_worker():
    controller, _ = make_controller()
    controller.config.sleep_before_unload = True
    cpu_worker = controller._worker_for("cpu")
    cpu_worker.running = True
    cpu_worker.process = object()
    controller._model_gpu_layers["cpu"] = 0
    controller._unload_model("cpu")
    assert cpu_worker.sleep_calls == 0

    sleeping_worker = controller._worker_for("sleeping")
    sleeping_worker.running = True
    sleeping_worker.process = object()
    sleeping_worker.is_asleep = True
    controller._model_gpu_layers["sleeping"] = 12
    controller._unload_model("sleeping")
    assert sleeping_worker.sleep_calls == 0


def test_sleep_before_unload_aborts_teardown_if_sleep_fails():
    controller, _ = make_controller()
    controller.config.sleep_before_unload = True
    worker = controller._worker_for("alpha")
    worker.running = True
    worker.process = object()
    controller._model_gpu_layers["alpha"] = 12
    worker.sleep_model = Mock(side_effect=RuntimeError("sleep failed"))

    with pytest.raises(RuntimeError, match="sleep failed"):
        controller._unload_model("alpha")

    assert worker.stop_calls == 0
    assert worker.process is not None
    assert controller.worker_pool.get("alpha") is worker


def test_shutdown_sleeps_awake_gpu_workers_before_stopping_them():
    controller, _ = make_controller()
    controller.config.sleep_before_unload = True
    alpha = controller._worker_for("alpha")
    beta = controller._worker_for("beta")
    for worker in (alpha, beta):
        worker.running = True
        worker.process = object()
        worker.backend = object()
    beta.is_asleep = True
    controller._model_gpu_layers.update({"alpha": 8, "beta": 8})
    events = []
    alpha.sleep_model = Mock(side_effect=lambda: (events.append("sleep-alpha"), setattr(alpha, "is_asleep", True)))
    alpha.stop = Mock(side_effect=lambda: (events.append("stop-alpha"), setattr(alpha, "running", False), setattr(alpha, "process", None)))
    beta.stop = Mock(side_effect=lambda: (events.append("stop-beta"), setattr(beta, "running", False), setattr(beta, "process", None)))

    controller.shutdown()

    assert events == ["sleep-alpha", "stop-alpha", "stop-beta"]
