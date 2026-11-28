import argparse

from vramd.main import create_application


def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "model",
        help="Register and manage models.",
    )
    commands = parser.add_subparsers(dest="model_command")

    register = commands.add_parser("register", help="Register a GGUF model.")
    register.add_argument("path")
    register.set_defaults(handler=handle_register)

    listing = commands.add_parser("list", help="List registered models.")
    listing.set_defaults(handler=handle_list)

    info = commands.add_parser("info", help="Show registered model information.")
    info.add_argument("name")
    info.set_defaults(handler=handle_info)

    inspect = commands.add_parser("inspect", help="Inspect model metadata.")
    inspect.add_argument("name")
    inspect.set_defaults(handler=handle_inspect)

    load = commands.add_parser("load", help="Load a model.")
    load.add_argument("name")
    load.add_argument(
        "--gpu",
        default="auto",
        help="GPU offload policy: auto, off, max, or a ratio from 0 to 1.",
    )
    load.set_defaults(handler=handle_load)

    unload = commands.add_parser("unload", help="Unload the active model.")
    unload.set_defaults(handler=handle_unload)

    unregister = commands.add_parser("unregister", help="Remove a model from the registry.")
    unregister.add_argument("name")
    unregister.set_defaults(handler=handle_unregister)


def _run_manager_operation(operation, *args, **kwargs) -> int:
    manager = create_application()
    try:
        result = operation(manager, *args, **kwargs)
        if result is not None:
            print(result)
        return 0
    finally:
        manager.shutdown()


def handle_register(args: argparse.Namespace) -> int:
    return _run_manager_operation(
        lambda manager: manager.register_model(args.path)
    )


def handle_list(args: argparse.Namespace) -> int:
    return _run_manager_operation(lambda manager: manager.list_models())


def handle_info(args: argparse.Namespace) -> int:
    return _run_manager_operation(
        lambda manager: manager.get_model_info(args.name)
    )


def handle_inspect(args: argparse.Namespace) -> int:
    return _run_manager_operation(
        lambda manager: manager.inspect_model(args.name)
    )


def handle_load(args: argparse.Namespace) -> int:
    gpu = _parse_gpu(args.gpu)
    return _run_manager_operation(
        lambda manager: manager.load_model(args.name, gpu=gpu)
    )


def handle_unload(args: argparse.Namespace) -> int:
    return _run_manager_operation(lambda manager: manager.unload_model())


def handle_unregister(args: argparse.Namespace) -> int:
    return _run_manager_operation(
        lambda manager: manager.unregister_model(args.name)
    )


def _parse_gpu(value: str) -> str | float:
    if value in {"auto", "off", "max"}:
        return value

    try:
        ratio = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "GPU policy must be auto, off, max, or a ratio from 0 to 1."
        ) from exc

    if not 0 <= ratio <= 1:
        raise argparse.ArgumentTypeError(
            "GPU ratio must be between 0 and 1."
        )

    return ratio