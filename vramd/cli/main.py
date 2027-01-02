
import argparse
import sys
from collections.abc import Sequence

from vramd.cli.commands import register_commands
from vramd.cli.execution import report_error, run_with_manager


def add_debug_options(parser: argparse.ArgumentParser) -> None:
    group = parser.add_mutually_exclusive_group()

    group.add_argument(
        "--debug",
        dest="debug",
        action="store_true",
        default=argparse.SUPPRESS,
        help="Enable debug output and tracebacks.",
    )

    group.add_argument(
        "--no-debug",
        dest="debug",
        action="store_false",
        default=argparse.SUPPRESS,
        help="Disable debug output and tracebacks.",
    )


def add_debug_options_to_leaf_parsers(
    parser: argparse.ArgumentParser,
) -> None:
    has_subparsers = False

    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            has_subparsers = True

            for child_parser in action.choices.values():
                add_debug_options_to_leaf_parsers(child_parser)

    if not has_subparsers:
        add_debug_options(parser)
        parser.add_argument(
            "--no-color",
            action="store_true",
            help="Disable automatic colors in interactive terminal output.",
        )
        parser.add_argument(
            "--quiet",
            action="store_true",
            help="Suppress banners and routine logs; keep active-operation progress, results and errors.",
        )

def _set_help_parser_defaults(parser: argparse.ArgumentParser) -> None:
    """Remember the most specific parser when a command has no handler."""
    parser.set_defaults(_help_parser=parser)
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child_parser in action.choices.values():
                _set_help_parser_defaults(child_parser)


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="vramd",
        description="betterVRAMd - Resource-aware local LLM management.",
    )

    subparsers = parser.add_subparsers(
        dest="command",
        title="available commands",
        metavar="<command>",
    )

    register_commands(subparsers)
    add_debug_options_to_leaf_parsers(parser)
    _set_help_parser_defaults(parser)

    return parser


def _normalize_config_set_equals(tokens: Sequence[str]) -> list[str]:
    """Accept both config set KEY VALUE and config set KEY = VALUE."""
    normalized = list(tokens)
    if len(normalized) >= 5 and normalized[:2] == ["config", "set"] and normalized[3] == "=":
        del normalized[3]
    return normalized


def command_requires_manager(args: argparse.Namespace) -> bool:
    """Return whether a command needs an application manager instance."""
    if (
        getattr(args, "command", None) == "config"
        and getattr(args, "config_command", None) == "set"
        and getattr(args, "persist", False)
    ):
        return False
    return getattr(args, "requires_manager", True)




def command_requires_toolbox_runtime_owner(args: argparse.Namespace) -> bool:
    """Identify CLI commands whose live Toolbox work belongs to Runtime Owner."""
    command = getattr(args, "command", None)
    if command == "chat":
        return True
    if command != "toolbox":
        return False
    toolbox_command = getattr(args, "toolbox_command", None)
    if toolbox_command == "integrations":
        return True
    if toolbox_command == "manage":
        return getattr(args, "toolbox_manage_command", None) in {"update", "uninstall"}
    if toolbox_command == "settings":
        settings_command = getattr(args, "toolbox_settings_command", None)
        if settings_command == "auto-start":
            return True
        if settings_command == "tool":
            return getattr(args, "toolbox_settings_tool_command", None) in {
                "config", "availability", "auto-start", "summary", "any-chat"
            }
    return False

def main(argv: Sequence[str] | None = None) -> int:
    parser = create_parser()
    try:
        tokens = sys.argv[1:] if argv is None else argv
        args = parser.parse_args(_normalize_config_set_equals(tokens))
    except SystemExit as exc:
        # Keep main() composable for callers while preserving argparse's exit code.
        return int(exc.code or 0)

    if args.command is None:
        parser.print_help()
        return 0

    handler = getattr(args, "handler", None)

    if handler is None:
        help_parser = getattr(args, "_help_parser", parser)
        help_parser.print_help()
        return 0

    debug = getattr(args, "debug", None)

    if command_requires_manager(args) or command_requires_toolbox_runtime_owner(args):
        configure_manager = None
        if command_requires_toolbox_runtime_owner(args):
            from vramd.plugins.toolbox_runtime_owner_process import (
                register_runtime_owner_component,
            )

            configure_manager = register_runtime_owner_component
        return run_with_manager(
            lambda manager: handler(args, manager),
            debug=debug,
            suppress_console_logs=getattr(args, "command", None) in {"run", "chat"},
            configure_manager=configure_manager,
        )

    try:
        result = handler(args)

        if not isinstance(result, int) or isinstance(result, bool):
            raise TypeError(
                "CLI command handlers must return an integer exit code."
            )

        return result

    except Exception as exc:
        report_error(exc, getattr(args, "debug", False))
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
