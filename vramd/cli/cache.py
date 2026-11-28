import argparse

from vramd.main import create_application

#TODO:get_cache_status() and clear_cache() are planned manager interfaces.

def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "cache",
        help="Inspect and manage the RAM cache.",
    )
    commands = parser.add_subparsers(dest="cache_command")

    status = commands.add_parser(
        "status",
        help="Show RAM cache status.",
    )
    status.set_defaults(handler=handle_status)

    clear = commands.add_parser(
        "clear",
        help="Clear cached model data.",
    )
    clear.set_defaults(handler=handle_clear)


def _run(operation) -> int:
    manager = create_application()
    try:
        result = operation(manager)
        if result is not None:
            print(result)
        return 0
    finally:
        manager.shutdown()


def handle_status(args: argparse.Namespace) -> int:
    return _run(lambda manager: manager.get_cache_status())


def handle_clear(args: argparse.Namespace) -> int:
    return _run(lambda manager: manager.clear_cache())