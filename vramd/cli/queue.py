import argparse
import shutil
import textwrap
import sys
from datetime import datetime

from vramd.cli.execution import CommandCancelled, run_with_manager
from vramd.cli.output import add_output_options, emit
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
        epilog=(
            "Examples:\n"
            "  vramd queue list\n"
            "  vramd queue cancel 123\n"
            "When REQUEST_ID is omitted, an interactive terminal offers a selection. "
            "In non-interactive use, run 'vramd queue list' to find an ID."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    cancel.add_argument(
        "request_id",
        nargs="?",
        type=positive_int,
        metavar="REQUEST_ID",
        help=(
            "Request ID; omit in an interactive terminal to choose from cancellable requests. "
            "In non-interactive use, run 'vramd queue list' to find an ID."
        ),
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
        # Keep the queue scannable while allowing long model names to wrap.
        width = max(40, shutil.get_terminal_size((100, 24)).columns)
        print("Inference queue")
        print("=" * 15)
        for summary in summaries:
            request_id = summary.get("req_id", "?")
            status = str(summary.get("status", "unknown")).upper()
            phase = summary.get("phase", "unknown")
            priority = summary.get("priority", 0)
            created = summary.get("created", "Unknown")
            print(f"#{request_id}  {status} / {phase}  priority={priority}  created={created}")
            model_line = f"  model: {summary.get('model', 'Unknown')}"
            print(textwrap.fill(
                model_line,
                width=width,
                subsequent_indent="         ",
                break_long_words=True,
                break_on_hyphens=False,
            ))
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
    def operation(app):
        request_id = args.request_id
        if request_id is None:
            requests = []
            for request in app.list_requests():
                summary = _request_summary(request)
                if str(summary["status"]).lower() in {"queued", "running"}:
                    requests.append(summary)
            if not requests:
                print("There are no queued or running requests to cancel.")
                return 0
            if getattr(args, "json", False):
                raise ValueError(
                    "Specify REQUEST_ID when using --json; interactive selection is only available in a terminal."
                )
            if not getattr(sys.stdin, "isatty", lambda: False)():
                raise ValueError(
                    "REQUEST_ID is required when input is not interactive. Run 'vramd queue list' to see request IDs."
                )
            print("Cancellable requests:")
            for index, request in enumerate(requests, start=1):
                print(
                    f"  {index}. #{request['req_id']}  "
                    f"{request['status']} / {request['phase']}  "
                    f"{request['model']}"
                )
            print("  0. Cancel")
            while True:
                try:
                    choice = input(f"Select request [1-{len(requests)}, 0 to cancel]: ").strip()
                except EOFError as exc:
                    raise CommandCancelled(
                        "Queue cancellation selection cancelled (no input available)."
                    ) from exc
                if choice == "0":
                    raise CommandCancelled("Queue cancellation selection cancelled.")
                if choice.isdigit() and 1 <= int(choice) <= len(requests):
                    request_id = int(requests[int(choice) - 1]["req_id"])
                    break
                print(f"Enter a number from 1 to {len(requests)}, or 0 to cancel.")

        return _print_result(app.cancel_request(request_id), args)

    return run_with_manager(
        operation,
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
