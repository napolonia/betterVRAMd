"""Readline support for standalone interactive CLI chat sessions."""

from __future__ import annotations

import os
import shlex
import stat
import sys
import tempfile
from pathlib import Path


_CHAT_COMMANDS = (
    "/help",
    "/model",
    "/tools",
    "/clear",
    "/image",
    "/file",
    "/exit",
    "/quit",
    "clear",
    "exit",
    "quit",
)


def _history_path() -> Path:
    state_home = os.environ.get("XDG_STATE_HOME")
    base = (
        Path(state_home).expanduser()
        if state_home
        else Path.home() / ".local" / "state"
    )
    return base / "bettervramd" / "chat_history"


def _tool_references(session) -> list[str]:
    try:
        tools = session.list_tools()
    except Exception:
        return []
    references = []
    for item in tools if isinstance(tools, list) else []:
        plugin_id = item.get("plugin_id") if isinstance(item, dict) else None
        component_id = item.get("component_id") if isinstance(item, dict) else None
        if (
            isinstance(plugin_id, str)
            and plugin_id
            and isinstance(component_id, str)
            and component_id
        ):
            references.append(f"{plugin_id}/{component_id}")
    return references


def _completion_candidates(session, tokens: list[str]) -> list[str]:
    if not tokens:
        return list(_CHAT_COMMANDS)
    if tokens[0] != "/tools":
        return []
    if len(tokens) == 1:
        return ["list", "--expanded", "enable", "disable", "reset", "help"]
    if len(tokens) == 2 and tokens[1] == "list":
        return ["--expanded"]
    if len(tokens) == 2 and tokens[1] in {"enable", "disable", "reset"}:
        return _tool_references(session)
    return []


def _chat_completer(readline, session):
    def completer(text, state):
        buffer = readline.get_line_buffer()
        try:
            before_word = buffer[:readline.get_begidx()]
        except AttributeError:
            before_word = buffer[:readline.get_endidx()]
            if not before_word.endswith((" ", "\\t")):
                before_word = before_word.rsplit(None, 1)[0] if before_word.split() else ""
        try:
            tokens = shlex.split(before_word)
        except ValueError:
            tokens = before_word.split()
        candidates = _completion_candidates(session, tokens)
        matches = sorted({item for item in candidates if item.startswith(text)})
        return matches[state] if state < len(matches) else None

    return completer


def configure_chat_completion(session):
    """Temporarily install chat completion, preserving the active readline setup."""
    if not getattr(sys.stdin, "isatty", lambda: False)():
        return None
    try:
        import readline
    except ImportError:
        return None
    previous_completer = readline.get_completer()
    previous_delims = readline.get_completer_delims()
    readline.set_completer(_chat_completer(readline, session))
    try:
        readline.set_completer_delims(" \\t\\n")
        readline.parse_and_bind("tab: complete")
    except (AttributeError, OSError):
        pass
    return readline, previous_completer, previous_delims


def restore_chat_completion(state) -> None:
    """Restore the readline completer that was active before entering chat."""
    if state is None:
        return
    readline, previous_completer, previous_delims = state
    readline.set_completer(previous_completer)
    try:
        readline.set_completer_delims(previous_delims)
        readline.parse_and_bind("tab: complete")
    except (AttributeError, OSError):
        pass


def configure_chat_readline(session):
    """Enable private persistent history and chat-command completion on a TTY."""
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
        flags = (
            os.O_CREAT | os.O_APPEND | os.O_RDWR
            | getattr(os, "O_CLOEXEC", 0)
            | getattr(os, "O_NOFOLLOW", 0)
        )
        descriptor = os.open(history_path, flags, 0o600)
        try:
            metadata = os.fstat(descriptor)
            if not stat.S_ISREG(metadata.st_mode):
                raise OSError("Chat history path is not a regular file.")
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        readline.read_history_file(str(history_path))
        readline.set_history_length(1000)
    except OSError:
        history_path = None

    readline.set_completer(_chat_completer(readline, session))
    try:
        readline.set_completer_delims(" \\t\\n")
        readline.parse_and_bind("tab: complete")
    except (AttributeError, OSError):
        pass
    return readline, history_path


def save_chat_readline_history(readline_state) -> None:
    """Atomically persist chat input history without following symlinks."""
    if readline_state is None:
        return
    readline, history_path = readline_state
    if history_path is None:
        return
    temporary_path = None
    try:
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".chat_history.", dir=str(history_path.parent)
        )
        temporary_path = Path(temporary_name)
        try:
            os.fchmod(descriptor, 0o600)
        finally:
            os.close(descriptor)
        readline.write_history_file(str(temporary_path))
        temporary_path.chmod(0o600)
        os.replace(temporary_path, history_path)
    except OSError:
        pass
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                pass
