import argparse
import shlex

from vramd.cli.main import create_parser
from vramd.main import create_application
from vramd.cli.execution import report_error
from vramd.core.config import load_config


def register_commands(subparsers) -> None:
    shell = subparsers.add_parser(
        "shell",
        help="Start the interactive management shell.",
    )
    shell.set_defaults(
        handler=handle_shell,
        requires_manager=False,
        allow_in_shell=False,
    )

def handle_shell(args: argparse.Namespace) -> int:
    config = load_config()
    debug_override = getattr(args, "debug", None)

    if debug_override is not None:
        config = config.model_copy(
            update={"debug": debug_override}
        )

    debug = config.debug

    try:
        manager = create_application(config)
    except Exception as exc:
        report_error(exc, debug)
        return 1

    parser = create_parser()

    print("betterVRAMd interactive shell")
    print("Type 'help' for commands or 'exit' to quit.")

    exit_code = 0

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

                if not getattr(command_args, "allow_in_shell", True):
                    print("This command cannot be run from inside the shell.")
                    continue

                if getattr(command_args, "requires_manager", True):
                    result = handler(command_args, manager)
                else:
                    result = handler(command_args)

                if result is not None and result != 0:
                    print(f"Command exited with status {result}")

            except SystemExit:
                continue
            except Exception as exc:
                report_error(exc, debug)
                exit_code = 1

    finally:
        try:
            manager.stop()
        except Exception as exc:
            report_error(exc, debug)
            exit_code = 1

    return exit_code