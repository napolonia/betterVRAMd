"""Command construction tests for the owned llama.cpp worker."""

from vramd.core.config import VRAMdConfig
from vramd.inference.llama_cpp import LlamaCppBackend


def test_worker_command_enables_jinja_for_native_tool_call_parsing(tmp_path):
    server = tmp_path / "llama-server"
    model = tmp_path / "model.gguf"
    server.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    server.chmod(0o755)
    model.write_bytes(b"test")

    backend = LlamaCppBackend(VRAMdConfig(llama_server=server))
    command = backend.build_command(model, gpu_layers=0)

    assert command[0] == str(server.resolve())
    assert command[command.index("--parallel") + 1] == "1"
    assert command.index("--parallel") < command.index("--jinja")
    assert command.count("--jinja") == 1
