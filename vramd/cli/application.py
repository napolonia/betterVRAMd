import argparse

from vramd.main import create_application


def register_commands(subparsers) -> None:
    subparsers.add_parser(
        "status",
        help="Show application and resource status.",
    ).set_defaults(handler=handle_status)

    subparsers.add_parser(
        "version",
        help="Show betterVRAMd version.",
    ).set_defaults(handler=handle_version)


def handle_status(args: argparse.Namespace) -> int:
    manager = create_application()

    try:
        status = manager.get_status()
        print(status)
        return 0
    finally:
        manager.shutdown()


def handle_version(args: argparse.Namespace) -> int:
    from vramd import __version__

    print(__version__)
    return 0