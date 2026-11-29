import argparse

from vramd.cli.execution import run_with_manager


def register_commands(subparsers) -> None:
    subparsers.add_parser(
        "status",
        help="Show application and resource status.",
    ).set_defaults(handler=handle_status)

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
        print(app.get_status())
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_version(args: argparse.Namespace) -> int:
    from vramd import __version__

    print(__version__)
    return 0