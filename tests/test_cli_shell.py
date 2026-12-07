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

    assert "model" in shell._completion_candidates(parser, [], "mo")
    assert "list" in shell._completion_candidates(parser, ["model"], "li")
    assert "--json" in shell._completion_candidates(parser, ["model", "list"], "--j")


def test_leaf_commands_accept_quiet_flag():
    parser = create_parser()

    run_args = parser.parse_args(["run", "--quiet", "hello"])
    shell_args = parser.parse_args(["shell", "--quiet"])

    assert run_args.quiet is True
    assert shell_args.quiet is True
