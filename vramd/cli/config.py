import argparse
from pathlib import Path

from vramd.cli.execution import report_error, run_with_manager
from vramd.cli.output import add_output_options, emit
from vramd.core.config import load_config

# The CLI execution layer handles exceptions and non-zero exit codes.


def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "config",
        help="Inspect and validate application configuration.",
    )
    commands = parser.add_subparsers(dest="config_command")

    show = commands.add_parser(
        "show",
        help="Display the active configuration.",
    )
    add_output_options(show, json_output=True)
    show.set_defaults(handler=handle_show)

    validate = commands.add_parser(
        "validate",
        help="Validate the application configuration.",
    )
    validate.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Path to an alternative TOML configuration file.",
    )
    add_output_options(validate, json_output=True)
    validate.set_defaults(
        handler=handle_validate,
        requires_manager=False,
    )

def handle_show(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        emit(app.get_config(), title="betterVRAMd configuration", json_output=getattr(args, "json", False))
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_validate(args: argparse.Namespace) -> int:
    try:
        if args.file is not None:
            load_config(args.file)
        else:
            load_config()

        emit({"valid": True}, title="Configuration validation", json_output=getattr(args, "json", False))
        return 0

    except Exception as exc:
        report_error(exc, getattr(args, "debug", False))
        return 1