import argparse
import shlex

from vramd.cli.main import create_parser
from vramd.main import create_application


def register_commands(subparsers) -> None:
    shell = subparsers.add_parser(
        "shell",
        help="Start the interactive management shell.",
    )
    shell.set_defaults(handler=handle_shell)


def handle_shell(args: argparse.Namespace) -> int:
    manager = create_application()
    parser = create_parser()

    print("betterVRAMd interactive shell")
    print("Type 'help' for commands or 'exit' to quit.")

    try:
        while True:
            try:
                line = input("vramd> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break

            if not line:
                continue

            if line in {"exit", "quit"}:
                break

            if line == "help":
                parser.print_help()
                continue

            try:
                command_args = parser.parse_args(shlex.split(line))
                handler = getattr(command_args, "handler", None)

                if handler is None:
                    print("Unknown or incomplete command. Type 'help'.")
                    continue

                result = handler_with_manager(
                    handler,
                    command_args,
                    manager,
                )
                if result:
                    print(result)

            except SystemExit:
                # Keep the interactive shell running after parser errors.
                continue
            except Exception as exc:
                print(f"Error: {exc}")

        return 0
    finally:
        manager.shutdown()


def handler_with_manager(handler, args, manager):
    # TODO: route shell commands through the existing manager rather
    # than creating a separate application instance in each handler.
    raise NotImplementedError(
        "Shared-manager shell command dispatch is not implemented yet."
    )