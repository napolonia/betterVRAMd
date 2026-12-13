import json
from argparse import Namespace
from types import SimpleNamespace

from vramd.cli.main import create_parser
from vramd.cli.model import handle_sleep


class SleepManager:
    config = SimpleNamespace(debug=False)

    def __init__(self):
        self.sleep_calls = []

    def list_models(self):
        return [
            {"name": "example-model"},
            {"name": "another-model"},
        ]

    def sleep_model(self, name):
        self.sleep_calls.append(name)
        return True


def test_model_sleep_command_parses_model_name():
    args = create_parser().parse_args(["model", "sleep", "example"])

    assert args.model_command == "sleep"
    assert args.name == "example"
    assert args.handler is handle_sleep


def test_model_sleep_uses_manager_lifecycle_and_reports_retained_worker(capsys):
    manager = SleepManager()
    args = Namespace(name="example", json=True, debug=False)

    assert handle_sleep(args, manager) == 0

    assert manager.sleep_calls == ["example-model"]
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "sleeping_model": "example-model",
        "retained": True,
    }
