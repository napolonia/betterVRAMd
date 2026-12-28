from pathlib import Path
from types import SimpleNamespace
import subprocess

from vramd.models.llama_estimator import LlamaCppMemoryEstimator


def _estimator(tmp_path):
    executable = tmp_path / "llama-fit-params"
    executable.write_text("", encoding="utf-8")
    executable.chmod(0o755)
    model = tmp_path / "model.gguf"
    model.write_bytes(b"GGUF")
    config = SimpleNamespace(
        llama_server=tmp_path / "llama-server",
        llama_fit_params=executable,
        threads=4,
    )
    return LlamaCppMemoryEstimator(config), model


def test_llama_estimator_parses_device_and_host_breakdown(tmp_path, monkeypatch):
    estimator, model = _estimator(tmp_path)
    calls = []

    def fake_run(command, **kwargs):
        calls.append((command, kwargs))
        return subprocess.CompletedProcess(
            command,
            0,
            stdout=(
                "NVIDIA GeForce GTX 1060 1200 256 384\n"
                "Host 700 64 32\n"
            ),
            stderr="",
        )

    monkeypatch.setattr("vramd.models.llama_estimator.subprocess.run", fake_run)
    result = estimator.estimate(
        model,
        context_size=4096,
        gpu_layers=17,
        parallel_requests=2,
    )

    assert result["available"] is True
    assert result["estimated_vram_mb"] == 1840
    assert result["estimated_ram_mb"] == 796
    assert result["devices"][0]["device"] == "NVIDIA GeForce GTX 1060"
    assert result["devices"][0]["model_mb"] == 1200
    command, kwargs = calls[0]
    assert command[command.index("--ctx-size") + 1] == "4096"
    assert command[command.index("--n-gpu-layers") + 1] == "17"
    assert command[command.index("--cache-type-k") + 1] == "f16"
    assert command[command.index("--parallel") + 1] == "2"
    assert command[command.index("--fit-print"):command.index("--fit-print") + 2] == ["--fit-print", "on"]
    assert command[-1] == "--kv-offload"
    assert kwargs["timeout"] == estimator.TIMEOUT_SECONDS


def test_llama_estimator_marks_projector_as_not_included(tmp_path, monkeypatch):
    estimator, model = _estimator(tmp_path)
    projector = tmp_path / "mmproj.gguf"
    projector.write_bytes(b"GGUF")

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 0, "GPU0 10 20 30\nHost 40 50 60\n", ""
        ),
    )
    result = estimator.estimate(
        model,
        context_size=2048,
        gpu_layers=4,
        mmproj_path=projector,
    )

    assert result["available"] is True
    assert result["projector_included"] is False
    assert any("projector" in warning.lower() for warning in result["warnings"])


def test_llama_estimator_reports_missing_executable(tmp_path):
    model = tmp_path / "model.gguf"
    model.write_bytes(b"GGUF")
    config = SimpleNamespace(
        llama_server=tmp_path / "llama-server",
        llama_fit_params=None,
        threads=4,
    )

    result = LlamaCppMemoryEstimator(config).estimate(
        model,
        context_size=2048,
        gpu_layers=0,
    )

    assert result["available"] is False
    assert result["estimated_ram_mb"] is None
    assert "unavailable" in result["warnings"][0]


def test_llama_estimator_reports_timeout(tmp_path, monkeypatch):
    estimator, model = _estimator(tmp_path)

    def fake_run(command, **kwargs):
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    monkeypatch.setattr("vramd.models.llama_estimator.subprocess.run", fake_run)
    result = estimator.estimate(
        model,
        context_size=2048,
        gpu_layers=0,
    )

    assert result["available"] is False
    assert "timeout" in result["warnings"][0].lower()


def test_llama_estimator_rejects_unparseable_output(tmp_path, monkeypatch):
    estimator, model = _estimator(tmp_path)
    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        lambda command, **kwargs: subprocess.CompletedProcess(
            command, 0, "no estimate here\n", ""
        ),
    )

    result = estimator.estimate(
        model,
        context_size=2048,
        gpu_layers=0,
    )

    assert result["available"] is False
    assert "no parseable" in result["warnings"][0]
