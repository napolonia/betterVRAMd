import argparse

from vramd.main import create_application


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
    status.set_defaults(handler=handle_status)

    listing = commands.add_parser(
        "list",
        help="List queued and completed requests.",
    )
    listing.set_defaults(handler=handle_list)

    cancel = commands.add_parser(
        "cancel",
        help="Cancel a queued request.",
    )
    cancel.add_argument("request_id", type=int)
    cancel.set_defaults(handler=handle_cancel)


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
    return _run(lambda manager: manager.get_queue_status())


def handle_list(args: argparse.Namespace) -> int:
    return _run(lambda manager: manager.list_requests())


def handle_cancel(args: argparse.Namespace) -> int:
    return _run(
        lambda manager: manager.cancel_request(args.request_id)
    )