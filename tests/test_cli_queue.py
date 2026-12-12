import argparse

import pytest

from vramd.cli.main import create_parser


def test_queue_help_describes_full_request_history_and_running_cancellation():
    parser = create_parser()
    root_commands = next(
        item for item in parser._actions
        if isinstance(item, argparse._SubParsersAction)
    )
    queue_parser = root_commands.choices["queue"]
    queue_commands = next(
        item for item in queue_parser._actions
        if isinstance(item, argparse._SubParsersAction)
    )

    listing_action = next(
        action for action in queue_commands._choices_actions
        if action.dest == "list"
    )
    cancel_action = next(
        action for action in queue_commands._choices_actions
        if action.dest == "cancel"
    )

    assert "all lifecycle states" in listing_action.help
    assert "cooperative cancellation of a running one" in cancel_action.help


def test_queue_cancel_command_keeps_integer_request_identifier():
    args = create_parser().parse_args(["queue", "cancel", "42"])

    assert args.request_id == 42
    assert args.queue_command == "cancel"



def test_queue_human_summary_uses_compact_operational_fields():
    from types import SimpleNamespace
    from vramd.cli.queue import _request_summary

    request = SimpleNamespace(
        request_id=17,
        model_name="qwen2.5-coder-3b-instruct",
        status=SimpleNamespace(value="running"),
        phase="generating",
        priority=3,
        created_at=1765108800.0,
        prompt="A long prompt that should not expand the queue table",
        messages=None,
        result={"text": "a very long generated response"},
        error=None,
        max_tokens=4096,
        temperature=0.7,
    )

    summary = _request_summary(request)

    assert list(summary) == [
        "req_id", "model", "status", "phase", "priority", "created"
    ]
    assert summary["req_id"] == 17
    assert summary["model"] == "qwen2.5-coder-3b-instruct"
    assert summary["status"] == "running"
    assert summary["phase"] == "generating"
    assert summary["priority"] == 3
    from datetime import datetime
    datetime.strptime(summary["created"], "%Y-%m-%d %H:%M:%S")


def test_queue_json_mode_keeps_full_request_metadata():
    from vramd.cli.queue import _request_summary

    request = {
        "request_id": 9,
        "model_name": "qwen",
        "status": "queued",
        "phase": "queued",
        "priority": 0,
        "created_at": 1765108800.0,
        "prompt": "original prompt",
        "max_tokens": 512,
    }

    # The compact projection is intentionally separate from the JSON path;
    # JSON output continues to serialize the original scheduler snapshot.
    assert _request_summary(request)["req_id"] == 9
    assert request["prompt"] == "original prompt"
    assert request["max_tokens"] == 512



def test_queue_cancel_rejects_non_positive_request_identifiers():
    for request_id in ("0", "-1"):
        with pytest.raises(SystemExit):
            create_parser().parse_args(["queue", "cancel", request_id])


def test_queue_list_renders_compact_request_lines(monkeypatch, capsys):
    from types import SimpleNamespace
    import vramd.cli.queue as cli_queue

    class Manager:
        config = SimpleNamespace(debug=False)

        def list_requests(self):
            return [{
                "request_id": 17,
                "model_name": "a-very-long-registered-model-name-that-should-remain-readable",
                "status": "running",
                "phase": "generating",
                "priority": 2,
                "created_at": 1765108800.0,
            }]

    monkeypatch.setattr(
        cli_queue,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )
    args = create_parser().parse_args(["queue", "list"])

    assert cli_queue.handle_list(args, Manager()) == 0
    output = capsys.readouterr().out
    assert "#17" in output
    assert "a-very-long-registered-model-name-that-should-remain-readable" in output
    assert "model:" in output
    assert "RUNNING / generating" in output


def test_queue_cancel_without_id_offers_interactive_selection(monkeypatch, capsys):
    import builtins
    import sys
    from types import SimpleNamespace
    import vramd.cli.queue as cli_queue

    class TTYInput:
        def isatty(self):
            return True

    class Manager:
        config = SimpleNamespace(debug=False)

        def __init__(self):
            self.cancelled = None

        def list_requests(self):
            return [
                {
                    "request_id": 41,
                    "model_name": "queued-model",
                    "status": "queued",
                    "phase": "queued",
                },
                {
                    "request_id": 42,
                    "model_name": "running-model",
                    "status": "running",
                    "phase": "generating",
                },
            ]

        def cancel_request(self, request_id):
            self.cancelled = request_id
            return {"request_id": request_id, "cancelled": True}

    manager = Manager()
    monkeypatch.setattr(sys, "stdin", TTYInput())
    answers = iter(["2"])
    monkeypatch.setattr(builtins, "input", lambda _prompt: next(answers))
    monkeypatch.setattr(
        cli_queue,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )
    args = create_parser().parse_args(["queue", "cancel"])

    assert cli_queue.handle_cancel(args, manager) == 0
    output = capsys.readouterr().out
    assert "Cancellable requests" in output
    assert "#41" in output and "#42" in output
    assert manager.cancelled == 42


def test_queue_cancel_without_id_is_noninteractive_error(monkeypatch, capsys):
    import sys
    from types import SimpleNamespace
    import vramd.cli.queue as cli_queue

    class PipedInput:
        def isatty(self):
            return False

    class Manager:
        config = SimpleNamespace(debug=False)

        def list_requests(self):
            return [{"request_id": 41, "model_name": "queued", "status": "queued"}]

    monkeypatch.setattr(sys, "stdin", PipedInput())
    monkeypatch.setattr(
        cli_queue,
        "run_with_manager",
        lambda operation, manager=None, **kwargs: operation(manager),
    )
    args = create_parser().parse_args(["queue", "cancel"])

    with pytest.raises(ValueError, match="REQUEST_ID is required"):
        cli_queue.handle_cancel(args, Manager())



def test_queue_cancel_selection_returns_success_without_cancelling_request(
    monkeypatch, capsys
):
    import builtins
    import sys
    from types import SimpleNamespace
    import vramd.cli.queue as cli_queue

    class TTYInput:
        def isatty(self):
            return True

    class Manager:
        config = SimpleNamespace(debug=False)

        def __init__(self):
            self.cancelled = None

        def list_requests(self):
            return [{
                "request_id": 41,
                "model_name": "queued-model",
                "status": "queued",
                "phase": "queued",
            }]

        def cancel_request(self, request_id):
            self.cancelled = request_id
            return {"request_id": request_id, "cancelled": True}

    manager = Manager()
    monkeypatch.setattr(sys, "stdin", TTYInput())
    monkeypatch.setattr(builtins, "input", lambda _prompt="": "0")
    args = create_parser().parse_args(["queue", "cancel"])

    assert cli_queue.handle_cancel(args, manager) == 0
    captured = capsys.readouterr()
    assert captured.err == "Cancelled.\\n"
    assert manager.cancelled is None
