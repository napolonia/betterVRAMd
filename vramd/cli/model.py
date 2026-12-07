import argparse

from vramd.cli.execution import run_with_manager
from vramd.cli.output import LifecycleReporter, add_output_options, emit


def _gpu_policy(value: str):
    if value in {"auto", "off", "max"}:
        return value
    try:
        ratio = float(value)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "GPU policy must be auto, off, max, or a ratio from 0 to 1."
        ) from exc
    if not 0.0 <= ratio <= 1.0:
        raise argparse.ArgumentTypeError(
            "GPU ratio must be between 0 and 1."
        )
    return ratio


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
    register.add_argument(
        "--mmproj",
        dest="mmproj_path",
        help="Explicit GGUF multimodal projector for this model.",
    )
    add_output_options(register, json_output=True)
    register.set_defaults(handler=handle_register)

    listing = commands.add_parser(
        "list",
        help="List registered models.",
    )
    add_output_options(listing, json_output=True)
    listing.set_defaults(handler=handle_list)

    info = commands.add_parser(
        "info",
        help="Show registered model information.",
    )
    info.add_argument("name")
    add_output_options(info, json_output=True)
    info.set_defaults(handler=handle_info)

    inspect = commands.add_parser(
        "inspect",
        help="Inspect model metadata.",
    )
    inspect.add_argument("name")
    add_output_options(inspect, json_output=True)
    inspect.set_defaults(handler=handle_inspect)

    load = commands.add_parser(
        "load",
        help="Load or wake a registered model without running inference.",
    )
    load.add_argument(
        "name",
        nargs="?",
        help="Registered model name or GGUF file path; defaults to the selected model.",
    )
    load.add_argument(
        "--force",
        action="store_true",
        help="Attempt the load despite definite model/projector metadata mismatches; resource limits still apply.",
    )
    load.add_argument(
        "--gpu",
        dest="gpu",
        type=_gpu_policy,
        default=None,
        help="GPU offload policy for this load: auto, off, max, or a ratio from 0 to 1.",
    )
    load.add_argument(
        "--context",
        "--context-size",
        dest="context_size",
        type=int,
        default=None,
        help="Context size for this model worker; retained workers keep their original context.",
    )
    load.add_argument(
        "--threads",
        type=int,
        default=None,
        help="CPU thread count for this model worker; retained workers keep their original count.",
    )
    add_output_options(load, json_output=True)
    load.set_defaults(handler=handle_load)

    default = commands.add_parser(
        "default",
        help="Show or select the default inference model.",
    )
    default.add_argument(
        "name",
        nargs="?",
        help="Registered model name; omit to show the current default.",
    )
    add_output_options(default, json_output=True)
    default.set_defaults(handler=handle_default)

    unload = commands.add_parser(
        "unload",
        help="Release model resources but keep models registered.",
    )
    unload.add_argument(
        "name",
        nargs="?",
        help="Model name, 'all' to release every model resource, or omit for the active model.",
    )
    add_output_options(unload, json_output=True)
    unload.set_defaults(handler=handle_unload)

    unregister = commands.add_parser(
        "unregister",
        help="Remove a model from the registry.",
    )
    unregister.add_argument("name")
    add_output_options(unregister, json_output=True)
    unregister.set_defaults(handler=handle_unregister)


def handle_register(args, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(
            app.register_model(args.path, mmproj_path=args.mmproj_path), args
        ),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_list(args, manager=None) -> int:
    def operation(app):
        models = app.list_models()
        if getattr(args, "json", False):
            emit(models, title="betterVRAMd models", json_output=True)
            return 0

        # The registry contains detailed worker/cache/projector metadata.
        # Keep the everyday list focused; use "model info" for full details.
        summary = [
            {
                "name": item.get("name"),
                "size_mb": item.get("size_mb"),
                "state": item.get("state"),
                "is_default": item.get("is_default", False),
            }
            for item in models
        ]
        emit(summary, title="Registered models")
        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_info(args, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.get_model_info(args.name), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_inspect(args, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.inspect_model(args.name), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_load(args, manager=None) -> int:
    def operation(app):
        progress = LifecycleReporter(enabled=not getattr(args, "quiet", False))
        if progress.enabled:
            progress.update("prepare", "Preparing model load")
        try:
            load_options = {
                "force": args.force,
                "progress_callback": progress.update,
            }
            for option in ("gpu", "context_size", "threads"):
                value = getattr(args, option, None)
                if value is not None:
                    load_options[option] = value
            loaded = app.load_model(args.name, **load_options)
        finally:
            progress.finish()
        emit({"loaded_model": loaded, "state": "ready"}, title="Model load", json_output=getattr(args, "json", False))
        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_default(args, manager=None) -> int:
    def operation(app):
        if args.name is None:
            current = app.get_default_model()
            emit({"default_model": current}, title="Default model", json_output=getattr(args, "json", False))
        else:
            selected = app.set_default_model(args.name)
            emit({"default_model": selected}, title="Default model", json_output=getattr(args, "json", False))
        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_unload(args, manager=None) -> int:
    def operation(app):
        # The lifecycle API treats None as releasing all tracked workers and
        # mappings. Expose that behavior explicitly as the "all" CLI target.
        unload_all = args.name == "all"
        unloaded = app.unload_model(None if unload_all else args.name)
        if unload_all:
            emit(
                {"scope": "all", "resources_released": True},
                title="Model unload",
                json_output=getattr(args, "json", False),
            )
        elif unloaded is None:
            if args.name:
                emit({"model": args.name, "resources_released": False}, title="Model unload", json_output=getattr(args, "json", False))
            else:
                emit({"active_model": None, "resources_released": False}, title="Model unload", json_output=getattr(args, "json", False))
        else:
            emit({"model": unloaded, "resources_released": True}, title="Model unload", json_output=getattr(args, "json", False))
        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_unregister(args, manager=None) -> int:
    return run_with_manager(
        lambda app: _print_result(app.unregister_model(args.name), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def _print_result(result, args) -> int:
    emit(
        result,
        title="betterVRAMd models",
        json_output=getattr(args, "json", False),
    )
    return 0
