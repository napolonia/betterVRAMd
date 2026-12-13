import json
from argparse import Namespace
from types import SimpleNamespace

from vramd.cli.main import create_parser
from vramd.cli.model import handle_sleep


class SleepManager:
    config = SimpleNamespace(debug=False)

    def __init__(self, states):
        self.states = states
        self.sleep_calls = []

    def list_models(self):
        return [
            {"name": name, "state": state}
            for name, state in self.states
        ]

    def sleep_model(self, name):
        self.sleep_calls.append(name)
        return True


def test_model_sleep_command_needs_no_model_name():
    args = create_parser().parse_args(["model", "sleep"])

    assert args.model_command == "sleep"
    assert not hasattr(args, "name")
    assert args.handler is handle_sleep


def test_model_sleep_targets_the_only_awake_model(capsys):
    manager = SleepManager([
        ("sleeping-model", "sleeping"),
        ("awake-model", "running"),
    ])
    args = Namespace(json=True, debug=False)

    assert handle_sleep(args, manager) == 0

    assert manager.sleep_calls == ["awake-model"]
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "sleeping_model": "awake-model",
        "retained": True,
    }


def test_model_sleep_reports_when_nothing_is_awake(capsys):
    manager = SleepManager([
        ("sleeping-model", "sleeping"),
        ("registered-model", "registered"),
    ])
    args = Namespace(json=True, debug=False)

    assert handle_sleep(args, manager) == 0

    assert manager.sleep_calls == []
    result = json.loads(capsys.readouterr().out)
    assert result == {
        "sleeping_model": None,
        "message": "No model is currently awake.",
    }


def test_model_sleep_refuses_ambiguous_multiple_awake_models(capsys):
    manager = SleepManager([
        ("awake-one", "running"),
        ("awake-two", "running"),
    ])
    args = Namespace(json=True, debug=False)

    assert handle_sleep(args, manager) != 0

    captured = capsys.readouterr()
    assert "Cannot sleep a model safely: multiple models are awake" in captured.err
    assert "awake-one, awake-two" in captured.err
    assert captured.out == ""
    assert manager.sleep_calls == []
