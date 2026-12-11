import argparse
from datetime import datetime

from vramd.cli.execution import run_with_manager
from vramd.cli.output import add_output_options, emit, render_panel
from vramd.cli.utils import positive_int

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
    cancel.add_argument(
        "request_id",
        type=positive_int,
        metavar="REQUEST_ID",
        help="Numeric request ID shown by 'vramd queue list'.",
    )
    add_output_options(cancel, json_output=True)
    cancel.set_defaults(handler=handle_cancel)


def handle_status(args: argparse.Namespace, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.get_queue_status(), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_list(args: argparse.Namespace, manager=None) -> int:
    def _list(app):
        requests = app.list_requests()
        if getattr(args, "json", False):
            return _print_result(requests, args)
        summaries = [_request_summary(request) for request in requests]
        if not summaries:
            print("(no entries)")
            return 0
        # A vertical request panel keeps long model names readable on narrow
        # terminals instead of squeezing every column into a tiny table.
        for summary in summaries:
            request_id = summary.get("req_id", "?")
            print(render_panel(f"Queue request {request_id}", summary))
        return 0

    return run_with_manager(
        _list,
        manager,
        debug=getattr(args, "debug", None),
    )


def _request_summary(request) -> dict:
    """Return the operational fields that fit a human-readable queue listing."""
    def value(name, default=None):
        if isinstance(request, dict):
            return request.get(name, default)
        return getattr(request, name, default)

    created_at = value("created_at")
    if isinstance(created_at, (int, float)):
        created_at = datetime.fromtimestamp(created_at).astimezone().strftime(
            "%Y-%m-%d %H:%M:%S"
        )
    elif created_at is None:
        created_at = "Unknown"

    status = value("status", "unknown")
    status = getattr(status, "value", status)
    return {
        "req_id": value("request_id", "?"),
        "model": value("model_name", "Unknown"),
        "status": status,
        "phase": value("phase", "unknown"),
        "priority": value("priority", 0),
        "created": created_at,
    }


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
