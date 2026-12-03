import argparse

from vramd.cli.execution import run_with_manager


def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "model",
        help="Register and manage models.",
    )
    commands = parser.add_subparsers(dest="model_command")

    register = commands.add_parser(
        "register",
        help="Register a GGUF model.",
    )
    register.add_argument("path")
    register.set_defaults(handler=handle_register)

    listing = commands.add_parser(
        "list",
        help="List registered models.",
    )
    listing.set_defaults(handler=handle_list)

    info = commands.add_parser(
        "info",
        help="Show registered model information.",
    )
    info.add_argument("name")
    info.set_defaults(handler=handle_info)

    inspect = commands.add_parser(
        "inspect",
        help="Inspect model metadata.",
    )
    inspect.add_argument("name")
    inspect.set_defaults(handler=handle_inspect)

    unload = commands.add_parser(
        "unload",
        help="Release a model's resources but keep it registered.",
    )
    unload.add_argument(
        "name",
        nargs="?",
        help="Model to unload (defaults to the active model).",
    )
    unload.set_defaults(handler=handle_unload)

    unregister = commands.add_parser(
        "unregister",
        help="Remove a model from the registry.",
    )
    unregister.add_argument("name")
    unregister.set_defaults(handler=handle_unregister)


def handle_register(args, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.register_model(args.path)),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_list(args, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.list_models()),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_info(args, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.get_model_info(args.name)),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_inspect(args, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.inspect_model(args.name)),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_unload(args, manager=None) -> int:
    def operation(app):
        unloaded = app.unload_model(args.name)
        if unloaded is None:
            if args.name:
                print(f"Model has no loaded resources: {args.name}")
            else:
                print("No active model to unload.")
        else:
            print(f"Model resources released: {unloaded}")
        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_unregister(args, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.unregister_model(args.name)),
        manager,
        debug=getattr(args, "debug", None),
    )


def _print_result(result) -> int:
    if result is not None:
        print(result)
    return 0