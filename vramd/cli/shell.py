import argparse
import shlex

from vramd.main import create_application
from vramd.cli.execution import report_error
from vramd.cli.output import render_panel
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
    
    from vramd.cli.main import create_parser
    parser = create_parser()

    print(render_panel("betterVRAMd management shell", {
        "commands": "help, status, model, resource, queue, config",
        "exit": "exit / quit / Ctrl-D",
        "debug": "Use --debug on a command for diagnostic tracebacks",
    }))
    print("Enter commands at the vramd> prompt.")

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
                tokens = shlex.split(line)
            except ValueError as exc:
                print(f"Invalid command syntax: {exc}")
                continue
            
            command_debug = debug

            try:
                command_args = parser.parse_args(tokens)
                if not hasattr(command_args, "debug"):
                    command_args.debug = debug
                handler = getattr(command_args, "handler", None)

                command_debug = command_args.debug
                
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

                if not isinstance(result, int) or isinstance(result, bool):
                    raise TypeError(
                        "CLI command handlers must return an integer exit code."
                    )
                command_debug = command_args.debug
                
                if result != 0:
                    print(f"Command exited with status {result}")
                    exit_code = 1

            except SystemExit:
                continue
            except Exception as exc:
                report_error(exc, command_debug)
                exit_code = 1

    finally:
        try:
            manager.stop()
        except Exception as exc:
            report_error(exc, debug)
            exit_code = 1

    return exit_code