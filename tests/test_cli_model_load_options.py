from types import SimpleNamespace
import json

import pytest

from vramd.cli.main import create_parser
from vramd.cli.model import handle_load


class ModelLoadManager:
    config = SimpleNamespace(debug=False)

    def __init__(self):
        self.options = None

    def load_model(self, name, **options):
        self.options = {"name": name, **options}
        return name or "default-model"


def test_model_load_accepts_explicit_gpu_policy(capsys):
    manager = ModelLoadManager()
    args = create_parser().parse_args([
        "model", "load", "qwen", "--gpu", "max",
        "--context", "8192", "--threads", "8", "--json",
    ])

    assert handle_load(args, manager) == 0
    assert manager.options == {
        "name": "qwen",
        "gpu": "max",
        "context_size": 8192,
        "threads": 8,
        "force": False,
        "progress_callback": manager.options["progress_callback"],
    }
    assert json.loads(capsys.readouterr().out)["loaded_model"] == "qwen"


def test_model_load_without_gpu_option_uses_application_policy():
    manager = ModelLoadManager()
    args = create_parser().parse_args(["model", "load", "qwen"])

    assert handle_load(args, manager) == 0
    assert manager.options.get("gpu") is None


def test_model_load_context_and_threads_are_optional():
    manager = ModelLoadManager()
    args = create_parser().parse_args(["model", "load", "qwen"])

    assert handle_load(args, manager) == 0
    assert manager.options.get("context_size") is None
    assert manager.options.get("threads") is None


def test_model_load_parses_numeric_gpu_ratio():
    args = create_parser().parse_args(["model", "load", "qwen", "--gpu", "0.5"])
    assert args.gpu == 0.5


@pytest.mark.parametrize("command", [
    ["model", "load", "qwen", "--gpu", "-0.1"],
    ["model", "load", "qwen", "--gpu", "1.1"],
    ["resource", "estimate", "qwen", "--gpu", "-0.1"],
    ["resource", "estimate", "qwen", "--gpu", "1.1"],
])
def test_model_and_resource_commands_share_gpu_ratio_validation(command):
    with pytest.raises(SystemExit):
        create_parser().parse_args(command)
