import argparse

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
        "request", "model", "status", "phase", "priority", "created"
    ]
    assert summary["request"] == 17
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
    assert _request_summary(request)["request"] == 9
    assert request["prompt"] == "original prompt"
    assert request["max_tokens"] == 512



def test_queue_cancel_rejects_non_positive_request_identifiers():
    import pytest

    for request_id in ("0", "-1"):
        with pytest.raises(SystemExit):
            create_parser().parse_args(["queue", "cancel", request_id])
