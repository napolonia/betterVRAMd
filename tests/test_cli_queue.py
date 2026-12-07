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

    listing_help = queue_commands.choices["list"].format_help()
    cancel_help = queue_commands.choices["cancel"].format_help()

    assert "all lifecycle states" in listing_help
    assert "cooperative cancellation of a running one" in cancel_help


def test_queue_cancel_command_keeps_integer_request_identifier():
    args = create_parser().parse_args(["queue", "cancel", "42"])

    assert args.request_id == 42
    assert args.queue_command == "cancel"
