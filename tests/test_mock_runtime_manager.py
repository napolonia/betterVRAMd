"""Manager-level tests for the disposable multi-model mock runtime."""

from pathlib import Path

from vramd.core.config import VRAMdConfig
from vramd.core.dependencies import ManagerDependencies
from vramd.core.manager import VRAMdManager
from tools.mock_runtime import (\n    MockModelProfile,\n    MockResourceTelemetry,\n    SimulatedGPUMonitor,\n    SimulatedMetadataInspector,\n    SimulatedSystemMonitor,\n    SimulatedWorkerFactory,\n    UnavailableLlamaCppEstimator,\n)



def _make_manager(tmp_path, profiles):
    model_directory = tmp_path / "models"
    model_directory.mkdir()
    config = VRAMdConfig(
        project_root=tmp_path,
        model_directory=model_directory,
        cache_directory=tmp_path / "cache",
        log_directory=tmp_path / "logs",
        registry_file=tmp_path / "registry" / "models.json",
        conversation_database_file=tmp_path / "db" / "conversations.sqlite3",
        attachment_directory=tmp_path / "attachments",
        library_directory=tmp_path / "library",
        runtime_directory=tmp_path / "runtime",
        config_directory=tmp_path / "config",
        llama_cpp_directory=tmp_path / "llama.cpp",
        llama_cli=tmp_path / "llama.cpp" / "llama-cli",
        llama_server=tmp_path / "llama.cpp" / "llama-server",
        gpu_enabled=True,
        gpu_offload="max",
        max_vram_mb=4096,
        minimum_free_vram_mb=256,
        max_ram_mb=8192,
        memory_reserve_mb=512,
        runtime_overhead_reserve_mb=0,
        context_size=512,
        logging_enabled=False,
        file_logging=False,
        console_logging=False,
    )
    factory = SimulatedWorkerFactory(profiles)
    manager = VRAMdManager(
        config,
        dependencies=ManagerDependencies(
            worker_factory=factory,
            metadata_inspector=SimulatedMetadataInspector(profiles),
            llama_cpp_estimator=UnavailableLlamaCppEstimator(),
            system_monitor=SimulatedSystemMonitor(MockResourceTelemetry()),
            gpu_monitor=SimulatedGPUMonitor(MockResourceTelemetry()),
        ),
    )
    return manager, factory, model_directory


def test_real_manager_loads_and_retains_multiple_simulated_models(tmp_path):
    profiles = [
        MockModelProfile(name="mock-alpha", response="Alpha says hello."),
        MockModelProfile(name="mock-beta", response="Beta says hello."),
    ]
    manager, factory, model_directory = _make_manager(tmp_path, profiles)
    alpha_path = model_directory / "mock-alpha.gguf"
    beta_path = model_directory / "mock-beta.gguf"
    alpha_path.write_bytes(b"placeholder alpha GGUF fixture")
    beta_path.write_bytes(b"placeholder beta GGUF fixture")

    try:
        manager.start()
        manager.lifecycle.register_model(str(alpha_path))
        manager.lifecycle.register_model(str(beta_path))

        assert manager.load_model("mock-alpha", gpu="max") == "mock-alpha"
        alpha_worker = manager.lifecycle.worker_pool.get("mock-alpha")
        assert alpha_worker is not None
        assert alpha_worker.is_running
        assert not alpha_worker.is_asleep

        assert manager.load_model("mock-beta", gpu="max") == "mock-beta"
        beta_worker = manager.lifecycle.worker_pool.get("mock-beta")
        assert beta_worker is not None
        assert beta_worker is not alpha_worker
        assert beta_worker.is_running
        assert not beta_worker.is_asleep
        assert alpha_worker.is_running
        assert alpha_worker.is_asleep

        # The real manager and scheduler can execute against the simulated backend.
        request = manager.submit_request(
            model_name="mock-beta",
            messages=[{"role": "user", "content": "Say hello."}],
            max_tokens=64,
        )
        result = manager.execute_next()
        assert result.request_id == request.request_id
        assert result.result.text == "Beta says hello."

        # Switching back wakes the retained worker and sleeps the other one.
        assert manager.load_model("mock-alpha", gpu="max") == "mock-alpha"
        assert alpha_worker.is_running
        assert not alpha_worker.is_asleep
        assert beta_worker.is_running
        assert beta_worker.is_asleep

        manager.unload_model("mock-beta")
        assert not beta_worker.is_running
        assert manager.lifecycle.worker_pool.get("mock-beta") is None
        assert alpha_worker.is_running

        assert len(factory.created) == 2
        assert manager.model_registry.models.keys() == {"mock-alpha", "mock-beta"}
    finally:
        manager.stop()

    assert manager.lifecycle.worker_pool.models() == ()
    assert manager.ram_cache.list_cached() == []
    assert alpha_worker.process is None
    assert beta_worker.process is None
