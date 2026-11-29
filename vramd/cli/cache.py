import argparse

from vramd.cli.execution import run_with_manager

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


def handle_status(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.get_cache_status()),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_clear(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.clear_cache()),
        manager,
        debug=getattr(args, "debug", None),
    )


def _print_result(result) -> int:
    if result is not None:
        print(result)
    return 0