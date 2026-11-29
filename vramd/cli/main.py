
import argparse
from collections.abc import Sequence

from vramd.cli.commands import register_commands
from vramd.cli.execution import run_with_manager


class VRAMdArgumentParser(argparse.ArgumentParser):
    """Argument parser with debug options available at every command level."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)

        debug_group = self.add_mutually_exclusive_group()

        debug_group.add_argument(
            "--debug",
            dest="debug",
            action="store_true",
            default=argparse.SUPPRESS,
            help="Enable debug output and tracebacks.",
        )

        debug_group.add_argument(
            "--no-debug",
            dest="debug",
            action="store_false",
            default=argparse.SUPPRESS,
            help="Disable debug output and tracebacks.",
        )


def create_parser() -> argparse.ArgumentParser:
    parser = VRAMdArgumentParser(
        prog="vramd",
        description="betterVRAMd - Resource-aware local LLM management.",
    )

    subparsers = parser.add_subparsers(
        dest="command",
        title="available commands",
        metavar="<command>",
    )

    register_commands(subparsers)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = create_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 0

    handler = getattr(args, "handler", None)

    if handler is None:
        parser.print_help()
        return 0

    debug = getattr(args, "debug", None)

    if getattr(args, "requires_manager", True):
        return run_with_manager(
            lambda manager: handler(args, manager),
            debug=debug,
        )

    try:
        return handler(args)
    except Exception as exc:
        from vramd.cli.execution import report_error

        report_error(exc, getattr(args, "debug", False))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
