"""Regression tests for generic manager dependency injection."""

from types import SimpleNamespace
from unittest.mock import Mock

from vramd.core.config import VRAMdConfig
from vramd.core.dependencies import ManagerDependencies
from vramd.core.lifecycle import LifecycleController
from vramd.core.manager import VRAMdManager


def isolated_config(tmp_path):
    return VRAMdConfig(
        model_directory=tmp_path / "models",
        cache_directory=tmp_path / "cache",
        log_directory=tmp_path / "logs",
        registry_file=tmp_path / "registry.json",
        conversation_database_file=tmp_path / "conversations.sqlite3",
        attachment_directory=tmp_path / "attachments",
        library_directory=tmp_path / "library",
        runtime_directory=tmp_path / "runtime",
        gpu_enabled=True,
        logging_enabled=False,
        file_logging=False,
        console_logging=False,
    )


def test_manager_passes_injected_dependencies_to_real_components(tmp_path, monkeypatch):
    import vramd.core.manager as manager_module
    import vramd.core.lifecycle as lifecycle_module

    monkeypatch.setattr(manager_module, "configure_logging", lambda _config: None)

    def forbidden_real_worker(_config):
        raise AssertionError("injected worker factory must be the only construction path")

    monkeypatch.setattr(lifecycle_module, "WorkerProcess", forbidden_real_worker)

    created_workers = []

    def worker_factory():
        worker = SimpleNamespace(identity=len(created_workers))
        created_workers.append(worker)
        return worker

    metadata_inspector = object()
    llama_estimator = object()
    system_monitor = Mock()
    gpu_monitor = Mock()
    dependencies = ManagerDependencies(
        worker_factory=worker_factory,
        metadata_inspector=metadata_inspector,
        llama_cpp_estimator=llama_estimator,
        system_monitor=system_monitor,
        gpu_monitor=gpu_monitor,
    )

    manager = VRAMdManager(isolated_config(tmp_path), dependencies=dependencies)

    assert manager.metadata_inspector is metadata_inspector
    assert manager.llama_cpp_estimator is llama_estimator
    assert manager.system_monitor is system_monitor
    assert manager.gpu_monitor is gpu_monitor
    assert manager.lifecycle.worker is None

    first = manager.lifecycle._worker_for("mock-alpha")
    second = manager.lifecycle._worker_for("mock-beta")

    assert first is not second
    assert manager.lifecycle._worker_for("mock-alpha") is first
    assert created_workers == [first, second]
    assert manager.lifecycle.worker_pool.models() == ("mock-alpha", "mock-beta")


def test_lifecycle_default_construction_keeps_legacy_worker_path(monkeypatch):
    import vramd.core.lifecycle as lifecycle_module

    class DefaultWorker:
        def __init__(self, config):
            self.config = config

    monkeypatch.setattr(lifecycle_module, "WorkerProcess", DefaultWorker)
    registry = Mock()
    cache = Mock()
    metadata_inspector = Mock()
    config = VRAMdConfig(gpu_enabled=False)

    lifecycle = LifecycleController(
        registry=registry,
        cache=cache,
        metadata_inspector=metadata_inspector,
        config=config,
        llama_cpp_estimator=object(),
    )

    assert isinstance(lifecycle.worker, DefaultWorker)
    assert lifecycle._worker_for("legacy-model") is lifecycle.worker
    assert lifecycle.worker_pool.get("legacy-model") is lifecycle.worker


def test_manager_dependencies_are_optional_and_defaultable():
    dependencies = ManagerDependencies()

    assert dependencies.worker_factory is None
    assert dependencies.metadata_inspector is None
    assert dependencies.llama_cpp_estimator is None
    assert dependencies.system_monitor is None
    assert dependencies.gpu_monitor is None
