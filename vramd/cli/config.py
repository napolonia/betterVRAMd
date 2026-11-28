import argparse

from vramd.main import create_application

#TODO: get_config() and validate_config() are planned manager interfaces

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


def handle_show(args: argparse.Namespace) -> int:
    manager = create_application()
    try:
        print(manager.get_config())
        return 0
    finally:
        manager.shutdown()


def handle_validate(args: argparse.Namespace) -> int:
    manager = create_application()
    try:
        manager.validate_config()
        print("Configuration is valid.")
        return 0
    finally:
        manager.shutdown()