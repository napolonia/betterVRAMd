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
    assert json.loads(capsys.readouterr().out)["worker_options"]["threads"] == 8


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
