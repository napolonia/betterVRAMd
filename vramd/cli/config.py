import argparse

from vramd.cli.execution import run_with_manager

#TODO: get_config() and validate_config() are planned manager interfaces
#validate_config() should ideally report validation errors clearly and return a meaningful non-zero CLI exit code rather than allowing an unhandled exception. We can address that when implementing CLI error handling.

def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "config",
        help="Inspect and validate application configuration.",
    )
    commands = parser.add_subparsers(dest="config_command")

    show = commands.add_parser(
        "show",
        help="Display the active configuration.",
    )
    show.set_defaults(handler=handle_show)

    validate = commands.add_parser(
        "validate",
        help="Validate the application configuration.",
    )
    validate.set_defaults(handler=handle_validate)


def handle_show(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        print(app.get_config())
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_validate(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        app.validate_config()
        print("Configuration is valid.")
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))