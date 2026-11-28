import argparse

from collections.abc import Sequence

from vramd.cli.commands import register_commands


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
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

    return handler(args)


if __name__ == "__main__":
    raise SystemExit(main())