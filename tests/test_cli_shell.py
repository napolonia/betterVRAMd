from pathlib import Path

from vramd.cli.main import create_parser
from vramd.cli import shell


def test_history_path_uses_xdg_state_home(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))

    assert shell._history_path() == tmp_path / "bettervramd" / "shell_history"


def test_history_path_uses_user_state_directory_without_xdg(monkeypatch, tmp_path):
    monkeypatch.delenv("XDG_STATE_HOME", raising=False)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)

    assert shell._history_path() == tmp_path / ".local" / "state" / "bettervramd" / "shell_history"


def test_readline_features_are_disabled_for_non_tty(monkeypatch):
    class NonInteractiveInput:
        def isatty(self):
            return False

    monkeypatch.setattr(shell.sys, "stdin", NonInteractiveInput())

    assert shell._configure_readline(create_parser()) is None


def test_completion_candidates_follow_argparse_command_tree():
    parser = create_parser()

    root_candidates = shell._completion_candidates(parser, [], "")
    assert {"model", "help", "exit", "quit"}.issubset(root_candidates)
    assert "model" in shell._completion_candidates(parser, [], "mo")
    assert "help" in shell._completion_candidates(parser, [], "he")
    assert "exit" in shell._completion_candidates(parser, [], "ex")
    assert "list" in shell._completion_candidates(parser, ["model"], "li")
    assert "--json" in shell._completion_candidates(parser, ["model", "list"], "--j")


def test_model_register_completion_includes_filesystem_paths(tmp_path):
    parser = create_parser()
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    model_file = model_dir / "model.gguf"
    projector_file = model_dir / "mmproj.gguf"
    model_file.write_text("", encoding="utf-8")
    projector_file.write_text("", encoding="utf-8")
    (model_dir / "notes.txt").write_text("", encoding="utf-8")

    prefix = str(model_dir / "mo")
    candidates = shell._completion_candidates(
        parser, ["model", "register"], prefix
    )

    assert str(model_file) in candidates
    assert str(projector_file) not in candidates
    assert str(model_dir / "notes.txt") not in candidates

    load_candidates = shell._completion_candidates(
        parser, ["model", "load"], prefix
    )
    assert str(model_file) in load_candidates

    projector_prefix = str(model_dir / "mm")
    projector_candidates = shell._completion_candidates(
        parser,
        ["model", "register", "model.gguf", "--mmproj"],
        projector_prefix,
    )
    assert str(projector_file) in projector_candidates

    # Once the required model path has been entered, completion must not
    # suggest a second positional path unless --mmproj is awaiting a value.
    assert not shell._expects_filesystem_path(
        ["model", "register", "model.gguf"]
    )


def test_toolbox_manage_completion_offers_installed_plugins_and_packages(
    monkeypatch, tmp_path
):
    parser = create_parser()
    monkeypatch.setattr(
        shell, "_installed_plugin_ids",
        lambda prefix="": [
            item for item in ("mock.integration.tool", "web.search")
            if item.startswith(prefix)
        ],
    )

    assert "web.search" in shell._completion_candidates(
        parser, ["toolbox", "manage", "uninstall"], "web"
    )
    assert "web.search" in shell._completion_candidates(
        parser, ["toolbox", "manage", "update"], "web"
    )

    package = tmp_path / "web-search.bvrplugin"
    package.write_bytes(b"package")
    gguf = tmp_path / "model.gguf"
    gguf.write_bytes(b"model")
    other = tmp_path / "notes.txt"
    other.write_text("notes", encoding="utf-8")

    prefix = str(tmp_path / "web")
    install_candidates = shell._completion_candidates(
        parser, ["toolbox", "manage", "install"], prefix
    )
    update_candidates = shell._completion_candidates(
        parser, ["toolbox", "manage", "update", "web.search"], prefix
    )

    assert str(package) in install_candidates
    assert str(package) in update_candidates
    assert str(gguf) not in install_candidates
    assert str(other) not in install_candidates


def test_leaf_commands_accept_quiet_flag():
    parser = create_parser()

    run_args = parser.parse_args(["run", "--quiet", "hello"])
    shell_args = parser.parse_args(["shell", "--quiet"])

    assert run_args.quiet is True
    assert shell_args.quiet is True




def test_shell_banner_lists_all_available_management_and_inference_commands():
    shell_source = (
        Path(__file__).parents[1] / "vramd" / "cli" / "shell.py"
    ).read_text(encoding="utf-8")

    assert '"commands": "help, status, version, model, resource, run, chat, queue, cache, config"' in shell_source


def _fake_readline_module():
    class FakeReadline:
        def __init__(self):
            self.read_path = None
            self.completer = None

        def read_history_file(self, path):
            self.read_path = Path(path)

        def write_history_file(self, path):
            Path(path).write_text("status\n", encoding="utf-8")

        def set_history_length(self, _length):
            pass

        def set_completer(self, completer):
            self.completer = completer

        def parse_and_bind(self, _binding):
            pass

    return FakeReadline()


def test_readline_creates_private_history_file_and_directory(
    monkeypatch, tmp_path
):
    import stat
    import sys

    history_home = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(history_home))

    class InteractiveInput:
        def isatty(self):
            return True

    fake_readline = _fake_readline_module()
    monkeypatch.setattr(shell.sys, "stdin", InteractiveInput())
    monkeypatch.setitem(sys.modules, "readline", fake_readline)

    state = shell._configure_readline(create_parser())

    history_path = history_home / "bettervramd" / "shell_history"
    assert state == (fake_readline, history_path)
    assert history_path.is_file()
    assert stat.S_IMODE(history_path.stat().st_mode) == 0o600
    assert stat.S_IMODE(history_path.parent.stat().st_mode) == 0o700
    assert fake_readline.read_path == history_path


def test_readline_restricts_existing_history_before_reading(
    monkeypatch, tmp_path
):
    import stat
    import sys

    history_home = tmp_path / "state"
    history_path = history_home / "bettervramd" / "shell_history"
    history_path.parent.mkdir(parents=True)
    history_path.write_text("status\n", encoding="utf-8")
    history_path.chmod(0o644)

    monkeypatch.setenv("XDG_STATE_HOME", str(history_home))

    class InteractiveInput:
        def isatty(self):
            return True

    fake_readline = _fake_readline_module()
    monkeypatch.setattr(shell.sys, "stdin", InteractiveInput())
    monkeypatch.setitem(sys.modules, "readline", fake_readline)

    state = shell._configure_readline(create_parser())

    assert state == (fake_readline, history_path)
    assert fake_readline.read_path == history_path
    assert stat.S_IMODE(history_path.stat().st_mode) == 0o600


def test_shell_reports_recoverable_command_errors_on_stderr_and_returns_failure(
    monkeypatch, capsys
):
    from types import SimpleNamespace

    import builtins

    class Config:
        debug = False

        def model_copy(self, update):
            return SimpleNamespace(debug=update.get("debug", self.debug))

    class Manager:
        config = SimpleNamespace(debug=False)

        def __init__(self):
            self.messages = None

        def run(self, *, messages, **_kwargs):
            self.messages = messages
            return SimpleNamespace(text="accepted", reasoning_text="")

        def stop(self):
            pass

    manager = Manager()
    monkeypatch.setattr(shell, "load_config", lambda: Config())
    monkeypatch.setattr(shell, "create_application", lambda _config, **_kwargs: manager)
    monkeypatch.setattr(shell, "_configure_readline", lambda _parser: None)
    lines = iter(("model", 'run "unterminated', "not-a-command", "exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = shell.handle_shell(SimpleNamespace(debug=None, quiet=True))
    captured = capsys.readouterr()

    assert result == 1
    assert manager.messages == [{"role": "user", "content": '"unterminated'}]
    assert "usage: vramd model" in captured.out
    assert "Unknown or incomplete command" not in captured.err
    assert "Invalid command syntax" not in captured.err
    assert "invalid choice" in captured.err
    assert "usage: vramd" not in captured.err
    assert captured.err.count("Error:") == 1
    assert "Invalid command syntax" not in captured.out


def test_shell_argument_errors_are_concise_without_usage_dump():
    import pytest

    parser = create_parser()
    shell._install_shell_argument_errors(parser)

    with pytest.raises(shell.ShellArgumentError, match="unrecognized arguments: lala"):
        parser.parse_args(["toolbox", "manage", "list", "lala"])

    with pytest.raises(shell.ShellArgumentError, match="invalid choice"):
        parser.parse_args(["toolbox", "manage", "not-a-command"])


def test_shell_tracebacks_require_explicit_debug_even_when_config_debug_is_enabled(
    monkeypatch, capsys
):
    import builtins
    from types import SimpleNamespace

    class Config:
        debug = True

        def model_copy(self, update):
            return SimpleNamespace(debug=update.get("debug", self.debug))

    class Manager:
        def stop(self):
            pass

    def fail(_args, _manager):
        raise ValueError("package was not found")

    class Parser:
        _actions = []

        def parse_args(self, _tokens):
            return SimpleNamespace(
                handler=fail,
                requires_manager=True,
                allow_in_shell=True,
            )

    from vramd.cli import main as cli_main

    monkeypatch.setattr(shell, "load_config", lambda: Config())
    monkeypatch.setattr(shell, "create_application", lambda _config, **_kwargs: Manager())
    monkeypatch.setattr(shell, "_configure_readline", lambda _parser: None)
    monkeypatch.setattr(cli_main, "create_parser", lambda: Parser())
    lines = iter(("toolbox", "exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    assert shell.handle_shell(SimpleNamespace(debug=None, quiet=True)) == 1
    error = capsys.readouterr().err
    assert error.strip() == "Error: package was not found"
    assert "Traceback (most recent call last):" not in error


def test_incomplete_nested_shell_command_displays_its_own_help(capsys):
    parser = create_parser()
    args = parser.parse_args(["toolbox", "settings"])

    assert getattr(args, "handler", None) is None
    args._help_parser.print_help()
    output = capsys.readouterr().out

    assert "usage: vramd toolbox settings" in output
    assert "auto-start" in output
    assert "tool" in output


def test_shell_does_not_repeat_status_for_handler_reported_error(
    monkeypatch, capsys
):
    import builtins
    from types import SimpleNamespace

    class Config:
        debug = False

        def model_copy(self, update):
            return SimpleNamespace(debug=update.get("debug", self.debug))

    class Manager:
        def stop(self):
            pass

    def failed(_args):
        print("Error: package file could not be read", file=shell.sys.stderr)
        return 1

    class Parser:
        _actions = []

        def parse_args(self, _tokens):
            return SimpleNamespace(
                handler=failed,
                requires_manager=False,
                allow_in_shell=True,
                debug=False,
            )

    from vramd.cli import main as cli_main

    monkeypatch.setattr(shell, "load_config", lambda: Config())
    monkeypatch.setattr(shell, "create_application", lambda _config, **_kwargs: Manager())
    monkeypatch.setattr(shell, "_configure_readline", lambda _parser: None)
    monkeypatch.setattr(cli_main, "create_parser", lambda: Parser())
    lines = iter(("toolbox", "exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    assert shell.handle_shell(SimpleNamespace(debug=None, quiet=True)) == 1
    error = capsys.readouterr().err
    assert error.strip() == "Error: package file could not be read"
    assert "Command exited with status" not in error


def test_shell_preserves_interrupt_exit_code_for_prompt_and_commands(
    monkeypatch, capsys
):
    import builtins
    from types import SimpleNamespace

    class Config:
        debug = False

        def model_copy(self, update):
            return SimpleNamespace(debug=update.get("debug", self.debug))

    class Manager:
        def stop(self):
            pass

    manager = Manager()
    monkeypatch.setattr(shell, "load_config", lambda: Config())
    monkeypatch.setattr(shell, "create_application", lambda _config, **_kwargs: manager)
    monkeypatch.setattr(shell, "_configure_readline", lambda _parser: None)

    def interrupted_command(_args, _manager):
        return 130

    class Parser:
        _actions = []

        def parse_args(self, _tokens):
            return SimpleNamespace(
                handler=interrupted_command,
                requires_manager=True,
                allow_in_shell=True,
                debug=False,
            )

    from vramd.cli import main as cli_main

    monkeypatch.setattr(cli_main, "create_parser", lambda: Parser())
    lines = iter(("interrupt", "exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = shell.handle_shell(SimpleNamespace(debug=None, quiet=True))
    captured = capsys.readouterr()

    assert result == 130
    assert "Command exited with status 130" in captured.err

    monkeypatch.setattr(
        builtins,
        "input",
        lambda _prompt="": (_ for _ in ()).throw(KeyboardInterrupt()),
    )
    result = shell.handle_shell(SimpleNamespace(debug=None, quiet=True))
    capsys.readouterr()

    assert result == 130



def test_non_tty_shell_omits_banner_and_prompt(monkeypatch, capsys):
    import builtins
    from types import SimpleNamespace

    class Config:
        debug = False

        def model_copy(self, update):
            return SimpleNamespace(debug=update.get("debug", self.debug))

    class Manager:
        def stop(self):
            pass

    class PipedInput:
        def isatty(self):
            return False

    monkeypatch.setattr(shell, "load_config", lambda: Config())
    monkeypatch.setattr(shell, "create_application", lambda _config, **_kwargs: Manager())
    monkeypatch.setattr(shell.sys, "stdin", PipedInput())
    monkeypatch.setattr(shell, "_configure_readline", lambda _parser: None)
    lines = iter(("version", "exit"))
    monkeypatch.setattr(builtins, "input", lambda _prompt="": next(lines))

    result = shell.handle_shell(SimpleNamespace(debug=None, quiet=False))
    captured = capsys.readouterr()

    from vramd import __version__

    assert result == 0
    assert captured.out == __version__ + "\n"
    assert captured.err == ""
    assert "management shell" not in captured.out
    assert "vramd>" not in captured.out



def test_readline_refuses_symlink_history_without_touching_target(
    monkeypatch, tmp_path
):
    import stat
    import sys

    history_home = tmp_path / "state"
    history_dir = history_home / "bettervramd"
    history_dir.mkdir(parents=True)
    target = tmp_path / "unrelated.txt"
    target.write_text("private unrelated content\n", encoding="utf-8")
    target.chmod(0o644)
    history_path = history_dir / "shell_history"
    try:
        history_path.symlink_to(target)
    except (NotImplementedError, OSError):
        import pytest
        pytest.skip("Symlinks are unavailable in this environment.")

    monkeypatch.setenv("XDG_STATE_HOME", str(history_home))

    class InteractiveInput:
        def isatty(self):
            return True

    fake_readline = _fake_readline_module()
    monkeypatch.setattr(shell.sys, "stdin", InteractiveInput())
    monkeypatch.setitem(sys.modules, "readline", fake_readline)

    state = shell._configure_readline(create_parser())

    assert state == (fake_readline, None)
    assert fake_readline.read_path is None
    assert history_path.is_symlink()
    assert target.read_text(encoding="utf-8") == "private unrelated content\n"
    assert stat.S_IMODE(target.stat().st_mode) == 0o644



def test_readline_history_save_atomically_replaces_swapped_symlink(
    monkeypatch, tmp_path
):
    import sys

    history_home = tmp_path / "state"
    monkeypatch.setenv("XDG_STATE_HOME", str(history_home))

    class InteractiveInput:
        def isatty(self):
            return True

    fake_readline = _fake_readline_module()
    monkeypatch.setattr(shell.sys, "stdin", InteractiveInput())
    monkeypatch.setitem(sys.modules, "readline", fake_readline)
    state = shell._configure_readline(create_parser())
    assert state is not None
    _, history_path = state

    target = tmp_path / "unrelated.txt"
    target.write_text("do not overwrite\n", encoding="utf-8")
    history_path.unlink()
    history_path.symlink_to(target)

    shell._save_readline_history(state)

    assert not history_path.is_symlink()
    assert history_path.is_file()
    assert history_path.read_text(encoding="utf-8") == "status\n"
    assert target.read_text(encoding="utf-8") == "do not overwrite\n"



def test_shell_preserves_interrupt_status_when_manager_shutdown_fails(
    monkeypatch, capsys
):
    import builtins
    from types import SimpleNamespace

    class Config:
        debug = False

        def model_copy(self, update):
            return SimpleNamespace(debug=update.get("debug", self.debug))

    class Manager:
        def stop(self):
            raise RuntimeError("shutdown failed")

    monkeypatch.setattr(shell, "load_config", lambda: Config())
    monkeypatch.setattr(shell, "create_application", lambda _config, **_kwargs: Manager())
    monkeypatch.setattr(shell, "_configure_readline", lambda _parser: None)
    monkeypatch.setattr(
        builtins,
        "input",
        lambda _prompt="": (_ for _ in ()).throw(KeyboardInterrupt()),
    )

    result = shell.handle_shell(SimpleNamespace(debug=None, quiet=True))
    captured = capsys.readouterr()

    assert result == 130
    assert "shutdown failed" in captured.err


def test_model_path_completion_preserves_home_prefix_and_handles_options(
    monkeypatch, tmp_path
):
    parser = create_parser()
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    model_dir = tmp_path / "models"
    model_dir.mkdir()
    model_file = model_dir / "model.gguf"
    model_file.write_text("", encoding="utf-8")
    nested_dir = model_dir / "qwen-models"
    nested_dir.mkdir()

    assert shell._filesystem_candidates("~/models/qw") == [
        "~/models/qwen-models/"
    ]
    assert shell._filesystem_candidates("~/models/mo") == [
        "~/models/model.gguf"
    ]

    assert shell._expects_filesystem_path(["model", "load", "--gpu", "0.75"])
    assert shell._expects_filesystem_path(
        ["model", "load", "--context", "8192", "--threads", "4"]
    )
    assert not shell._expects_filesystem_path(
        ["model", "load", "--context"]
    )
    assert not shell._expects_filesystem_path(
        ["model", "load", "registered-model", "--gpu", "0.75"]
    )

    assert shell._expects_filesystem_path(
        ["model", "register", "--json"]
    )
    assert shell._expects_filesystem_path(
        ["model", "register", "model.gguf", "--mmproj"]
    )
    assert not shell._expects_filesystem_path(
        ["model", "register", "model.gguf", "--mmproj", "projector.gguf"]
    )



def test_shell_help_uses_prompt_syntax_not_executable_usage(capsys):
    shell._print_shell_help(create_parser())
    output = capsys.readouterr().out

    assert output.startswith("usage: vramd> <command> ...\n")
    assert "usage: vramd [-h]" not in output
    assert "-h, --help" in output


def test_shell_normalizes_executable_prefix_and_help_shorthand():
    assert shell._normalize_shell_tokens(["vramd", "-h"]) == ["-h"]
    assert shell._normalize_shell_tokens(["vramd", "status"]) == ["status"]
    assert shell._normalize_shell_tokens(["-h", "status"]) == [
        "status", "--help"
    ]
    assert shell._normalize_shell_tokens(["--help", "model"]) == [
        "model", "--help"
    ]
    assert shell._normalize_shell_tokens(["model", "list"]) == [
        "model", "list"
    ]


def test_shell_normalizes_config_set_equals_syntax():
    assert shell._normalize_shell_tokens(
        ["config", "set", "api.enabled", "=", "false", "--persist"]
    ) == ["config", "set", "api.enabled", "false", "--persist"]


def test_run_shell_parser_preserves_prompt_spacing_quotes_and_tabs():
    parsed = shell._parse_run_shell_line('run -n 300 Hello  "quoted"\tworld')
    assert parsed == ["run", "-n", "300", 'Hello  "quoted"\tworld']


def test_run_shell_parser_accepts_executable_prefix_and_model_options():
    parsed = shell._parse_run_shell_line(
        'vramd run --model "my model" --image picture.png -n 300 Describe it'
    )
    assert parsed == [
        "run", "--model", "my model", "--image", "picture.png",
        "-n", "300", "Describe it",
    ]


def test_run_shell_parser_collects_brace_delimited_multiline_prompt(monkeypatch):
    lines = iter(["    First line  with spaces", "", '\t"quoted line"', "  }  "])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(lines))

    parsed = shell._parse_run_shell_line("run -n 300 {")
    assert parsed == [
        "run", "-n", "300",
        '    First line  with spaces\n\n\t"quoted line"',
    ]


def test_brace_prompt_uses_literal_tab_and_restores_completion(
    monkeypatch, capsys
):
    import builtins
    import sys

    class InteractiveInput:
        def isatty(self):
            return True

    fake_readline = _fake_readline_module()
    bindings = []
    fake_readline.parse_and_bind = bindings.append
    monkeypatch.setattr(shell.sys, "stdin", InteractiveInput())
    monkeypatch.setitem(sys.modules, "readline", fake_readline)
    lines = iter(["first\tindented", "}"])
    monkeypatch.setattr(
        builtins, "input", lambda _prompt="": next(lines)
    )

    parsed = shell._parse_run_shell_line("run {")
    assert parsed == ["run", "first\tindented"]
    assert bindings == ["tab: self-insert", "tab: complete"]

    bindings.clear()
    monkeypatch.setattr(
        builtins,
        "input",
        lambda _prompt="": (_ for _ in ()).throw(KeyboardInterrupt()),
    )
    assert shell._parse_run_shell_line("run {") == []
    assert bindings == ["tab: self-insert", "tab: complete"]
    assert capsys.readouterr().out == "\n"



def test_readline_completion_uses_command_context_for_home_and_nested_paths(
    monkeypatch, tmp_path
):
    import sys

    home = tmp_path / "home"
    home.mkdir()
    (home / "models").mkdir()
    (home / "top-level.gguf").write_text("", encoding="utf-8")
    nested_model = home / "models" / "nested.gguf"
    nested_model.write_text("", encoding="utf-8")
    monkeypatch.setattr(Path, "home", lambda: home)
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))

    class InteractiveInput:
        def isatty(self):
            return True

    class CompletionReadline(_fake_readline_module().__class__):
        def __init__(self):
            super().__init__()
            self.buffer = ""
            self.begin = 0
            self.delimiters = None

        def get_line_buffer(self):
            return self.buffer

        def get_begidx(self):
            return self.begin

        def get_endidx(self):
            return len(self.buffer)

        def set_completer_delims(self, delimiters):
            self.delimiters = delimiters

    fake_readline = CompletionReadline()
    monkeypatch.setattr(shell.sys, "stdin", InteractiveInput())
    monkeypatch.setitem(sys.modules, "readline", fake_readline)

    state = shell._configure_readline(create_parser())
    assert state is not None
    assert fake_readline.delimiters == " \t\n"

    # The executable prefix is accepted by the shell parser and must not
    # prevent the completer from reaching model register's path argument.
    fake_readline.buffer = "vramd model register ~/"
    fake_readline.begin = len("vramd model register ")
    completions = []
    index = 0
    while (item := fake_readline.completer("~/", index)) is not None:
        completions.append(item)
        index += 1

    assert "~/models/" in completions
    assert "~/top-level.gguf" in completions
    assert "model" not in completions
    assert "--debug" not in completions

    # Nested directories and the projector value use the same path handling.
    fake_readline.buffer = "model register main.gguf --mmproj ~/models/ne"
    fake_readline.begin = len("model register main.gguf --mmproj ")
    assert fake_readline.completer("~/models/ne", 0) == "~/models/nested.gguf"



def test_shell_registers_runtime_owner_before_manager_start(monkeypatch):
    import builtins
    from types import SimpleNamespace

    events = []

    class Config:
        debug = False

        def model_copy(self, update):
            return self

    class Manager:
        def register_component(self, name, component):
            events.append(("register", name))

        def stop(self):
            events.append(("stop",))

    manager = Manager()

    def create_application(_config, *, configure_manager):
        events.append(("configure",))
        configure_manager(manager)
        events.append(("start",))
        return manager

    monkeypatch.setattr(shell, "load_config", lambda: Config())
    monkeypatch.setattr(shell, "create_application", create_application)
    monkeypatch.setattr(shell, "_configure_readline", lambda _parser: None)
    monkeypatch.setattr(builtins, "input", lambda _prompt="": "exit")

    assert shell.handle_shell(SimpleNamespace(debug=None, quiet=True)) == 0
    assert events == [
        ("configure",), ("register", "toolbox_runtime_owner"),
        ("start",), ("stop",),
    ]
