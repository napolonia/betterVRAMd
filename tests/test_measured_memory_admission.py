from types import SimpleNamespace

from vramd.core.budget import ResourceBudget
from vramd.core.lifecycle import LifecycleController
from vramd.models.estimator import ModelMemoryEstimate


def make_estimate(*, gpu_layers, ram, vram, available_ram=900, available_vram=700):
    return ModelMemoryEstimate(
        mode="hybrid",
        gpu_layers=gpu_layers,
        total_layers=12,
        context_size=2048,
        effective_context_size=2048,
        parallel_requests=1,
        estimated_ram_mb=ram,
        estimated_vram_mb=vram,
        estimated_kv_ram_mb=0,
        estimated_kv_vram_mb=0,
        estimated_auxiliary_ram_mb=0,
        estimated_auxiliary_vram_mb=0,
        estimated_recurrent_ram_mb=0,
        estimated_recurrent_vram_mb=0,
        kv_cache_estimated=True,
        recurrent_state_estimated=True,
        available_ram_mb=available_ram,
        available_vram_mb=available_vram,
        feasible=True,
        warnings=[],
    )


def test_measured_reduction_preserves_original_budget_and_worker_threads():
    budget = ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=3000,
        available_vram_mb=1096,
        allocatable_vram_mb=150,
        total_ram_mb=16000,
        available_ram_mb=8000,
        allocatable_ram_mb=1000,
        gpu_allowed=True,
        warnings=[],
    )

    class FakeLlamaEstimator:
        def __init__(self):
            self.calls = []

        def estimate(self, *args, **kwargs):
            self.calls.append(kwargs)
            if len(self.calls) == 1:
                return {
                    "available": True,
                    "estimated_ram_mb": 100,
                    "estimated_vram_mb": 180,
                    "warnings": [],
                }
            return {
                "available": True,
                "estimated_ram_mb": 100,
                "estimated_vram_mb": 100,
                "warnings": [],
            }

    class FakeSelector:
        estimator = SimpleNamespace(
            context_size=2048,
            parallel_requests=1,
            safety_margin=1.15,
        )

        def select(self, **kwargs):
            assert kwargs["budget"].allocatable_vram_mb == 70
            assert kwargs["budget"].allocatable_ram_mb == 980
            return make_estimate(
                gpu_layers=4,
                ram=50,
                vram=60,
                available_ram=kwargs["budget"].allocatable_ram_mb,
                available_vram=kwargs["budget"].allocatable_vram_mb,
            )

    controller = LifecycleController.__new__(LifecycleController)
    controller.config = SimpleNamespace(threads=4)
    controller.llama_cpp_estimator = FakeLlamaEstimator()
    estimate = make_estimate(gpu_layers=8, ram=80, vram=100)

    result = controller._apply_llama_cpp_admission(
        selector=FakeSelector(),
        metadata={},
        model=SimpleNamespace(path="model.gguf", mmproj_path=None),
        budget=budget,
        gpu="auto",
        estimate=estimate,
        context_size=2048,
        parallel_requests=1,
        threads=11,
        kv_cache_placement="gpu",
        allow_gpu_overcommit=False,
    )

    assert result.feasible is True
    assert result.gpu_layers == 4
    assert result.available_ram_mb == 1000
    assert result.available_vram_mb == 150
    assert budget.allocatable_ram_mb == 1000
    assert budget.allocatable_vram_mb == 150
    assert [call["threads"] for call in controller.llama_cpp_estimator.calls] == [11, 11]
    assert any("Automatic GPU placement was reduced" in warning for warning in result.warnings)


def test_model_memory_estimate_keeps_legacy_positional_constructor_shape():
    estimate = ModelMemoryEstimate(
        "hybrid", 1, 2, 2048, 2048, 1,
        100, 200, 10, 20, 0, 0, 0, 0,
        True, True, 900, 700, True, [],
    )
    assert estimate.llama_cpp is None


def test_wake_reuses_retained_gpu_layers_and_worker_configuration_without_reselection():
    from threading import RLock

    calls = {}
    class FakeWorker:
        is_running = True
        is_asleep = True
        is_quarantined = False
        process = None
        backend = object()
        config = SimpleNamespace(
            context_size=2048,
            threads=8,
            worker_max_parallel_requests=1,
        )
        def wake_model(self):
            calls["woke"] = True

    worker = FakeWorker()
    controller = LifecycleController.__new__(LifecycleController)
    controller._lock = RLock()
    controller.config = SimpleNamespace(
        gpu_offload="auto",
        context_size=2048,
        threads=4,
        worker_max_parallel_requests=1,
    )
    controller.registry = SimpleNamespace(
        get=lambda name: SimpleNamespace(mmproj_path=None)
    )
    controller.worker_pool = object()
    controller.layer_selector = object()
    controller._model_gpu_layers = {"model": 4}
    controller._model_gpu_policy = {"model": "auto"}
    controller._active_model = None
    controller._active_gpu_layers = None
    controller._active_gpu_policy = None
    controller.worker = worker
    controller._worker_for = lambda name, create=False: worker
    controller._touch_model = lambda name: None

    def select(*args, **kwargs):
        calls["admission_args"] = args
        calls["admission"] = kwargs
        return SimpleNamespace(feasible=True, gpu_layers=4)

    controller.select_model_configuration = select
    result = controller.prepare_model_for_inference(
        name="model",
        budget=object(),
        gpu="auto",
    )

    assert result is worker.backend
    # Re-admit the exact retained placement against the current budget,
    # using the launch-time Worker configuration. Do not select new layers.
    assert calls["admission"]["exact_gpu_layers"] == 4
    assert calls["admission"]["threads"] == 8
    assert calls["admission"]["context_size"] == 2048
    assert calls["admission"]["parallel_requests"] == 1
    assert calls["woke"] is True
    assert controller.active_model == "model"
    assert controller._active_gpu_layers == 4
    assert controller._active_gpu_policy == "auto"
