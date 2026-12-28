"""Worker command construction tests."""

from vramd.core.config import VRAMdConfig
from vramd.inference.llama_cpp import LlamaCppBackend


def test_worker_command_enables_jinja_for_template_aware_tool_calls(tmp_path):
    executable = tmp_path / "llama-server"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"test")

    backend = LlamaCppBackend(VRAMdConfig(llama_server=executable))
    command = backend.build_command(model, gpu_layers=0)

    assert "--jinja" in command
    assert "--kv-offload" in command
    assert command.index("--jinja") < command.index("--no-webui")


def test_system_ram_kv_cache_does_not_change_weight_gpu_placement(tmp_path):
    executable = tmp_path / "llama-server"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"test")

    backend = LlamaCppBackend(VRAMdConfig(
        llama_server=executable,
        kv_cache_placement="ram",
    ))
    command = backend.build_command(model, gpu_layers=7)

    assert "--no-kv-offload" in command
    assert "--kv-offload" not in command
    assert command[command.index("--n-gpu-layers") + 1] == "7"
