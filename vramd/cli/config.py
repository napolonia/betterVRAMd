import argparse
import json
import shutil
import textwrap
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
        metavar="PATH",
        help="Validate this TOML file instead of the active application configuration.",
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
        epilog=(
            "Examples:\\n"
            "  vramd config set context_size 4096\\n"
            "  vramd config set api.enabled false --persist\\n"
            "  vramd config set api.enabled = false --persist\\n"
            "Use section.key names from the TOML configuration. Settings that require "
            "a restart must be saved with --persist."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    update.add_argument("name", metavar="SETTING", help="Configuration field name, e.g. context_size.")
    update.add_argument("value", metavar="VALUE", help="New value; quote strings containing spaces. JSON values such as true, false, numbers, arrays, and objects are parsed.")
    update.add_argument(
        "--persist",
        action="store_true",
        help="Save the override for future application launches instead of changing this session.",
    )
    add_output_options(update, json_output=True)
    update.set_defaults(handler=handle_set, requires_manager=False)

    save = commands.add_parser(
        "save",
        help="Persist one or more current configuration values for future launches.",
    )
    save.add_argument("names", nargs="+", metavar="SETTING", help="One or more current configuration field names to save as persistent overrides.")
    add_output_options(save, json_output=True)
    save.set_defaults(handler=handle_save)

    reset = commands.add_parser(
        "reset",
        help="Remove saved overrides and fall back to base TOML values after restart.",
    )
    reset.add_argument("names", nargs="+", metavar="SETTING", help="One or more saved override names to remove; base TOML values apply after restart.")
    add_output_options(reset, json_output=True)
    reset.set_defaults(handler=handle_reset, requires_manager=False)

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

def _render_config_inventory(inventory: list[dict]) -> str:
    """Render settings as readable grouped records instead of a wide metadata table."""
    width = max(40, min(shutil.get_terminal_size((100, 24)).columns, 120))
    lines = ["Configuration settings", "=" * 22]
    current_group = None

    for item in inventory:
        group = str(item.get("group") or "Other")
        if group != current_group:
            if current_group is not None:
                lines.append("")
            lines.extend((f"[ {group} ]", "-" * (len(group) + 4)))
            current_group = group

        name = str(item.get("name") or "unknown")
        label = item.get("label")
        heading = f"{name} ({label})" if label and label != name else name
        lines.extend(textwrap.wrap(
            heading,
            width=width,
            break_long_words=True,
            break_on_hyphens=False,
        ) or [heading])

        disposition = item.get("disposition")
        if item.get("editable"):
            editability = "Session editable"
        elif disposition == "restart_required":
            editability = "Restart required"
        else:
            editability = "Internal / read-only"

        if item.get("persisted"):
            persisted = f"Saved override: {_config_value_text(item.get('persisted_value'))}"
        else:
            persisted = "No saved override"

        details = (
            ("Current", item.get("current")),
            ("Default", item.get("default")),
            ("Type", item.get("type")),
            ("Editability", editability),
            ("Persistence", persisted),
        )
        for key, value in details:
            if value is None:
                continue
            prefix = f"  {key:<12}: "
            wrapped = textwrap.wrap(
                _config_value_text(value),
                width=max(20, width - len(prefix)),
                subsequent_indent=" " * len(prefix),
                break_long_words=True,
                break_on_hyphens=False,
            ) or [""]
            lines.extend(prefix + part if index == 0 else part
                         for index, part in enumerate(wrapped))

        constraints = item.get("constraints")
        if constraints:
            prefix = "  Constraints : "
            wrapped = textwrap.wrap(
                json.dumps(constraints, ensure_ascii=False, sort_keys=True),
                width=max(20, width - len(prefix)),
                subsequent_indent=" " * len(prefix),
                break_long_words=True,
                break_on_hyphens=False,
            )
            lines.extend(prefix + part if index == 0 else part
                         for index, part in enumerate(wrapped))

        description = item.get("description")
        if description:
            prefix = "  Description : "
            wrapped = textwrap.wrap(
                str(description),
                width=max(20, width - len(prefix)),
                subsequent_indent=" " * len(prefix),
                break_long_words=True,
                break_on_hyphens=False,
            )
            lines.extend(prefix + part if index == 0 else part
                         for index, part in enumerate(wrapped))
        lines.append("")

    return "\n".join(lines).rstrip()


def _config_value_text(value) -> str:
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, sort_keys=True)
    if value is None:
        return "None"
    if isinstance(value, bool):
        return "Yes" if value else "No"
    return str(value)


def handle_list(args: argparse.Namespace, manager=None) -> int:
    def operation(app):
        current = app.get_config()
        inventory = get_config_field_inventory()
        for item in inventory:
            item["current"] = current.get(item["name"])
        if getattr(args, "json", False):
            emit(inventory, title="Configuration settings", json_output=True)
        else:
            print(_render_config_inventory(inventory))
        return 0

    return run_with_manager(operation, manager, debug=getattr(args, "debug", None))


def _parse_value(raw: str):
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return raw


def _canonical_setting_name(name: str) -> str:
    """Accept both Python field names and the section.key names used in TOML."""
    from vramd.core.config import TOML_MAPPING, VRAMdConfig

    if name in VRAMdConfig.model_fields:
        return name
    if "." in name:
        section, key = name.split(".", 1)
        mapped = TOML_MAPPING.get(section, {}).get(key)
        if mapped:
            return mapped
    return name


def handle_set(args: argparse.Namespace, manager=None) -> int:
    name = _canonical_setting_name(args.name)
    value = _parse_value(args.value)
    if args.persist:
        result = save_user_config_overrides({name: value})
        emit(
            {"saved": result["settings"], "path": result["path"], "restart_required": True},
            title="Saved configuration override",
            json_output=getattr(args, "json", False),
        )
        return 0

    def operation(app):
        if name not in CONFIG_RUNTIME_EDITABLE_FIELDS:
            raise ValueError(
                f"'{args.name}' ({name}) is not session-editable. "
                f"Use 'config set {args.name} VALUE --persist' to save it for the next launch. "
                "Run 'config list' to see which settings are session-editable or restart-required."
            )
        app.update_config({name: value})
        emit(
            {"updated": {name: app.get_config()[name]}, "scope": "current_session"},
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
    result = reset_user_config_overrides(args.names)
    emit(
        {"reset": result["reset"], "remaining_overrides": result["settings"], "path": result["path"], "restart_required": bool(result["reset"])},
        title="Configuration overrides reset",
        json_output=getattr(args, "json", False),
    )
    return 0
