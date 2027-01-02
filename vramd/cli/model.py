import argparse
import sys
from pathlib import Path

from vramd.cli.execution import CommandCancelled, run_with_manager
from vramd.cli.output import LifecycleReporter, add_output_options, emit
from vramd.cli.utils import context_size_int, parse_gpu_policy, positive_int


def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "model",
        help="Register and manage models.",
    )
    commands = parser.add_subparsers(dest="model_command")

    register = commands.add_parser(
        "register",
        help="Register a GGUF model and automatically calibrate multimodal input when possible.",
        epilog=(
            "Example:\n"
            "  vramd model register ~/models/my-model.gguf\n"
            "  vramd model register\n"
            "  vramd model register ~/models/my-model.gguf --mmproj ~/models/mmproj.gguf\n"
            "Omit GGUF_PATH to choose from unregistered models in the configured model directory.\n"
            "Registration does not load model weights for text-only models. Multimodal registration may temporarily load the model for its one-time calibration probe, then returns the worker to sleep. Use 'vramd model load' before inference."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    register.add_argument(
        "path",
        nargs="?",
        metavar="GGUF_PATH",
        help="Path to a GGUF file, or a directory to scan recursively; omit to choose from discovered unregistered models.",
    )
    register.add_argument(
        "--mmproj",
        dest="mmproj_path",
        metavar="GGUF_PATH",
        help="Optional GGUF multimodal projector file for this model.",
    )
    add_output_options(register, json_output=True)
    register.set_defaults(handler=handle_register)

    listing = commands.add_parser(
        "list",
        help="List registered models, or show one matching model.",
    )
    listing.add_argument(
        "name",
        nargs="?",
        metavar="MODEL",
        help="Optional registered model name or unique prefix to filter the list.",
    )
    add_output_options(listing, json_output=True)
    listing.set_defaults(handler=handle_list)

    info = commands.add_parser(
        "info",
        help="Show registered model information.",
    )
    info.add_argument(
        "name",
        metavar="MODEL",
        help="Registered model name to display.",
    )
    add_output_options(info, json_output=True)
    info.set_defaults(handler=handle_info)

    calibrate = commands.add_parser(
        "calibrate",
        help="Run the one-time multimodal setup probe for a registered model.",
        description=(
            "Runs the same bounded manager-owned calibration used automatically at registration. "
            "The model must have an mmproj and the manager/GPU must be idle."
        ),
    )
    calibrate.add_argument("name", metavar="MODEL", help="Registered multimodal model name.")
    add_output_options(calibrate, json_output=True)
    calibrate.set_defaults(handler=handle_calibrate)

    inspect = commands.add_parser(
        "inspect",
        help="Inspect model metadata.",
    )
    inspect.add_argument(
        "name",
        metavar="MODEL",
        help="Registered model name to inspect.",
    )
    add_output_options(inspect, json_output=True)
    inspect.set_defaults(handler=handle_inspect)

    load = commands.add_parser(
        "load",
        help="Load or wake a registered model without running inference.",
        epilog=(
            "Examples:\n"
            "  vramd model load my-model\n"
            "  vramd model load my-model --gpu 0.75 --context 8192\n"
            "  vramd model load my-model --estimate --context 8192\n"
            "--estimate reports resource requirements without loading or waking the model."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    load.add_argument(
        "name",
        nargs="?",
        help="Registered model name or GGUF file path; defaults to the configured default model.",
    )
    load.add_argument(
        "--force",
        action="store_true",
        help="Attempt the load despite definite model/projector metadata mismatches; resource limits still apply.",
    )
    load.add_argument(
        "--gpu",
        dest="gpu",
        type=parse_gpu_policy,
        default=None,
        help="GPU offload policy for this load: auto, off, max, or a ratio from 0 to 1.",
    )
    load.add_argument(
        "--context",
        "--context-size",
        dest="context_size",
        type=context_size_int,
        default=None,
        help="Context size for this model worker; retained workers keep their original context.",
    )
    load.add_argument(
        "--parallel",
        "--parallel-requests",
        dest="parallel_requests",
        type=positive_int,
        default=None,
        help="Parallel inference slots for this worker; retained workers keep their original slot count.",
    )
    load.add_argument(
        "--threads",
        type=positive_int,
        default=None,
        help="CPU thread count for this model worker; retained workers keep their original count.",
    )
    load.add_argument(
        "--estimate",
        action="store_true",
        help="Show the resource estimate for these options without loading or waking the model.",
    )
    add_output_options(load, json_output=True)
    load.set_defaults(handler=handle_load)

    sleep = commands.add_parser(
        "sleep",
        help="Put the currently awake model worker to sleep.",
        description=(
            "Sleep the currently awake model while preserving its worker and registration. "
            "If no model is awake, report that and do nothing."
        ),
    )
    add_output_options(sleep, json_output=True)
    sleep.set_defaults(handler=handle_sleep)

    default = commands.add_parser(
        "default",
        help="Show or select the default inference model.",
    )
    default.add_argument(
        "name",
        nargs="?",
        metavar="MODEL",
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
        metavar="MODEL",
        help="Registered model name; use 'all' to release every model resource, or omit to unload only the active model.",
    )
    add_output_options(unload, json_output=True)
    unload.set_defaults(handler=handle_unload)

    unregister = commands.add_parser(
        "unregister",
        help="Remove a model from the registry.",
    )
    unregister.add_argument(
        "name",
        nargs="?",
        metavar="MODEL",
        help="Registered model name to remove from the registry; omit to choose from the registry.",
    )
    add_output_options(unregister, json_output=True)
    unregister.set_defaults(handler=handle_unregister)


def handle_register(args, manager=None) -> int:
    last_stage = None

    def report_progress(event):
        nonlocal last_stage
        stage = event.get("stage")
        message = event.get("message") or str(stage or "Working")
        if stage != last_stage:
            if last_stage is not None:
                print(file=sys.stderr)
            print("Registration: " + message, end="", file=sys.stderr, flush=True)
            last_stage = stage
        elif event.get("progress") is not None:
            print("\rRegistration: " + message, end="", file=sys.stderr, flush=True)
        if stage == "completed":
            print(file=sys.stderr)

    def operation(app):
        model_path = _select_registration_path(
            getattr(args, "path", None), app
        )
        model = app.register_model(
            model_path,
            mmproj_path=args.mmproj_path,
            progress_callback=report_progress,
        )
        return _print_result(model, args)

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )



def _select_registration_path(path: str | None, app) -> str:
    """Use an explicit file or choose an unregistered GGUF model."""
    if path and not Path(path).expanduser().is_dir():
        return path

    if path and Path(path).expanduser().is_dir():
        directory = Path(path).expanduser().resolve()
        registered_paths = {
            str(Path(item.get("path", "")).expanduser().resolve())
            for item in app.list_models()
            if isinstance(item, dict) and item.get("path")
        }
        candidates = [
            {
                "name": file.stem,
                "filename": file.name,
                "path": str(file.resolve()),
                "registered": False,
            }
            for file in directory.rglob("*")
            if file.is_file()
            and file.suffix.casefold() == ".gguf"
            and "mmproj" not in file.name.casefold()
            and str(file.resolve()) not in registered_paths
        ]
    elif path:
        raise ValueError(f"GGUF path does not exist: {path}")
    else:
        candidates = [
            item for item in app.discover_models()
            if isinstance(item, dict)
            and not item.get("registered", False)
            and isinstance(item.get("path"), str)
        ]
    candidates.sort(
        key=lambda item: (
            str(item.get("name") or item.get("filename") or "").casefold(),
            item["path"].casefold(),
        )
    )
    if not candidates:
        directory = (
            str(Path(path).expanduser().resolve())
            if path and Path(path).expanduser().is_dir()
            else getattr(getattr(app, "config", None), "model_directory", None)
        )
        location = f" in {directory}" if directory else ""
        raise ValueError(
            "No unregistered GGUF models were found"
            f"{location}. Supply an explicit GGUF_PATH to register a file "
            "from another directory."
        )

    print("Available unregistered GGUF models:", file=sys.stderr)
    for index, candidate in enumerate(candidates, start=1):
        label = candidate.get("name") or candidate.get("filename") or candidate["path"]
        print(f"  {index}. {label}", file=sys.stderr)
        print(f"     {candidate['path']}", file=sys.stderr)

    if not getattr(sys.stdin, "isatty", lambda: False)():
        raise ValueError(
            "No GGUF_PATH was supplied. Choose a file from the list above "
            "or provide its path explicitly."
        )

    print("  0. Cancel", file=sys.stderr)
    while True:
        try:
            choice = input(
                f"Select model [1-{len(candidates)}, 0 to cancel]: "
            ).strip()
        except EOFError as exc:
            raise CommandCancelled(
                "Model registration cancelled (no input available)."
            ) from exc
        if choice == "0":
            raise CommandCancelled("Model registration cancelled.")
        if choice.isdigit() and 1 <= int(choice) <= len(candidates):
            return candidates[int(choice) - 1]["path"]
        print(
            f"Enter a number from 1 to {len(candidates)}, or 0 to cancel.",
            file=sys.stderr,
        )

def handle_list(args, manager=None) -> int:
    def operation(app):
        models = app.list_models()
        selected_name = _select_model_match(getattr(args, "name", None), app, args)
        if selected_name:
            models = [item for item in models if item.get("name") == selected_name]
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
                "image_calibration": (
                    (item.get("multimodal_calibration") or {}).get("status", "pending")
                    if item.get("mmproj_path") else "not_applicable"
                ),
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
        lambda app: _print_result(app.get_model_info(_select_model_match(args.name, app, args)), args),
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_calibrate(args, manager=None) -> int:
    def operation(app):
        name = _select_model_match(args.name, app, args)
        result = app.calibrate_model(name)
        emit(
            result,
            title="Multimodal calibration",
            json_output=getattr(args, "json", False),
        )
        return 0 if result.get("status") == "active" else 1

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_inspect(args, manager=None) -> int:
    def operation(app):
        name = _select_model_match(args.name, app, args)
        result = app.inspect_model(name)
        if getattr(args, "json", False):
            emit(result, title="Model inspection", json_output=True)
            return 0
        summary = {
            "Model": result.get("name", name),
            "Architecture": result.get("architecture"),
            "Context length": result.get("context_length"),
            "Parameters (B)": result.get("parameter_count_billions"),
            "Tensor count": result.get("tensor_count"),
            "Tensor size (MiB)": result.get("tensor_size_mb"),
            "File size (MiB)": round(result.get("size_bytes", 0) / (1024 ** 2), 2),
            "Quantization types": ", ".join(
                f"{key}: {value}"
                for key, value in (result.get("quantization_types") or {}).items()
            ) or "Unknown",
            "Projector compatibility": result.get("mmproj_compatibility", "Not configured"),
        }
        emit(summary, title="GGUF model inspection")
        reasons = result.get("mmproj_compatibility_reasons") or []
        if reasons:
            print("Projector compatibility notes:")
            for reason in reasons:
                print(f"  - {reason}")
        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def _select_model_match(name: str | None, app, args) -> str | None:
    """Resolve unique model prefixes and prompt only for ambiguous TTY input."""
    if not name:
        return name

    models = app.list_models()
    names = sorted(
        item.get("name", "")
        for item in models
        if isinstance(item, dict) and isinstance(item.get("name"), str)
    )
    if name in names:
        return name

    matches = [
        candidate for candidate in names
        if candidate.casefold().startswith(name.casefold())
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        return name
    if getattr(args, "json", False) or not getattr(sys.stdin, "isatty", lambda: False)():
        return name

    print(f"Multiple registered models match '{name}':", file=sys.stderr)
    for index, candidate in enumerate(matches, start=1):
        print(f"  {index}. {candidate}", file=sys.stderr)
    print("  0. Cancel", file=sys.stderr)

    while True:
        try:
            choice = input(f"Select model [1-{len(matches)}, 0 to cancel]: ").strip()
        except EOFError:
            raise CommandCancelled("Model selection cancelled (no input available).")
        if choice == "0":
            raise CommandCancelled("Model selection cancelled.")
        if choice.isdigit() and 1 <= int(choice) <= len(matches):
            return matches[int(choice) - 1]
        print(f"Enter a number from 1 to {len(matches)}, or 0 to cancel.", file=sys.stderr)


def handle_load(args, manager=None) -> int:
    def operation(app):
        if args.estimate and args.force:
            raise ValueError("--force cannot be combined with --estimate; an estimate never loads a model.")

        selected_name = _select_model_match(args.name, app, args)
        option_names = ("gpu", "context_size", "parallel_requests", "threads")
        load_options = {
            option: getattr(args, option, None)
            for option in option_names
            if getattr(args, option, None) is not None
        }

        if args.estimate:
            estimate_name = selected_name or app.get_default_model()
            if estimate_name is None:
                raise RuntimeError(
                    "No model was specified and no default model is selected."
                )
            progress = LifecycleReporter(
                enabled=not getattr(args, "quiet", False),
                color=False if getattr(args, "no_color", False) else None,
            )
            progress.update(
                "ESTIMATE",
                f"Calculating resource requirements for {estimate_name}...",
            )
            try:
                estimate = app.estimate_model_memory(estimate_name, **load_options)
            finally:
                progress.finish()

            # Import lazily to avoid the resource module's model-name resolver
            # creating an import cycle at CLI startup.
            from vramd.cli.resource import emit_model_resource_estimate

            emit_model_resource_estimate(
                estimate,
                estimate_name,
                json_output=getattr(args, "json", False),
            )
            return 0

        progress = LifecycleReporter(
            enabled=not (
                getattr(args, "quiet", False) or getattr(args, "json", False)
            ),
            color=False if getattr(args, "no_color", False) else None,
        )
        if progress.enabled:
            progress.update("prepare", "Preparing model load")
        try:
            load_options.update({
                "force": args.force,
                "progress_callback": progress.update,
            })
            loaded = app.load_model(selected_name, **load_options)
            progress.update(
                "sleeping",
                "Returning the loaded model to Sleep; VRAM weights will be released.",
            )
            retained = app.sleep_model(loaded)
        finally:
            progress.finish()
        if retained:
            emit(
                {"loaded_model": loaded, "state": "sleeping", "retained": True},
                title="Model load",
                json_output=getattr(args, "json", False),
            )
            return 0
        emit(
            {
                "loaded_model": loaded,
                "state": "unloaded",
                "retained": False,
                "message": "The model could not enter Sleep and was unloaded for safety.",
            },
            title="Model load",
            json_output=getattr(args, "json", False),
        )
        return 1

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
        suppress_console_logs=(
            getattr(args, "quiet", False) or getattr(args, "json", False)
        ),
    )


def handle_sleep(args, manager=None) -> int:
    def operation(app):
        awake = [
            item for item in app.list_models()
            if isinstance(item, dict)
            and isinstance(item.get("name"), str)
            and str(item.get("state", "")).casefold() == "running"
        ]
        if not awake:
            emit(
                {
                    "sleeping_model": None,
                    "message": "No model is currently awake.",
                },
                title="Model sleep",
                json_output=getattr(args, "json", False),
            )
            return 0
        if len(awake) > 1:
            names = sorted(item["name"] for item in awake)
            raise RuntimeError(
                "Cannot sleep a model safely: multiple models are awake: "
                + ", ".join(names)
            )

        name = awake[0]["name"]
        retained = app.sleep_model(name)
        emit(
            {"sleeping_model": name, "retained": retained},
            title="Model sleep",
            json_output=getattr(args, "json", False),
        )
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
            selected = app.set_default_model(_select_model_match(args.name, app, args))
            emit({"default_model": selected}, title="Default model", json_output=getattr(args, "json", False))
        return 0

    return run_with_manager(
        operation,
        manager,
        debug=getattr(args, "debug", None),
    )


def handle_unload(args, manager=None) -> int:
    def operation(app):
        # Keep the explicit all-resources operation distinct from omitting a
        # model name, which means unload only the currently active model.
        unload_all = args.name == "all"
        if unload_all:
            app.unload_all_models()
            unloaded = None
        else:
            selected_name = _select_model_match(args.name, app, args)
            unloaded = app.unload_model(selected_name)
        if unload_all:
            emit(
                {"scope": "all", "resources_released": True},
                title="Model unload",
                json_output=getattr(args, "json", False),
            )
        elif unloaded is None:
            if args.name:
                emit({"model": selected_name, "resources_released": False}, title="Model unload", json_output=getattr(args, "json", False))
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


def _select_unregister_model(name: str | None, app, args) -> str:
    """Choose a registered model when unregister is invoked without a name."""
    if name:
        return _select_model_match(name, app, args)

    models = sorted(
        (
            item for item in app.list_models()
            if isinstance(item, dict) and isinstance(item.get("name"), str)
        ),
        key=lambda item: item["name"].casefold(),
    )
    if not models:
        raise ValueError("No registered models are available to unregister.")

    print("Registered models:", file=sys.stderr)
    for index, item in enumerate(models, start=1):
        print(f"  {index}. {item['name']}", file=sys.stderr)
        if item.get("path"):
            print(f"     {item['path']}", file=sys.stderr)

    if not getattr(sys.stdin, "isatty", lambda: False)():
        raise ValueError(
            "No MODEL was supplied. Choose a model from the list above "
            "or provide its name explicitly."
        )

    print("  0. Cancel", file=sys.stderr)
    while True:
        try:
            choice = input(
                f"Select model to unregister [1-{len(models)}, 0 to cancel]: "
            ).strip()
        except EOFError as exc:
            raise CommandCancelled(
                "Model unregistration cancelled (no input available)."
            ) from exc
        if choice == "0":
            raise CommandCancelled("Model unregistration cancelled.")
        if choice.isdigit() and 1 <= int(choice) <= len(models):
            return models[int(choice) - 1]["name"]
        print(
            f"Enter a number from 1 to {len(models)}, or 0 to cancel.",
            file=sys.stderr,
        )


def handle_unregister(args, manager=None) -> int:
    def operation(app):
        name = _select_unregister_model(
            getattr(args, "name", None), app, args
        )
        return _print_result(app.unregister_model(name), args)

    return run_with_manager(
        operation,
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
