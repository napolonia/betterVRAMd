import argparse
import json
from pathlib import Path

from vramd.cli.execution import report_error, run_with_manager
from vramd.cli.output import add_output_options, emit
from vramd.core.config import (
    CONFIG_RUNTIME_EDITABLE_FIELDS,
    get_config_field_inventory,
    load_config,
    reset_user_config_overrides,
    save_user_config_overrides,
)

# The CLI execution layer handles exceptions and non-zero exit codes.


def register_commands(subparsers) -> None:
    parser = subparsers.add_parser(
        "config",
        help="Inspect, edit, persist, and validate application configuration.",
    )
    commands = parser.add_subparsers(dest="config_command")

    show = commands.add_parser(
        "show",
        help="Display the active configuration.",
    )
    add_output_options(show, json_output=True)
    show.set_defaults(handler=handle_show)

    validate = commands.add_parser(
        "validate",
        help="Validate the application configuration.",
    )
    validate.add_argument(
        "--file",
        type=Path,
        default=None,
        help="Path to an alternative TOML configuration file.",
    )
    add_output_options(validate, json_output=True)
    validate.set_defaults(
        handler=handle_validate,
        requires_manager=False,
    )

    listing = commands.add_parser(
        "list",
        help="List settings, current values, and editability.",
    )
    add_output_options(listing, json_output=True)
    listing.set_defaults(handler=handle_list)

    update = commands.add_parser(
        "set",
        help="Change a session setting or persist an override with --persist.",
    )
    update.add_argument("name", help="Configuration field name, e.g. context_size.")
    update.add_argument("value", help="Value; quote strings containing spaces.")
    update.add_argument(
        "--persist",
        action="store_true",
        help="Save the override for future application launches instead of changing this session.",
    )
    add_output_options(update, json_output=True)
    update.set_defaults(handler=handle_set)

    save = commands.add_parser(
        "save",
        help="Persist one or more current configuration values for future launches.",
    )
    save.add_argument("names", nargs="+", help="Configuration field names.")
    add_output_options(save, json_output=True)
    save.set_defaults(handler=handle_save)

    reset = commands.add_parser(
        "reset",
        help="Remove saved overrides and fall back to base TOML values after restart.",
    )
    reset.add_argument("names", nargs="+", help="Configuration field names.")
    add_output_options(reset, json_output=True)
    reset.set_defaults(handler=handle_reset)

def handle_show(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        emit(app.get_config(), title="betterVRAMd configuration", json_output=getattr(args, "json", False))
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_validate(args: argparse.Namespace) -> int:
    try:
        if args.file is not None:
            load_config(args.file)
        else:
            load_config()

        emit({"valid": True}, title="Configuration validation", json_output=getattr(args, "json", False))
        return 0

    except Exception as exc:
        report_error(exc, getattr(args, "debug", False))
        return 1

def handle_list(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        current = app.get_config()
        inventory = get_config_field_inventory()
        for item in inventory:
            item["current"] = current.get(item["name"])
        emit(inventory, title="Configuration settings", json_output=getattr(args, "json", False))
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def _parse_value(raw: str):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def handle_set(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        value = _parse_value(args.value)
        if args.persist:
            result = save_user_config_overrides({args.name: value})
            emit(
                {"saved": result["settings"], "path": result["path"], "restart_required": True},
                title="Saved configuration override",
                json_output=getattr(args, "json", False),
            )
            return 0
        if args.name not in CONFIG_RUNTIME_EDITABLE_FIELDS:
            raise ValueError(
                f"'{args.name}' is not session-editable. Use 'config set {args.name} VALUE --persist' "
                "to save it for the next launch."
            )
        app.update_config({args.name: value})
        emit(
            {"updated": {args.name: app.get_config()[args.name]}, "scope": "current_session"},
            title="Runtime configuration",
            json_output=getattr(args, "json", False),
        )
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_save(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        current = app.get_config()
        unknown = set(args.names) - set(current)
        if unknown:
            raise ValueError("Unknown configuration settings: " + ", ".join(sorted(unknown)))
        result = save_user_config_overrides({name: current[name] for name in args.names})
        emit(
            {"saved": result["settings"], "path": result["path"], "restart_required": True},
            title="Saved configuration overrides",
            json_output=getattr(args, "json", False),
        )
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def handle_reset(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        result = reset_user_config_overrides(args.names)
        emit(
            {"reset": result["reset"], "remaining_overrides": result["settings"], "path": result["path"], "restart_required": bool(result["reset"])},
            title="Configuration overrides reset",
            json_output=getattr(args, "json", False),
        )
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))
