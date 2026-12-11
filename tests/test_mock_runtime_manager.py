"""Manager-level tests for the disposable multi-model mock runtime."""

from pathlib import Path

from vramd.core.config import VRAMdConfig
from vramd.core.dependencies import ManagerDependencies
from vramd.core.manager import VRAMdManager
from tools.mock_runtime import MockModelProfile, SimulatedWorkerFactory


class _SyntheticMetadataInspector:
    def inspect(self, path):
        path = Path(path)
        block_bytes = 120 * 1024 * 1024
        output_bytes = 8 * 1024 * 1024
        embedding_bytes = 8 * 1024 * 1024
        return {
            "name": path.stem,
            "path": str(path),
            "size_bytes": path.stat().st_size,
            "architecture": "llama",
            "context_length": 4096,
            "metadata": {
                "llama.block_count": 2,
                "llama.attention.head_count": 4,
                "llama.embedding_length": 32,
            },
            "tensor_count": 4,
            "tensors": [
                {"name": "output.weight", "size_bytes": output_bytes},
                {"name": "token_embd.weight", "size_bytes": embedding_bytes},
                {"name": "blk.0.attn_q.weight", "size_bytes": block_bytes},
                {"name": "blk.1.attn_q.weight", "size_bytes": block_bytes},
            ],
            "tensor_bytes": 2 * block_bytes + output_bytes + embedding_bytes,
            "parameter_count": 1,
        }


class _UnavailableLlamaCppEstimator:
    def estimate(self, *args, **kwargs):
        return {
            "available": False,
            "warnings": ["Mock runtime intentionally skips llama.cpp."],
        }


class _SyntheticSystemMonitor:
    def start(self):
        pass

    def stop(self):
        pass

    def get_status(self):
        return {
            "total_ram_mb": 16384.0,
            "available_ram_mb": 12000.0,
            "used_ram_mb": 4384.0,
            "ram_percent": 26.8,
            "total_swap_mb": 4096.0,
            "used_swap_mb": 0.0,
            "available_swap_mb": 4096.0,
            "swap_percent": 0.0,
            "process_ram_mb": 64.0,
        }


class _SyntheticGPUMonitor:
    def start(self):
        pass

    def stop(self):
        pass

    def get_status(self):
        return {
            "device_name": "Simulated GPU",
            "total_vram_mb": 4096.0,
            "used_vram_mb": 0.0,
            "free_vram_mb": 4096.0,
            "gpu_utilization_percent": 0,
            "memory_utilization_percent": 0,
            "temperature_c": 35,
            "power_state": 0,
        }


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
            metadata_inspector=_SyntheticMetadataInspector(),
            llama_cpp_estimator=_UnavailableLlamaCppEstimator(),
            system_monitor=_SyntheticSystemMonitor(),
            gpu_monitor=_SyntheticGPUMonitor(),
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
