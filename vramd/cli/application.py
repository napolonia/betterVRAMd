import argparse

from vramd.cli.execution import run_with_manager
from vramd.cli.output import add_output_options, emit


def register_commands(subparsers) -> None:
    status = subparsers.add_parser(
        "status",
        help="Show application and resource status.",
    )
    add_output_options(status, json_output=True)
    status.set_defaults(handler=handle_status)

    subparsers.add_parser(
        "version",
        help="Show betterVRAMd version.",
    ).set_defaults(
        handler=handle_version,
        requires_manager=False,
    )


def handle_status(
    args: argparse.Namespace,
    manager=None,
) -> int:
    def operation(app):
        emit(
            app.get_status(),
            title="betterVRAMd status",
            json_output=getattr(args, "json", False),
        )
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_version(args: argparse.Namespace) -> int:
    from vramd import __version__

    print(__version__)
    return 0