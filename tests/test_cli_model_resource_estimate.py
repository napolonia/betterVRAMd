import json
from types import SimpleNamespace

from vramd.cli.main import create_parser
import vramd.cli.model as cli_model
import vramd.cli.resource as cli_resource


class EstimateManager:
    config = SimpleNamespace(debug=False)

    def __init__(self):
        self.estimate_call = None
        self.load_call = None

    def list_models(self):
        return [{"name": "demo"}]

    def get_default_model(self):
        return "demo"

    def estimate_model_memory(self, name, **options):
        self.estimate_call = (name, options)
        return {"model": name, "worker_options": options}

    def load_model(self, name, **options):
        self.load_call = (name, options)
        return name

    def sleep_model(self, _model):
        return True


def _run_directly(monkeypatch, module):
    monkeypatch.setattr(
        module,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )


def test_model_load_estimate_uses_load_options_without_loading(monkeypatch, capsys):
    manager = EstimateManager()
    _run_directly(monkeypatch, cli_model)
    args = create_parser().parse_args([
        "model", "load", "demo", "--estimate",
        "--gpu", "0.5", "--context", "8192",
        "--parallel", "3", "--threads", "6", "--json",
    ])

    assert cli_model.handle_load(args, manager) == 0
    assert manager.estimate_call == (
        "demo",
        {
            "gpu": 0.5,
            "context_size": 8192,
            "parallel_requests": 3,
            "threads": 6,
        },
    )
    assert manager.load_call is None
    assert json.loads(capsys.readouterr().out)["worker_options"]["parallel_requests"] == 3


def test_model_load_forwards_parallel_slots(monkeypatch, capsys):
    manager = EstimateManager()
    _run_directly(monkeypatch, cli_model)
    args = create_parser().parse_args([
        "model", "load", "demo", "--parallel", "4", "--quiet", "--json",
    ])

    assert cli_model.handle_load(args, manager) == 0
    assert manager.load_call[0] == "demo"
    assert manager.load_call[1]["parallel_requests"] == 4


def test_resource_estimate_accepts_full_worker_options(monkeypatch, capsys):
    manager = EstimateManager()
    _run_directly(monkeypatch, cli_resource)
    args = create_parser().parse_args([
        "resource", "estimate", "demo",
        "--gpu", "max", "--context-size", "4096",
        "--parallel", "2", "--threads", "8", "--json",
    ])

    assert cli_resource.handle_estimate(args, manager) == 0
    assert manager.estimate_call == (
        "demo",
        {
            "gpu": "max",
            "context_size": 4096,
            "parallel_requests": 2,
            "threads": 8,
        },
    )
    captured = capsys.readouterr()
    assert json.loads(captured.out)["worker_options"]["threads"] == 8
    assert "Calculating resource requirements for demo..." in captured.err


def test_resource_estimate_without_model_lists_registered_models(monkeypatch, capsys):
    manager = EstimateManager()
    _run_directly(monkeypatch, cli_resource)
    args = create_parser().parse_args(["resource", "estimate"])

    assert cli_resource.handle_estimate(args, manager) == 0
    output = capsys.readouterr().out
    assert "demo" in output
    assert manager.estimate_call is None


def test_resource_estimate_list_flag_lists_models_as_json(monkeypatch, capsys):
    manager = EstimateManager()
    _run_directly(monkeypatch, cli_resource)
    args = create_parser().parse_args(["resource", "estimate", "--list", "--json"])

    assert cli_resource.handle_estimate(args, manager) == 0
    assert json.loads(capsys.readouterr().out)[0]["name"] == "demo"
    assert manager.estimate_call is None


def test_resource_estimate_accepts_unique_model_prefix(monkeypatch, capsys):
    manager = EstimateManager()
    _run_directly(monkeypatch, cli_resource)
    args = create_parser().parse_args(["resource", "estimate", "de", "--json"])

    assert cli_resource.handle_estimate(args, manager) == 0
    assert manager.estimate_call[0] == "demo"


def test_resource_estimate_human_output_summarizes_memory_and_warnings(monkeypatch, capsys):
    manager = EstimateManager()
    manager.estimate_model_memory = lambda name, **options: {
        "mode": "hybrid",
        "gpu_layers": 20,
        "total_layers": 33,
        "feasible": True,
        "estimated_ram_mb": 1800.5,
        "estimated_vram_mb": 2200.25,
        "available_ram_mb": 8000,
        "available_vram_mb": 3500,
        "context_size": 8192,
        "effective_context_size": 8192,
        "parallel_requests": 1,
        "estimated_kv_ram_mb": 100,
        "estimated_kv_vram_mb": 150,
        "kv_cache_estimated": True,
        "estimated_recurrent_ram_mb": 0,
        "estimated_recurrent_vram_mb": 0,
        "recurrent_state_estimated": True,
        "estimated_auxiliary_ram_mb": 0,
        "estimated_auxiliary_vram_mb": 0,
        "warnings": ["Runtime buffers are not included."],
    }
    _run_directly(monkeypatch, cli_resource)
    args = create_parser().parse_args(["resource", "estimate", "demo"])

    assert cli_resource.handle_estimate(args, manager) == 0
    output = capsys.readouterr().out
    assert "Model resource estimate" in output
    assert "Estimated RAM (MiB)" in output
    assert "2200.25" in output
    assert "KV Cache" in output
    assert "Runtime buffers are not included." in output
    assert "worker_options" not in output


def test_measured_estimate_uses_compact_key_value_output(capsys, monkeypatch):
    monkeypatch.setattr(
        cli_resource.shutil,
        "get_terminal_size",
        lambda _fallback: SimpleNamespace(columns=54, lines=24),
    )
    cli_resource._emit_measured_estimate({
        "model_size": "1234 MiB",
        "buffers": {
            "compute": "456 MiB",
            "output": "78 MiB",
        },
        "notes": ["first", "second"],
    })

    output = capsys.readouterr().out
    assert "llama.cpp measured estimate:" in output
    assert "model_size: 1234 MiB" in output
    assert "buffers:" in output
    assert "compute: 456 MiB" in output
    assert "notes: first, second" in output
    assert " | " not in output


def test_model_load_estimate_uses_resource_estimate_presentation_and_status(monkeypatch, capsys):
    manager = EstimateManager()
    manager.estimate_model_memory = lambda name, **options: {
        "mode": "hybrid",
        "gpu_layers": 20,
        "total_layers": 33,
        "feasible": True,
        "estimated_ram_mb": 1800.5,
        "estimated_vram_mb": 2200.25,
        "available_ram_mb": 8000,
        "available_vram_mb": 3500,
        "context_size": 8192,
        "effective_context_size": 8192,
        "parallel_requests": 1,
        "estimated_kv_ram_mb": 100,
        "estimated_kv_vram_mb": 150,
        "kv_cache_estimated": True,
        "estimated_recurrent_ram_mb": 0,
        "estimated_recurrent_vram_mb": 0,
        "recurrent_state_estimated": True,
        "estimated_auxiliary_ram_mb": 0,
        "estimated_auxiliary_vram_mb": 0,
        "warnings": ["Runtime buffers are not included."],
    }
    _run_directly(monkeypatch, cli_model)
    args = create_parser().parse_args(["model", "load", "demo", "--estimate"])

    assert cli_model.handle_load(args, manager) == 0
    captured = capsys.readouterr()
    assert "Model resource estimate" in captured.out
    assert "Estimated RAM (MiB)" in captured.out
    assert "2200.25" in captured.out
    assert "KV Cache" in captured.out
    assert "Runtime buffers are not included." in captured.out
    assert "Calculating resource requirements for demo..." in captured.err
    assert manager.load_call is None
