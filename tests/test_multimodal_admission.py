from pathlib import Path
from threading import RLock
from types import SimpleNamespace

from vramd.core.budget import ResourceBudget
from vramd.core.calibration import CalibrationCandidate
from vramd.core.lifecycle import LifecycleController
import vramd.core.lifecycle as lifecycle_module


def _budget():
    return ResourceBudget(
        total_vram_mb=4096,
        used_vram_mb=1000,
        available_vram_mb=3096,
        allocatable_vram_mb=1500,
        total_ram_mb=16384,
        available_ram_mb=8192,
        allocatable_ram_mb=4096,
        gpu_allowed=True,
        warnings=["existing warning"],
    )


def test_multimodal_headroom_reduces_only_copied_vram_admission_ceiling():
    original = _budget()

    adjusted = LifecycleController._budget_with_multimodal_headroom(
        original, 256
    )

    assert adjusted is not original
    assert adjusted.allocatable_vram_mb == 1244
    assert adjusted.available_vram_mb == original.available_vram_mb
    assert adjusted.total_vram_mb == original.total_vram_mb
    assert adjusted.allocatable_ram_mb == original.allocatable_ram_mb
    assert adjusted.warnings == original.warnings
    assert original.allocatable_vram_mb == 1500


def test_multimodal_headroom_clamps_at_zero_and_rejects_invalid_values():
    original = _budget()

    adjusted = LifecycleController._budget_with_multimodal_headroom(
        original, 2000
    )

    assert adjusted.allocatable_vram_mb == 0
    assert original.allocatable_vram_mb == 1500

    for invalid in (True, -1, 1.5, "128"):
        try:
            LifecycleController._budget_with_multimodal_headroom(
                original, invalid
            )
        except ValueError:
            pass
        else:
            raise AssertionError(f"Expected invalid headroom to fail: {invalid!r}")


def test_multimodal_profile_requires_exact_model_projector_and_server_identity(
    tmp_path: Path, monkeypatch
):
    model_path = tmp_path / "model.gguf"
    projector_path = tmp_path / "mmproj.gguf"
    server_path = tmp_path / "llama-server"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    server_path.write_bytes(b"server")

    controller = LifecycleController.__new__(LifecycleController)
    controller._lock = RLock()
    controller.registry = SimpleNamespace(get=lambda _name: SimpleNamespace(
        path=model_path,
        mmproj_path=projector_path,
    ))
    controller.gpu_identity_provider = lambda: {
        "uuid": "GPU-fixture-uuid",
        "driver_version": "550.65",
        "pci_bus_id": "00000000:01:00.0",
        "device_name": "NVIDIA GeForce GTX 1050",
        "total_vram_bytes": 4096 * 1024 * 1024,
    }
    controller.config = SimpleNamespace(
        llama_server=server_path,
        llama_fit_params=None,
        context_size=2048,
        worker_max_parallel_requests=1,
        threads=4,
        gpu_offload="auto",
        device_index=0,
        max_vram_mb=4000,
        minimum_free_vram_mb=256,
        runtime_overhead_reserve_mb=512,
        automatic_budget=False,
        allow_gpu_overcommit=False,
        gpu_enabled=True,
        estimate_safety_multiplier=1.15,
    )

    identity = {
        "gpu": {
            "uuid": "GPU-fixture-uuid",
            "driver_version": "550.65",
            "pci_bus_id": "00000000:01:00.0",
            "device_name": "NVIDIA GeForce GTX 1050",
            "total_vram_bytes": 4096 * 1024 * 1024,
        },
        "model": controller._file_fingerprint(model_path),
        "mmproj": controller._file_fingerprint(projector_path),
        "llama_server": controller._file_fingerprint(server_path),
        "llama_fit_params": None,
        "runtime": {
            "context_size": 2048,
            "parallel_requests": 1,
            "threads": 4,
            "gpu_offload": "auto",
            "kv_cache_placement": "gpu",
            "device_index": 0,
            "max_vram_mb": 4000,
            "minimum_free_vram_mb": 256,
            "runtime_overhead_reserve_mb": 512,
            "automatic_budget": False,
            "allow_gpu_overcommit": False,
            "gpu_enabled": True,
            "estimate_safety_multiplier": 1.15,
        },
    }
    profile = {
        "profile_id": "test-profile-v1",
        "identity": identity,
        "max_images": 1,
        "max_total_bytes": 512 * 1024,
        "max_pixels_per_image": 2_000_000,
        "max_total_pixels": 2_000_000,
        "mime_types": {"image/jpeg"},
        "additional_vram_headroom_mb": 256,
        "gpu_layers": 20,
    }
    monkeypatch.setattr(
        lifecycle_module,
        "MULTIMODAL_ADMISSION_PROFILES",
        {"fixture-model": profile},
    )

    assert controller.resolve_multimodal_admission_profile("fixture-model") == profile
    candidate = CalibrationCandidate.from_profile(profile)
    assert controller.validate_calibration_candidate(
        "fixture-model", candidate
    ) == candidate.to_profile()

    profile_without_pixel_ceiling = dict(profile)
    profile_without_pixel_ceiling.pop("max_total_pixels")
    monkeypatch.setattr(
        lifecycle_module,
        "MULTIMODAL_ADMISSION_PROFILES",
        {"fixture-model": profile_without_pixel_ceiling},
    )
    assert controller.resolve_multimodal_admission_profile("fixture-model") is None
    monkeypatch.setattr(
        lifecycle_module,
        "MULTIMODAL_ADMISSION_PROFILES",
        {"fixture-model": profile},
    )

    controller.config.threads = 8
    assert controller.resolve_multimodal_admission_profile("fixture-model") is None
    controller.config.threads = 4

    controller.gpu_identity_provider = lambda: {
        "uuid": "GPU-another-device",
        "driver_version": "550.65",
        "pci_bus_id": "00000000:02:00.0",
        "device_name": "Another NVIDIA GPU",
        "total_vram_bytes": 8192 * 1024 * 1024,
    }
    assert controller.resolve_multimodal_admission_profile("fixture-model") is None
    controller.gpu_identity_provider = None
    assert controller.resolve_multimodal_admission_profile("fixture-model") is None
    controller.gpu_identity_provider = lambda: {
        **identity["gpu"],
        "driver_version": "different-driver",
    }
    assert controller.resolve_multimodal_admission_profile("fixture-model") is None
    try:
        controller.validate_calibration_candidate("fixture-model", candidate)
    except RuntimeError as exc:
        assert "identity" in str(exc)
    else:
        raise AssertionError("Expected calibration candidate identity mismatch")
    controller.gpu_identity_provider = lambda: identity["gpu"]

    server_path.write_bytes(b"server binary changed")
    assert controller.resolve_multimodal_admission_profile("fixture-model") is None

def test_exact_multimodal_gpu_layer_target_bypasses_auto_placement(tmp_path):
    from vramd.models.selector import ModelLayerSelector

    class ExactEstimator:
        def __init__(self):
            self.requested_layers = []
            self.context_size = 2048
            self.parallel_requests = 1
            self.safety_margin = 1.15

        def estimate(self, metadata, budget, *, gpu_layers, allow_gpu_overcommit=False, kv_cache_placement="gpu"):
            self.requested_layers.append(gpu_layers)
            return SimpleNamespace(
                feasible=True,
                gpu_layers=gpu_layers,
                total_layers=33,
                warnings=[],
            )

    estimator = ExactEstimator()
    selector = ModelLayerSelector(estimator=estimator)
    selector.select = lambda **kwargs: (_ for _ in ()).throw(
        AssertionError("automatic placement must not run for an exact target")
    )

    controller = LifecycleController.__new__(LifecycleController)
    controller._lock = RLock()
    controller.config = SimpleNamespace(
        context_size=2048,
        worker_max_parallel_requests=1,
        threads=4,
        allow_gpu_overcommit=False,
        gpu_enabled=True,
        gpu_offload="auto",
        llama_fit_params=None,
    )
    controller.registry = SimpleNamespace(get=lambda _name: SimpleNamespace(
        path=tmp_path / "model.gguf",
        mmproj_path=None,
    ))
    controller.layer_selector = selector
    controller.llama_cpp_estimator = None
    controller.inspect_model = lambda _name: {"architecture": "fixture", "metadata": {}}

    estimate = controller.select_model_configuration(
        name="fixture-model",
        budget=_budget(),
        gpu="auto",
        exact_gpu_layers=16,
    )

    assert estimator.requested_layers == [16]
    assert estimate.gpu_layers == 16




def test_registry_backed_profile_resolves_and_stale_identity_is_persisted(tmp_path):
    from vramd.models.registry import ModelRegistry

    model_path = tmp_path / "model.gguf"
    projector_path = tmp_path / "mmproj-model.gguf"
    server_path = tmp_path / "llama-server"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    server_path.write_bytes(b"server")
    registry = ModelRegistry(tmp_path, tmp_path / "registry.json")
    registry.register(model_path, mmproj_path=projector_path)

    controller = LifecycleController.__new__(LifecycleController)
    controller._lock = RLock()
    controller.registry = registry
    controller.gpu_identity_provider = lambda: {
        "uuid": "GPU-fixture",
        "pci_bus_id": "00000000:01:00.0",
        "device_name": "GTX fixture",
        "total_vram_bytes": 4096 * 1024 * 1024,
        "driver_version": "551.86",
    }
    controller.config = SimpleNamespace(
        llama_server=server_path,
        llama_fit_params=None,
        context_size=6144,
        worker_max_parallel_requests=1,
        threads=4,
        gpu_offload="auto",
        device_index=0,
        max_vram_mb=4000,
        minimum_free_vram_mb=256,
        runtime_overhead_reserve_mb=512,
        automatic_budget=False,
        allow_gpu_overcommit=False,
        gpu_enabled=True,
        estimate_safety_multiplier=1.15,
    )
    identity = {
        "gpu": controller.gpu_identity_provider(),
        "model": controller._file_fingerprint(model_path),
        "mmproj": controller._file_fingerprint(projector_path),
        "llama_server": controller._file_fingerprint(server_path),
        "llama_fit_params": None,
        "runtime": {
            "context_size": 6144,
            "parallel_requests": 1,
            "threads": 4,
            "gpu_offload": "auto",
            "kv_cache_placement": "gpu",
            "device_index": 0,
            "max_vram_mb": 4000,
            "minimum_free_vram_mb": 256,
            "runtime_overhead_reserve_mb": 512,
            "automatic_budget": False,
            "allow_gpu_overcommit": False,
            "gpu_enabled": True,
            "estimate_safety_multiplier": 1.15,
        },
    }
    profile = {
        "profile_id": "registry-profile",
        "identity": identity,
        "max_images": 4,
        "max_total_bytes": 4_000_000,
        "max_pixels_per_image": 1_200_000,
        "max_total_pixels": 4_800_000,
        "mime_types": ["image/jpeg", "image/png"],
        "additional_vram_headroom_mb": 1,
        "gpu_layers": 16,
    }
    registry.set_multimodal_calibration("model", {
        "status": "active", "profile": profile, "experimental": True,
    })

    assert controller.resolve_multimodal_admission_profile("model") == profile

    server_path.write_bytes(b"changed server")
    assert controller.resolve_multimodal_admission_profile("model") is None
    assert registry.get("model").multimodal_calibration["status"] == "stale"
    assert registry.get("model").multimodal_calibration["profile"] == profile

    server_path.write_bytes(b"server")
    # The fingerprint includes mtime as well as content hash. Restore the
    # original file identity before expecting the saved profile to reactivate.
    import os
    os.utime(server_path, ns=(identity["llama_server"]["mtime_ns"], identity["llama_server"]["mtime_ns"]))
    assert controller.resolve_multimodal_admission_profile("model") == profile
    assert registry.get("model").multimodal_calibration["status"] == "active"



def test_restore_active_model_selection_does_not_wake_or_replace_workers():
    from threading import RLock
    from types import SimpleNamespace

    from vramd.core.lifecycle import LifecycleController

    previous_worker = SimpleNamespace(
        is_running=True,
        is_quarantined=False,
        is_asleep=True,
    )
    target_worker = SimpleNamespace(
        is_running=True,
        is_quarantined=False,
        is_asleep=True,
    )
    workers = {"previous": previous_worker, "target": target_worker}
    controller = LifecycleController.__new__(LifecycleController)
    controller._lock = RLock()
    controller.worker_pool = SimpleNamespace(get=lambda name: workers.get(name))
    controller.worker = target_worker
    controller._active_model = "target"
    controller._model_gpu_layers = {"previous": 8, "target": 12}
    controller._model_gpu_policy = {"previous": "auto", "target": "max"}

    controller.restore_active_model_selection("previous")

    assert controller.active_model == "previous"
    assert controller.worker is previous_worker
    assert controller._active_gpu_layers == 8
    assert controller._active_gpu_policy == "auto"
    assert previous_worker.is_asleep is True
    assert target_worker.is_asleep is True

    controller.restore_active_model_selection(None)

    assert controller.active_model is None
    assert controller.worker is None
