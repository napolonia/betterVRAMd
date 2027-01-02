from pathlib import Path

from vramd.cli import chat_terminal


def _fake_readline():
    class FakeReadline:
        def __init__(self):
            self.buffer = ""
            self.begin = 0
            self.completer = None
            self.completer_delims = " \t\n"
            self.read_path = None

        def get_line_buffer(self):
            return self.buffer

        def get_begidx(self):
            return self.begin

        def get_endidx(self):
            return len(self.buffer)

        def read_history_file(self, path):
            self.read_path = Path(path)

        def set_history_length(self, _length):
            pass

        def get_completer(self):
            return self.completer

        def set_completer(self, callback):
            self.completer = callback

        def get_completer_delims(self):
            return self.completer_delims

        def set_completer_delims(self, value):
            self.completer_delims = value

        def parse_and_bind(self, _value):
            pass

        def write_history_file(self, path):
            Path(path).write_text("/help\n", encoding="utf-8")

    return FakeReadline()


def test_chat_readline_uses_separate_private_history(monkeypatch, tmp_path):
    import stat
    import sys

    class TTY:
        def isatty(self):
            return True

    fake = _fake_readline()
    monkeypatch.setattr(chat_terminal.sys, "stdin", TTY())
    monkeypatch.setitem(sys.modules, "readline", fake)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    state = chat_terminal.configure_chat_readline(object())
    path = tmp_path / "bettervramd" / "chat_history"

    assert state == (fake, path)
    assert path.is_file()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert fake.read_path == path


def test_chat_readline_completes_commands_and_tool_references(monkeypatch, tmp_path):
    import sys

    class TTY:
        def isatty(self):
            return True

    class Session:
        def list_tools(self):
            return [
                {"plugin_id": "web.search", "component_id": "web-search"},
                {"plugin_id": "mock.test", "component_id": "test-tool"},
            ]

    fake = _fake_readline()
    monkeypatch.setattr(chat_terminal.sys, "stdin", TTY())
    monkeypatch.setitem(sys.modules, "readline", fake)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    chat_terminal.configure_chat_readline(Session())

    fake.buffer = "/he"
    fake.begin = 0
    assert fake.completer("/he", 0) == "/help"

    fake.buffer = "/tools en"
    fake.begin = len("/tools ")
    assert fake.completer("en", 0) == "enable"

    fake.buffer = "/tools"
    fake.begin = 0
    assert fake.completer("/tools", 0) == "/tools"

    fake.buffer = "/clear"
    fake.begin = 0
    assert fake.completer("/clear", 0) == "/clear"

    fake.buffer = "/exit"
    fake.begin = 0
    assert fake.completer("/exit", 0) == "/exit"

    fake.buffer = "clear"
    fake.begin = 0
    assert fake.completer("clear", 0) == "clear"

    fake.buffer = "exit"
    fake.begin = 0
    assert fake.completer("exit", 0) == "exit"

    fake.buffer = "/tools --exp"
    fake.begin = len("/tools ")
    assert fake.completer("--exp", 0) == "--expanded"

    fake.buffer = "/tools list --exp"
    fake.begin = len("/tools list ")
    assert fake.completer("--exp", 0) == "--expanded"


    fake.buffer = "/tools enable web."
    fake.begin = len("/tools enable ")
    assert fake.completer("web.", 0) == "web.search/web-search"


def test_chat_history_save_atomically_replaces_symlink(monkeypatch, tmp_path):
    import sys

    class TTY:
        def isatty(self):
            return True

    fake = _fake_readline()
    monkeypatch.setattr(chat_terminal.sys, "stdin", TTY())
    monkeypatch.setitem(sys.modules, "readline", fake)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    state = chat_terminal.configure_chat_readline(object())
    assert state is not None
    _, path = state

    target = tmp_path / "unrelated.txt"
    target.write_text("untouched\n", encoding="utf-8")
    path.unlink()
    path.symlink_to(target)

    chat_terminal.save_chat_readline_history(state)

    assert not path.is_symlink()
    assert path.read_text(encoding="utf-8") == "/help\n"
    assert target.read_text(encoding="utf-8") == "untouched\n"


def test_chat_readline_is_disabled_for_non_tty(monkeypatch):
    class Pipe:
        def isatty(self):
            return False

    monkeypatch.setattr(chat_terminal.sys, "stdin", Pipe())
    assert chat_terminal.configure_chat_readline(object()) is None



def test_chat_completion_temporarily_replaces_and_restores_shell_completion(
    monkeypatch,
):
    import sys

    class TTY:
        def isatty(self):
            return True

    fake = _fake_readline()
    shell_completer = lambda _text, _state: "shell-command"
    fake.set_completer(shell_completer)
    fake.set_completer_delims(" \t\n")
    monkeypatch.setattr(chat_terminal.sys, "stdin", TTY())
    monkeypatch.setitem(sys.modules, "readline", fake)

    class Session:
        def list_tools(self):
            return []

    state = chat_terminal.configure_chat_completion(Session())
    assert state == (fake, shell_completer, " \t\n")
    assert fake.completer is not shell_completer

    fake.buffer = "/he"
    fake.begin = 0
    assert fake.completer("/he", 0) == "/help"

    chat_terminal.restore_chat_completion(state)
    assert fake.completer is shell_completer
    assert fake.completer_delims == " \t\n"
