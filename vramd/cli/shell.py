import argparse
import os
import re
import shlex
import stat
import sys
import tempfile
from pathlib import Path

from vramd.main import create_application
from vramd.cli.execution import report_error
from vramd.cli.output import render_panel
from vramd.core.config import load_config




def _history_path() -> Path:
    state_home = os.environ.get("XDG_STATE_HOME")
    base = Path(state_home).expanduser() if state_home else Path.home() / ".local" / "state"
    return base / "bettervramd" / "shell_history"


def _current_subparser(active_parser):
    for action in active_parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return action
    return None


def _filesystem_candidates(
    current_token: str, *, allowed_suffixes: tuple[str, ...] = (".gguf",)
) -> list[str]:
    """Return matching filesystem entries while preserving the typed path."""
    directory_text, name_prefix = os.path.split(current_token)
    if directory_text == "~":
        directory = Path.home()
    elif directory_text.startswith("~/"):
        directory = Path.home() / directory_text[2:]
    else:
        directory = Path(os.path.expanduser(directory_text)) if directory_text else Path(".")
    try:
        entries = sorted(directory.iterdir(), key=lambda item: item.name.casefold())
    except OSError:
        return []

    candidates = []
    for entry in entries:
        if not entry.name.startswith(name_prefix):
            continue
        try:
            is_directory = entry.is_dir()
        except OSError:
            continue
        if not is_directory and entry.suffix.casefold() not in allowed_suffixes:
            continue
        # Resolve ~ only for lookup. Keep the user's original prefix in the
        # completion so ~/ paths remain portable and familiar in the shell.
        candidate = os.path.join(directory_text, entry.name) if directory_text else entry.name
        if is_directory:
            candidate += os.sep
        candidates.append(candidate)
    return candidates


def _expects_filesystem_path(completed_tokens: list[str]) -> bool:
    """Identify supported model path positions, including after options."""
    if completed_tokens[:2] == ["model", "load"]:
        arguments = completed_tokens[2:]
        value_options = {
            "--gpu", "--context", "--context-size", "--parallel",
            "--parallel-requests", "--threads",
        }
        awaiting_value = False
        for token in arguments:
            if awaiting_value:
                awaiting_value = False
            elif token in value_options:
                awaiting_value = True
            elif token.startswith("-"):
                continue
            else:
                # The optional positional model name/path is already present.
                return False
        return not awaiting_value

    if completed_tokens[:3] == ["toolbox", "manage", "install"]:
        return True
    if (
        completed_tokens[:3] == ["toolbox", "manage", "update"]
        and len(completed_tokens) == 4
    ):
        return True

    if completed_tokens[:2] != ["model", "register"]:
        return False
    arguments = completed_tokens[2:]
    if arguments and arguments[-1] == "--mmproj":
        return True
    value_options = {"--mmproj"}
    awaiting_value = False
    positional_seen = False
    for token in arguments:
        if awaiting_value:
            awaiting_value = False
        elif token in value_options:
            awaiting_value = True
        elif token.startswith("-"):
            continue
        else:
            positional_seen = True
    if awaiting_value:
        return True
    # Registration's required model path is the only positional path.
    return not positional_seen


def _installed_plugin_ids(prefix: str = "") -> list[str]:
    """Return installed package IDs for Toolbox Manage completion."""
    try:
        from vramd.plugins.discovery import discover_installed_plugins
        from vramd.plugins.installation import default_plugin_root
        from vramd.plugins.registry import PluginRegistry

        discovery = discover_installed_plugins(
            PluginRegistry(), default_plugin_root()
        )
    except Exception:
        return []
    return sorted({
        item.entry.plugin_id
        for item in discovery.plugins
        if item.status == "installed"
        and isinstance(item.entry.plugin_id, str)
        and item.entry.plugin_id.startswith(prefix)
    })


def _completion_candidates(
    parser: argparse.ArgumentParser,
    completed_tokens: list[str],
    current_token: str,
) -> list[str]:
    """Return command, option, or applicable filesystem candidates."""
    active = parser
    for token in completed_tokens:
        subparsers = _current_subparser(active)
        if subparsers is not None and token in subparsers.choices:
            active = subparsers.choices[token]

    subparsers = _current_subparser(active)
    if subparsers is not None and not current_token.startswith("-"):
        candidates = list(subparsers.choices)
        if active is parser and not completed_tokens:
            # These commands are handled directly by the shell loop rather
            # than argparse, but should be discoverable through Tab completion.
            candidates.extend(("help", "exit", "quit"))
    else:
        candidates = [
            option
            for action in active._actions
            for option in getattr(action, "option_strings", [])
        ]
        if _expects_filesystem_path(completed_tokens):
            package_path = (
                completed_tokens[:3] == ["toolbox", "manage", "install"]
                or (
                    completed_tokens[:3] == ["toolbox", "manage", "update"]
                    and len(completed_tokens) == 4
                )
            )
            suffixes = (".bvrplugin",) if package_path else (".gguf",)
            candidates.extend(
                _filesystem_candidates(current_token, allowed_suffixes=suffixes)
            )
        if (
            not current_token.startswith("-")
            and completed_tokens in (
                ["toolbox", "manage", "uninstall"],
                ["toolbox", "manage", "update"],
            )
        ):
            candidates.extend(_installed_plugin_ids(current_token))
    return candidates


def _configure_readline(parser: argparse.ArgumentParser):
    """Enable optional persistent history and argparse-aware completion."""
    if not getattr(sys.stdin, "isatty", lambda: False)():
        return None
    try:
        import readline
    except ImportError:
        return None

    history_path = _history_path()
    try:
        history_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        try:
            history_path.parent.chmod(0o700)
        except OSError:
            pass
        # Open with O_NOFOLLOW so a pre-existing symlink cannot redirect
        # history reads or permission changes to an unrelated file. Verify
        # the opened object itself before allowing readline to consume it.
        flags = (
            os.O_CREAT
            | os.O_APPEND
            | os.O_RDWR
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        descriptor = os.open(history_path, flags, 0o600)
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode):
                raise OSError("Shell history path is not a regular file.")
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        readline.read_history_file(str(history_path))
        readline.set_history_length(1000)
    except OSError:
        # A read-only or unavailable state directory must not prevent shell use.
        history_path = None

    def completer(text, state):
        buffer = readline.get_line_buffer()
        # Readline exposes the current word's beginning and end separately.
        # Parse only what precedes that word, so a partial path is never
        # mistaken for a command token.
        try:
            before_word = buffer[:readline.get_begidx()]
        except AttributeError:
            before_word = buffer[:readline.get_endidx()]
            if not before_word.endswith((" ", "\t")):
                before_word = before_word.rsplit(None, 1)[0] if before_word.split() else ""
        try:
            completed_tokens = shlex.split(before_word)
        except ValueError:
            completed_tokens = before_word.split()
        completed_tokens = _normalize_shell_tokens(completed_tokens)
        candidates = _completion_candidates(parser, completed_tokens, text)
        matches = sorted({item for item in candidates if item.startswith(text)})
        return matches[state] if state < len(matches) else None

    readline.set_completer(completer)
    try:
        # Keep slashes within the current word for ~/ and nested paths.
        readline.set_completer_delims(" \t\n")
        readline.parse_and_bind("tab: complete")
    except (AttributeError, OSError):
        pass
    return (readline, history_path)


def _save_readline_history(readline_state) -> None:
    if readline_state is None:
        return
    readline, history_path = readline_state
    if history_path is None:
        return
    temporary_path = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".shell_history.",
            dir=str(history_path.parent),
        )
        temporary_path = Path(temporary_name)
        try:
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        readline.write_history_file(str(temporary_path))
        temporary_path.chmod(0o600)
        # Atomic replacement replaces a swapped symlink itself rather than
        # following it and overwriting the symlink target.
        os.replace(temporary_path, history_path)
    except OSError:
        pass
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass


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

def _print_shell_help(parser: argparse.ArgumentParser) -> None:
    """Render root help using the command syntax available at the shell prompt."""
    lines = parser.format_help().splitlines()
    if lines and lines[0].startswith("usage: vramd "):
        lines[0] = "usage: vramd> <command> ..."
    print("\n".join(lines))


def _normalize_shell_tokens(tokens: list[str]) -> list[str]:
    """Accept executable-style commands and shell-friendly help shorthand."""
    normalized = list(tokens)
    if normalized and normalized[0] == "vramd":
        normalized.pop(0)
    if len(normalized) >= 5 and normalized[:2] == ["config", "set"] and normalized[3] == "=":
        del normalized[3]
    # At the prompt, -h COMMAND is a convenient spelling for COMMAND --help;
    # argparse would otherwise consume -h as root help before parsing COMMAND.
    if len(normalized) == 2 and normalized[0] in {"-h", "--help"}:
        return [normalized[1], "--help"]
    return normalized

def _shell_word_spans(line: str) -> list[tuple[str, int, int]]:
    """Return shell-decoded words with their original character spans."""
    spans = []
    start = None
    quote = None
    escaped = False
    for index, char in enumerate(line):
        if start is None:
            if char.isspace():
                continue
            start = index
        if escaped:
            escaped = False
            continue
        if char == "\\" and quote != "'":
            escaped = True
            continue
        if quote is not None:
            if char == quote:
                quote = None
            continue
        if char in {"'", '"'}:
            quote = char
        elif char.isspace():
            raw = line[start:index]
            try:
                word = shlex.split(raw)[0]
            except (ValueError, IndexError):
                word = raw
            spans.append((word, start, index))
            start = None
    if start is not None:
        raw = line[start:]
        try:
            word = shlex.split(raw)[0]
        except (ValueError, IndexError):
            word = raw
        spans.append((word, start, len(line)))
    return spans


def _parse_run_shell_line(line: str) -> list[str] | None:
    """Parse run options while preserving the prompt as an untouched text block."""
    spans = _shell_word_spans(line)
    words = [word for word, _, _ in spans]
    command_index = 1 if words[:1] == ["vramd"] else 0
    if len(words) <= command_index or words[command_index] != "run":
        return None

    value_options = {"-m", "--model", "-n", "--predict", "--image"}
    index = command_index + 1
    prompt_start = None
    while index < len(spans):
        word, start, _ = spans[index]
        if word == "--":
            if index + 1 < len(spans):
                prompt_start = spans[index + 1][1]
            break
        if word in value_options:
            index += 2
            continue
        if word in {"--force", "--debug", "--no-debug", "--no-color", "--quiet"}:
            index += 1
            continue
        if word.startswith("-"):
            index += 1
            continue
        prompt_start = start
        break

    if prompt_start is None:
        return None

    prefix = line[:prompt_start]
    prompt = line[prompt_start:]
    if prompt.strip() == "{":
        lines = []
        readline_module = None
        if sys.stdin.isatty():
            try:
                import readline as readline_module
                # The normal shell binding invokes command completion. Inside a
                # raw prompt block, Tab must insert a literal tab character.
                readline_module.parse_and_bind("tab: self-insert")
            except (ImportError, AttributeError, OSError):
                readline_module = None
        try:
            while True:
                try:
                    continuation = input("... " if sys.stdin.isatty() else "")
                except EOFError as exc:
                    raise ValueError(
                        "End of input before the closing '}' prompt delimiter."
                    ) from exc
                except KeyboardInterrupt:
                    print()
                    # Cancel this prompt only. The surrounding shell remains
                    # available for the next command.
                    return []
                if continuation.strip() == "}":
                    break
                lines.append(continuation)
        finally:
            if readline_module is not None:
                try:
                    readline_module.parse_and_bind("tab: complete")
                except (AttributeError, OSError):
                    pass
        prompt = "\n".join(lines)

    return _normalize_shell_tokens([*shlex.split(prefix), prompt])
class ShellArgumentError(ValueError):
    """An argparse validation error raised without printing a usage dump."""


def _install_shell_argument_errors(parser: argparse.ArgumentParser) -> None:
    """Make shell parse failures concise while leaving normal CLI help unchanged."""
    def raise_argument_error(message: str) -> None:
        raise ShellArgumentError(message)

    parser.error = raise_argument_error
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            for child in action.choices.values():
                _install_shell_argument_errors(child)


def handle_shell(args: argparse.Namespace) -> int:
    config = load_config()
    debug_override = getattr(args, "debug", None)

    updates = {"console_logging": False}
    if debug_override is not None:
        updates["debug"] = debug_override
    # Keep console output reserved for shell commands. Diagnostics continue
    # to be written to the configured log file.
    config = config.model_copy(update=updates)

    # Full tracebacks are opt-in with --debug, not inherited from the
    # application's persistent logging/debug configuration.
    debug = bool(debug_override)

    try:
        from vramd.plugins.toolbox_runtime_owner_process import (
            register_runtime_owner_component,
        )

        manager = create_application(
            config,
            configure_manager=register_runtime_owner_component,
        )
    except Exception as exc:
        report_error(exc, debug)
        return 1
    
    from vramd.cli.main import command_requires_manager, create_parser
    parser = create_parser()
    _install_shell_argument_errors(parser)

    readline_state = _configure_readline(parser)

    quiet = getattr(args, "quiet", False)
    interactive = bool(getattr(sys.stdin, "isatty", lambda: False)())
    show_shell_ui = not quiet and interactive
    if show_shell_ui:
        print(render_panel("betterVRAMd management shell", {
            "commands": "help, status, version, model, resource, run, chat, queue, cache, config",
            "exit": "exit / quit / Ctrl-D",
            "debug": "Use --debug on a command for diagnostic tracebacks",
        }))
        print("Enter commands at the vramd> prompt.")

    exit_code = 0

    try:
        while True:
            try:
                line = input("vramd> " if show_shell_ui else "")
            except EOFError:
                if interactive:
                    print()
                break
            except KeyboardInterrupt:
                print()
                exit_code = 130
                break

            command_text = line.strip()
            if not command_text:
                continue

            if command_text in {"exit", "quit"}:
                break

            if command_text == "help":
                _print_shell_help(parser)
                continue

            try:
                tokens = _parse_run_shell_line(line)
                if tokens == []:
                    continue
                if tokens is None:
                    tokens = _normalize_shell_tokens(shlex.split(command_text))
            except ValueError as exc:
                print(f"Error: invalid command syntax: {exc}", file=sys.stderr)
                exit_code = 1
                continue
            command_debug = debug

            try:
                command_args = parser.parse_args(tokens)
                if not hasattr(command_args, "debug"):
                    command_args.debug = debug
                handler = getattr(command_args, "handler", None)
                command_args._inside_shell = True

                command_debug = command_args.debug
                
                if handler is None:
                    help_parser = getattr(command_args, "_help_parser", parser)
                    help_parser.print_help()
                    exit_code = 1
                    continue

                if not getattr(command_args, "allow_in_shell", True):
                    print("This command cannot be run from inside the shell.", file=sys.stderr)
                    exit_code = 1
                    continue

                from vramd.cli.main import command_requires_toolbox_runtime_owner
                if (
                    command_requires_manager(command_args)
                    or command_requires_toolbox_runtime_owner(command_args)
                ):
                    result = handler(command_args, manager)
                else:
                    result = handler(command_args)

                if not isinstance(result, int) or isinstance(result, bool):
                    raise TypeError(
                        "CLI command handlers must return an integer exit code."
                    )
                command_debug = command_args.debug
                
                if result != 0:
                    # Most handlers already print the actionable error or
                    # cancellation reason. Avoid adding a redundant status-1
                    # line; retain the distinct interrupt status.
                    if result == 130:
                        print("Command exited with status 130", file=sys.stderr)
                        exit_code = 130
                    elif exit_code != 130:
                        exit_code = 1

            except KeyboardInterrupt:
                print("Interrupted.", file=sys.stderr)
                exit_code = 130
                continue
            except ShellArgumentError as exc:
                print(f"Error: {exc}", file=sys.stderr)
                if exit_code != 130:
                    exit_code = 1
                continue
            except SystemExit as exc:
                # argparse uses SystemExit(0) for help and non-zero codes for
                # malformed commands. Keep the shell alive, but preserve failure
                # in the shell's eventual process exit status.
                if exc.code not in (None, 0) and exit_code != 130:
                    exit_code = 1
                continue
            except Exception as exc:
                report_error(exc, command_debug)
                if exit_code != 130:
                    exit_code = 1

    finally:
        _save_readline_history(readline_state)
        try:
            manager.stop()
        except Exception as exc:
            report_error(exc, debug)
            if exit_code != 130:
                exit_code = 1

    return exit_code