import argparse

from vramd.cli.execution import run_with_manager
from vramd.cli.output import add_output_options, emit

def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "queue",
        help="Inspect and manage inference requests.",
    )
    commands = parser.add_subparsers(dest="queue_command")

    status = commands.add_parser(
        "status",
        help="Show queue status.",
    )
    add_output_options(status, json_output=True)
    status.set_defaults(handler=handle_status)

    listing = commands.add_parser(
        "list",
        help="List inference requests across all lifecycle states.",
    )
    add_output_options(listing, json_output=True)
    listing.set_defaults(handler=handle_list)

    cancel = commands.add_parser(
        "cancel",
        help="Cancel a queued request or request cooperative cancellation of a running one.",
    )
    cancel.add_argument("request_id", type=int)
    add_output_options(cancel, json_output=True)
    cancel.set_defaults(handler=handle_cancel)


def handle_status(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.get_queue_status(), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_list(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.list_requests(), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_cancel(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(
            app.cancel_request(args.request_id), args
        ),
        manager,
        debug=getattr(args, "debug", None),
    )


def _print_result(result, args) -> int:
    emit(
        result,
        title="betterVRAMd queue",
        json_output=getattr(args, "json", False),
    )
    return 0
