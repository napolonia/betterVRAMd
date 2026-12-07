from types import SimpleNamespace
import json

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
    args = create_parser().parse_args(["model", "load", "qwen", "--gpu", "max", "--json"])

    assert handle_load(args, manager) == 0
    assert manager.options == {
        "name": "qwen",
        "gpu": "max",
        "force": False,
        "progress_callback": manager.options["progress_callback"],
    }
    assert json.loads(capsys.readouterr().out)["loaded_model"] == "qwen"


def test_model_load_without_gpu_option_uses_application_policy():
    manager = ModelLoadManager()
    args = create_parser().parse_args(["model", "load", "qwen"])

    assert handle_load(args, manager) == 0
    assert manager.options["gpu"] is None
