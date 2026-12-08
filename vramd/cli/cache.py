import argparse

from vramd.cli.execution import run_with_manager
from vramd.cli.output import add_output_options, emit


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
    add_output_options(status, json_output=True)
    status.set_defaults(handler=handle_status)

    clear = commands.add_parser(
        "clear",
        help="Clear cached model mappings from RAM without unregistering models.",
        description=(
            "Releases cached model mappings from RAM. Registered model metadata is preserved; "
            "this does not unload an active inference worker or unregister a model."
        ),
    )
    add_output_options(clear, json_output=True)
    clear.set_defaults(handler=handle_clear)


def handle_status(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.get_cache_status(), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_clear(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        app.clear_cache()
        return _print_result(
            {"cleared": True, "cache": app.get_cache_status()},
            args,
        )

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def _print_result(result, args) -> int:
    emit(
        result,
        title="betterVRAMd cache",
        json_output=getattr(args, "json", False),
    )
    return 0
