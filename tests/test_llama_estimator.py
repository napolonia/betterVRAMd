import subprocess
from types import SimpleNamespace

from vramd.models.llama_estimator import LlamaCppMemoryEstimator


def make_estimator(tmp_path):
    executable = tmp_path / "llama-fit-params"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o755)
    config = SimpleNamespace(
        llama_fit_params=executable,
        llama_server=tmp_path / "llama-server",
        threads=8,
        device_index=2,
        project_root=tmp_path,
    )
    return LlamaCppMemoryEstimator(config), executable


def write_input(path):
    path.write_bytes(b"gguf-placeholder")
    return path


def test_parse_rows_separates_main_model_and_projector_components():
    rows = LlamaCppMemoryEstimator._parse_rows(
        "CUDA0 100 20 30\n"
        "Host 200 0 0\n"
        "MMProj CUDA0 65\n"
        "MMProj Host 10\n"
    )

    assert [(row["device"], row["component"]) for row in rows] == [
        ("CUDA0", "model"),
        ("Host", "model"),
        ("CUDA0", "mmproj"),
        ("Host", "mmproj"),
    ]
    assert [row["total_mb"] for row in rows] == [150, 200, 65, 10]
    assert "model_mb" not in rows[2]
    assert "compute_mb" not in rows[2]


def test_estimate_passes_mmproj_and_reports_combined_and_projector_totals(
    tmp_path, monkeypatch
):
    estimator, executable = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    mmproj = write_input(tmp_path / "mmproj.gguf")
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return SimpleNamespace(
            returncode=0,
            stdout=(
                "CUDA0 100 20 30\n"
                "Host 200 0 0\n"
                "MMProj CUDA0 65\n"
                "MMProj Host 10\n"
            ),
            stderr="",
        )

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        fake_run,
    )
    result = estimator.estimate(
        model,
        context_size=2048,
        gpu_layers=8,
        mmproj_path=mmproj,
        parallel_requests=1,
    )

    command = captured["command"]
    assert command[0] == str(executable)
    assert command[command.index("--mmproj") + 1] == str(mmproj.resolve())
    assert "--no-mmproj-offload" not in command
    assert result["available"] is True
    assert result["projector_included"] is True
    assert result["estimated_vram_mb"] == 215
    assert result["estimated_ram_mb"] == 210
    assert result["projector_estimated_vram_mb"] == 65
    assert result["projector_estimated_ram_mb"] == 10


def test_estimate_uses_requested_thread_count(tmp_path, monkeypatch):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return SimpleNamespace(
            returncode=0,
            stdout="CUDA0 100 20 30\nHost 200 0 0\n",
            stderr="",
        )

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        fake_run,
    )
    estimator.estimate(
        model,
        context_size=4096,
        gpu_layers=8,
        parallel_requests=2,
        threads=12,
    )

    command = captured["command"]
    assert command[command.index("--ctx-size") + 1] == "4096"
    assert command[command.index("--parallel") + 1] == "2"
    assert command[command.index("--threads") + 1] == "12"
    assert command[command.index("--device") + 1] == "CUDA2"


def test_estimate_without_mmproj_does_not_pass_projector_argument(
    tmp_path, monkeypatch
):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return SimpleNamespace(
            returncode=0,
            stdout="CUDA0 100 20 30\nHost 200 0 0\n",
            stderr="",
        )

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        fake_run,
    )
    result = estimator.estimate(
        model,
        context_size=2048,
        gpu_layers=8,
    )

    assert "--mmproj" not in captured["command"]
    assert result["projector_included"] is True
    assert result["projector_estimated_vram_mb"] is None
    assert result["projector_estimated_ram_mb"] is None
    assert result["estimated_vram_mb"] == 150
    assert result["estimated_ram_mb"] == 200


def test_missing_mmproj_returns_unavailable_without_running_helper(
    tmp_path, monkeypatch
):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    called = False

    def fake_run(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("helper must not run for a missing projector")

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        fake_run,
    )
    result = estimator.estimate(
        model,
        context_size=2048,
        gpu_layers=8,
        mmproj_path=tmp_path / "missing-mmproj.gguf",
    )

    assert result["available"] is False
    assert result["projector_included"] is False
    assert result["projector_estimated_vram_mb"] is None
    assert called is False


def test_missing_projector_rows_are_unknown_not_zero(
    tmp_path, monkeypatch
):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    mmproj = write_input(tmp_path / "mmproj.gguf")

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout="CUDA0 100 20 30\nHost 200 0 0\n",
            stderr="",
        ),
    )
    result = estimator.estimate(
        model,
        context_size=2048,
        gpu_layers=8,
        mmproj_path=mmproj,
    )

    assert result["projector_included"] is False
    assert result["projector_estimated_vram_mb"] is None
    assert result["projector_estimated_ram_mb"] is None
    assert any(
        "conservative projector file-size allowance" in warning
        for warning in result["warnings"]
    )


def test_cpu_only_estimate_disables_projector_gpu_offload(
    tmp_path, monkeypatch
):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    mmproj = write_input(tmp_path / "mmproj.gguf")
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return SimpleNamespace(
            returncode=0,
            stdout=(
                "Host 200 20 30\n"
                "MMProj Host 80\n"
            ),
            stderr="",
        )

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        fake_run,
    )
    result = estimator.estimate(
        model,
        context_size=2048,
        gpu_layers=0,
        mmproj_path=mmproj,
    )

    assert "--no-mmproj-offload" in captured["command"]
    assert result["projector_included"] is True
    assert result["projector_estimated_ram_mb"] == 80
    assert result["projector_estimated_vram_mb"] == 0


def test_projector_only_rows_are_not_a_complete_estimate(
    tmp_path, monkeypatch
):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    mmproj = write_input(tmp_path / "mmproj.gguf")

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=0,
            stdout="MMProj CUDA0 65\n",
            stderr="",
        ),
    )
    result = estimator.estimate(
        model,
        context_size=2048,
        gpu_layers=8,
        mmproj_path=mmproj,
    )

    assert result["available"] is False
    assert result["projector_included"] is False
    assert any(
        "without a main-model memory breakdown" in warning
        for warning in result["warnings"]
    )



def test_missing_helper_executable_returns_unavailable_without_running_it(
    tmp_path, monkeypatch
):
    missing = tmp_path / "missing-fit-params"
    estimator = LlamaCppMemoryEstimator(SimpleNamespace(
        llama_fit_params=missing,
        llama_server=tmp_path / "llama-server",
        threads=8,
    ))
    model = write_input(tmp_path / "model.gguf")

    def unexpected_run(*args, **kwargs):
        raise AssertionError("an unavailable helper must not be launched")

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        unexpected_run,
    )
    result = estimator.estimate(model, context_size=2048, gpu_layers=8)

    assert result["available"] is False
    assert result["projector_included"] is True
    assert "executable is unavailable" in result["warnings"][0]


def test_missing_model_returns_unavailable_without_running_helper(
    tmp_path, monkeypatch
):
    estimator, _ = make_estimator(tmp_path)

    def unexpected_run(*args, **kwargs):
        raise AssertionError("a missing model must not be passed to the helper")

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        unexpected_run,
    )
    result = estimator.estimate(
        tmp_path / "missing-model.gguf",
        context_size=2048,
        gpu_layers=8,
    )

    assert result["available"] is False
    assert "Model file is unavailable" in result["warnings"][0]


def test_helper_timeout_returns_unavailable(tmp_path, monkeypatch):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")

    def timeout(command, **kwargs):
        raise subprocess.TimeoutExpired(command, timeout=kwargs["timeout"])

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        timeout,
    )
    result = estimator.estimate(model, context_size=2048, gpu_layers=8)

    assert result["available"] is False
    assert "exceeded its 60-second timeout" in result["warnings"][0]


def test_helper_start_error_returns_unavailable(tmp_path, monkeypatch):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")

    def fail_to_start(*args, **kwargs):
        raise OSError("spawn failed")

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        fail_to_start,
    )
    result = estimator.estimate(model, context_size=2048, gpu_layers=8)

    assert result["available"] is False
    assert "Could not start llama-fit-params: spawn failed" in result["warnings"][0]


def test_nonzero_helper_exit_returns_unavailable_with_diagnostic(
    tmp_path, monkeypatch
):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        lambda *args, **kwargs: SimpleNamespace(
            returncode=2,
            stdout="",
            stderr="unsupported estimate option",
        ),
    )

    result = estimator.estimate(model, context_size=2048, gpu_layers=8)

    assert result["available"] is False
    assert "llama-fit-params failed" in result["warnings"][0]
    assert "unsupported estimate option" in result["warnings"][0]


def test_helper_uses_estimate_only_arguments_and_bounded_subprocess_options(
    tmp_path, monkeypatch
):
    estimator, executable = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return SimpleNamespace(
            returncode=0,
            stdout="CUDA0 100 20 30\n",
            stderr="",
        )

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        fake_run,
    )
    result = estimator.estimate(
        model,
        context_size=4096,
        gpu_layers=12,
        parallel_requests=2,
    )

    command = captured["command"]
    assert command[0] == str(executable)
    assert command[command.index("--fit-print") + 1] == "on"
    assert command[command.index("--ctx-size") + 1] == "4096"
    assert command[command.index("--n-gpu-layers") + 1] == "12"
    assert command[command.index("--parallel") + 1] == "2"
    assert command[command.index("--cache-type-k") + 1] == "f16"
    assert command[command.index("--cache-type-v") + 1] == "f16"
    assert "--kv-offload" in command
    assert captured["kwargs"] == {
        "capture_output": True,
        "text": True,
        "timeout": 60,
        "check": False,
    }
    assert result["available"] is True


def test_relative_helper_path_is_resolved_under_project_root(tmp_path):
    project = tmp_path / "project"
    binary_dir = project / "build" / "bin"
    binary_dir.mkdir(parents=True)
    helper = binary_dir / "llama-fit-params"
    helper.write_text("#!/bin/sh\\nexit 0\\n", encoding="utf-8")
    helper.chmod(0o755)
    estimator = LlamaCppMemoryEstimator(SimpleNamespace(
        llama_fit_params=None,
        llama_server=binary_dir / "llama-server",
        project_root=project,
        threads=4,
        device_index=0,
    ))
    assert estimator._executable() == helper.resolve()


def test_missing_helper_configuration_does_not_resolve_to_current_directory():
    estimator = LlamaCppMemoryEstimator(SimpleNamespace(
        llama_fit_params=None,
        llama_server=None,
        project_root=None,
        threads=4,
        device_index=0,
    ))
    assert estimator._executable() is None


def test_estimate_uses_system_ram_kv_cache_option(tmp_path, monkeypatch):
    estimator, _ = make_estimator(tmp_path)
    model = write_input(tmp_path / "model.gguf")
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        return SimpleNamespace(
            returncode=0,
            stdout="CUDA0 100 20 30\nHost 200 0 0\n",
            stderr="",
        )

    monkeypatch.setattr(
        "vramd.models.llama_estimator.subprocess.run",
        fake_run,
    )
    estimate = estimator.estimate(
        model,
        context_size=4096,
        gpu_layers=8,
        parallel_requests=2,
        kv_cache_placement="ram",
    )

    assert estimate["kv_cache_placement"] == "ram"
    command = captured["command"]
    assert "--no-kv-offload" in command
    assert "--kv-offload" not in command
    assert command[command.index("--n-gpu-layers") + 1] == "8"
    assert command[command.index("--parallel") + 1] == "2"
