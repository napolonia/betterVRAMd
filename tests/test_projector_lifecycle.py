"""Mock-only lifecycle tests for editing model projector associations."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from vramd.core.lifecycle import LifecycleController
from vramd.models.registry import ModelRegistry


class EmptyCache:
    def __init__(self):
        self.cached = []

    def list_cached(self):
        return list(self.cached)


def make_controller(tmp_path: Path):
    model_path = tmp_path / "example.gguf"
    projector_path = tmp_path / "projector.gguf"
    model_path.write_bytes(b"model")
    projector_path.write_bytes(b"projector")
    registry = ModelRegistry(tmp_path, tmp_path / "models.json")
    registry.register(model_path)
    cache = EmptyCache()
    inspector = SimpleNamespace(inspect=lambda path: {"metadata": {}})
    controller = LifecycleController(registry, cache, inspector)
    return controller, cache, projector_path


def test_projector_can_be_changed_while_model_is_unloaded(tmp_path: Path):
    controller, cache, projector_path = make_controller(tmp_path)

    updated = controller.set_model_projector("example", str(projector_path))

    assert updated.mmproj_path == projector_path.resolve()
    assert controller.list_models()[0]["mmproj_path"] == str(projector_path.resolve())


def test_projector_change_is_rejected_for_active_model(tmp_path: Path):
    controller, cache, projector_path = make_controller(tmp_path)
    controller._active_model = "example"

    with pytest.raises(RuntimeError, match="Unload the active worker"):
        controller.set_model_projector("example", str(projector_path))


def test_projector_change_is_rejected_while_model_mapping_is_cached(tmp_path: Path):
    controller, cache, projector_path = make_controller(tmp_path)
    cache.cached = [{"name": "example"}]

    with pytest.raises(RuntimeError, match="Unload the active worker"):
        controller.set_model_projector("example", str(projector_path))

def test_projector_change_is_rejected_when_orphan_worker_is_tracked(tmp_path: Path):
    controller, cache, projector_path = make_controller(tmp_path)
    controller.worker = SimpleNamespace(process=object())

    with pytest.raises(RuntimeError, match="Unload the active worker"):
        controller.set_model_projector("example", str(projector_path))


def test_status_exposes_a_tracked_but_stopped_worker(tmp_path: Path):
    controller, cache, projector_path = make_controller(tmp_path)
    controller.worker = SimpleNamespace(
        process=object(),
        is_running=False,
        is_quarantined=False,
        model_state="unloaded",
    )

    status = controller.get_status()

    assert status["worker_running"] is False
    assert status["worker_tracked"] is True
    assert status["model_state"] == "cleanup_required"
