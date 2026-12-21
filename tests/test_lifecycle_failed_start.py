"""Regression tests for failed model startup cleanup."""

from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vramd.core.lifecycle import LifecycleController
from vramd.worker.pool import WorkerPool


def test_failed_start_removes_worker_when_process_cleanup_succeeded():
    worker = SimpleNamespace(
        process=None,
        is_running=False,
        is_quarantined=False,
        start=Mock(side_effect=RuntimeError("IPC readiness handshake timed out")),
    )
    pool = WorkerPool(lambda: worker)

    controller = LifecycleController.__new__(LifecycleController)
    controller._lock = RLock()
    controller.config = SimpleNamespace(gpu_offload="auto", threads=4)
    controller.registry = Mock()
    controller.registry.get.return_value = SimpleNamespace(
        path="model.gguf",
        mmproj_path=None,
    )
    controller.cache = Mock()
    controller.cache.list_cached.return_value = []
    controller.worker_pool = pool
    controller.worker = None
    controller._active_model = None
    controller._active_gpu_layers = None
    controller._active_gpu_policy = None
    controller._model_gpu_layers = {}
    controller._model_gpu_policy = {}
    controller._model_multimodal_admission = {}
    controller._model_last_used = {}
    controller.select_model_configuration = Mock(return_value=SimpleNamespace(
        feasible=True,
        gpu_layers=0,
    ))
    controller._cache_model = Mock()

    with pytest.raises(RuntimeError, match="IPC readiness handshake timed out"):
        controller._load_model("example", budget=object())

    assert pool.get("example") is None
    assert pool.models() == ()
    assert controller.worker is None
    assert controller._active_model is None
    assert controller._active_gpu_layers is None
    assert controller._active_gpu_policy is None
    controller.cache.unload.assert_called_once_with("example")


def test_failed_start_keeps_worker_when_process_cleanup_did_not_finish():
    worker = SimpleNamespace(
        process=object(),
        is_running=False,
        is_quarantined=True,
        start=Mock(side_effect=RuntimeError("IPC readiness handshake timed out")),
        stop=Mock(),
    )
    pool = WorkerPool(lambda: worker)

    controller = LifecycleController.__new__(LifecycleController)
    controller._lock = RLock()
    controller.config = SimpleNamespace(gpu_offload="auto", threads=4)
    controller.registry = Mock()
    controller.registry.get.return_value = SimpleNamespace(
        path="model.gguf",
        mmproj_path=None,
    )
    controller.cache = Mock()
    controller.cache.list_cached.return_value = []
    controller.worker_pool = pool
    controller.worker = None
    controller._active_model = None
    controller._active_gpu_layers = None
    controller._active_gpu_policy = None
    controller._model_gpu_layers = {}
    controller._model_gpu_policy = {}
    controller._model_multimodal_admission = {}
    controller._model_last_used = {}
    controller.select_model_configuration = Mock(return_value=SimpleNamespace(
        feasible=True,
        gpu_layers=0,
    ))
    controller._cache_model = Mock()

    with pytest.raises(RuntimeError, match="process remains tracked"):
        controller._load_model("example", budget=object())

    worker.stop.assert_called_once_with()
    assert pool.get("example") is worker
    assert controller.worker is worker
    controller.cache.unload.assert_not_called()
