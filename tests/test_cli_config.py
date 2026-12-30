import json
from types import SimpleNamespace

import pytest

from vramd.cli.config import (
    _render_config_inventory,
    handle_list,
    handle_reset,
    handle_save,
    handle_set,
)
from vramd.cli.main import create_parser


class ConfigManager:
    config = SimpleNamespace(debug=False)

    def __init__(self):
        self.values = {
            "context_size": 2048,
            "threads": 4,
            "gpu_offload": "auto",
            "worker_max_parallel_requests": 3,
        }

    def get_config(self):
        return dict(self.values)

    def update_config(self, updates):
        self.values.update(updates)
        return self.get_config()


def test_config_parser_exposes_editing_commands():
    parser = create_parser()
    session_set_args = parser.parse_args(["config", "set", "context_size", "4096"])
    show_args = parser.parse_args(["config", "show"])
    list_args = parser.parse_args(["config", "list"])
    assert session_set_args.requires_manager is True
    assert show_args.requires_manager is False
    assert list_args.requires_manager is False

    for command in (
        ["config", "list"],
        ["config", "set", "context_size", "4096", "--json"],
        ["config", "set", "threads", "8", "--persist", "--json"],
        ["config", "save", "context_size", "threads"],
        ["config", "reset", "threads", "--json"],
    ):
        assert parser.parse_args(command).config_command in {"list", "set", "save", "reset"}


def test_config_manager_dispatch_distinguishes_session_and_persistent_set():
    from vramd.cli.main import command_requires_manager

    parser = create_parser()
    session_args = parser.parse_args(["config", "set", "context_size", "4096"])
    persistent_args = parser.parse_args(
        ["config", "set", "threads", "8", "--persist"]
    )
    show_args = parser.parse_args(["config", "show"])
    reset_args = parser.parse_args(["config", "reset", "threads"])

    assert command_requires_manager(session_args) is True
    assert command_requires_manager(persistent_args) is False
    list_args = parser.parse_args(["config", "list"])

    assert command_requires_manager(show_args) is False
    assert command_requires_manager(list_args) is False
    assert command_requires_manager(reset_args) is False


def test_config_set_updates_session_value_and_parses_numbers(capsys):
    manager = ConfigManager()
    args = create_parser().parse_args(["config", "set", "context_size", "4096", "--json"])

    assert handle_set(args, manager) == 0
    assert manager.values["context_size"] == 4096
    result = json.loads(capsys.readouterr().out)
    assert result["scope"] == "current_session"


def test_config_set_rejects_non_runtime_field_without_persist(capsys):
    manager = ConfigManager()
    args = create_parser().parse_args(["config", "set", "api_port", "9000"])

    assert handle_set(args, manager) == 1
    assert "--persist" in capsys.readouterr().err
    assert manager.values == {
        "context_size": 2048,
        "threads": 4,
        "gpu_offload": "auto",
        "worker_max_parallel_requests": 3,
    }


def test_config_set_persist_writes_override_without_mutating_session(monkeypatch, capsys):
    import vramd.cli.config as cli_config

    manager = ConfigManager()
    saved = {}
    monkeypatch.setattr(
        cli_config,
        "save_user_config_overrides",
        lambda updates: saved.update(updates) or {"settings": updates, "path": "/tmp/overrides.json"},
    )
    args = create_parser().parse_args(
        ["config", "set", "threads", "8", "--persist", "--json"]
    )

    assert handle_set(args, manager) == 0
    assert saved == {"threads": 8}
    assert manager.values["threads"] == 4
    assert json.loads(capsys.readouterr().out)["restart_required"] is True


def test_config_save_persists_current_values(monkeypatch, capsys):
    import vramd.cli.config as cli_config

    manager = ConfigManager()
    saved = {}
    monkeypatch.setattr(
        cli_config,
        "save_user_config_overrides",
        lambda updates: saved.update(updates) or {"settings": updates, "path": "/tmp/overrides.json"},
    )
    args = create_parser().parse_args(["config", "save", "threads", "context_size", "--json"])

    assert handle_save(args, manager) == 0
    assert saved == {"threads": 4, "context_size": 2048}
    assert json.loads(capsys.readouterr().out)["restart_required"] is True


def test_config_reset_reports_removed_overrides(monkeypatch, capsys):
    import vramd.cli.config as cli_config

    monkeypatch.setattr(
        cli_config,
        "reset_user_config_overrides",
        lambda names: {"reset": names, "settings": {}, "path": "/tmp/overrides.json"},
    )
    args = create_parser().parse_args(["config", "reset", "threads", "--json"])

    assert handle_reset(args, ConfigManager()) == 0
    assert json.loads(capsys.readouterr().out)["reset"] == ["threads"]


def test_config_list_includes_current_values_and_editability(monkeypatch, capsys):
    import vramd.cli.config as cli_config

    monkeypatch.setattr(
        cli_config,
        "get_config_field_inventory",
        lambda: [{"name": "context_size", "editable": True, "persisted": False}],
    )
    args = create_parser().parse_args(["config", "list", "--json"])

    monkeypatch.setattr(cli_config, "load_config", lambda: SimpleNamespace(model_dump=lambda mode="python": {"context_size": 2048}))

    assert handle_list(args) == 0
    data = json.loads(capsys.readouterr().out)
    assert data[0]["current"] == 2048
    assert data[0]["editable"] is True



def test_config_list_human_output_uses_readable_setting_records(monkeypatch, capsys):
    import os
    import vramd.cli.config as cli_config

    monkeypatch.setattr(
        cli_config.shutil,
        "get_terminal_size",
        lambda fallback=(80, 24): os.terminal_size((76, 24)),
    )
    manager = ConfigManager()
    monkeypatch.setattr(
        cli_config,
        "get_config_field_inventory",
        lambda: [
            {
                "name": "worker_max_parallel_requests",
                "label": "Worker Max Parallel Requests",
                "group": "Inference",
                "editable": False,
                "persisted": True,
                "persisted_value": 3,
                "disposition": "restart_required",
                "description": "A long description that should wrap across lines without being truncated.",
                "default": 1,
                "constraints": {"minimum": 1},
                "type": "int",
            }
        ],
    )

    args = create_parser().parse_args(["config", "list"])
    monkeypatch.setattr(cli_config, "load_config", lambda: SimpleNamespace(model_dump=lambda mode="python": manager.get_config()))

    assert handle_list(args) == 0
    output = capsys.readouterr().out

    assert "[ Inference ]" in output
    assert "worker_max_parallel_requests" in output
    assert "Current" in output
    assert "Default" in output
    assert "Restart required" in output
    assert "Saved override: 3" in output
    assert "without being truncated." in " ".join(output.split())
    assert all(len(line) <= 76 for line in output.splitlines())


def test_parent_command_without_subcommand_shows_its_own_help(capsys):
    from vramd.cli.main import main

    assert main(["config"]) == 0
    config_help = capsys.readouterr().out
    assert "usage: vramd config" in config_help
    assert "set" in config_help
    assert "available commands" not in config_help

    assert main(["model"]) == 0
    model_help = capsys.readouterr().out
    assert "usage: vramd model" in model_help
    assert "register" in model_help
    assert "available commands" not in model_help



def test_config_set_persist_does_not_start_manager(monkeypatch, capsys):
    import vramd.cli.config as cli_config
    import vramd.cli.main as cli_main

    saved = {}
    monkeypatch.setattr(
        cli_config,
        "save_user_config_overrides",
        lambda updates: saved.update(updates) or {
            "settings": updates,
            "path": "/tmp/overrides.json",
        },
    )
    monkeypatch.setattr(
        cli_main,
        "run_with_manager",
        lambda *args, **kwargs: pytest.fail("persistent set must not start a manager"),
    )

    assert cli_main.main(["config", "set", "threads", "8", "--persist", "--json"]) == 0
    assert saved == {"threads": 8}
    assert json.loads(capsys.readouterr().out)["restart_required"] is True


def test_config_reset_does_not_start_manager(monkeypatch, capsys):
    import vramd.cli.config as cli_config
    import vramd.cli.main as cli_main

    monkeypatch.setattr(
        cli_config,
        "reset_user_config_overrides",
        lambda names: {
            "reset": names,
            "settings": {},
            "path": "/tmp/overrides.json",
        },
    )
    monkeypatch.setattr(
        cli_main,
        "run_with_manager",
        lambda *args, **kwargs: pytest.fail("config reset must not start a manager"),
    )

    assert cli_main.main(["config", "reset", "threads", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["reset"] == ["threads"]


def test_config_set_accepts_toml_style_name_for_persistent_setting(monkeypatch, capsys):
    import vramd.cli.config as cli_config

    saved = {}
    monkeypatch.setattr(
        cli_config,
        "save_user_config_overrides",
        lambda updates: saved.update(updates) or {
            "settings": updates,
            "path": "/tmp/overrides.json",
        },
    )
    args = create_parser().parse_args(
        ["config", "set", "api.enabled", "false", "--persist", "--json"]
    )

    assert handle_set(args) == 0
    assert saved == {"api_enabled": False}
    assert json.loads(capsys.readouterr().out)["saved"]["api_enabled"] is False


def test_config_set_equals_syntax_is_normalized():
    from vramd.cli.main import _normalize_config_set_equals

    assert _normalize_config_set_equals(
        ["config", "set", "api.enabled", "=", "false", "--persist"]
    ) == ["config", "set", "api.enabled", "false", "--persist"]


def test_config_set_accepts_toml_style_name_for_message_summary_aggregation(monkeypatch, capsys):
    import vramd.cli.config as cli_config

    saved = {}
    monkeypatch.setattr(
        cli_config,
        "save_user_config_overrides",
        lambda updates: saved.update(updates) or {
            "settings": updates,
            "path": "/tmp/overrides.json",
        },
    )
    args = create_parser().parse_args([
        "config", "set", "context.message_summary_aggregation_enabled",
        "true", "--persist", "--json",
    ])

    assert handle_set(args) == 0
    assert saved == {"context_message_summary_aggregation_enabled": True}
    assert json.loads(capsys.readouterr().out)["saved"][
        "context_message_summary_aggregation_enabled"
    ] is True


def test_config_show_and_list_do_not_start_manager(monkeypatch, capsys):
    import vramd.cli.config as cli_config
    import vramd.cli.main as cli_main

    config_values = {"context_size": 4096, "threads": 8}
    monkeypatch.setattr(
        cli_config,
        "load_config",
        lambda: SimpleNamespace(model_dump=lambda mode="python": config_values),
    )
    monkeypatch.setattr(
        cli_config,
        "get_config_field_inventory",
        lambda: [{"name": "context_size", "editable": True, "persisted": False}],
    )
    monkeypatch.setattr(
        cli_main,
        "run_with_manager",
        lambda *args, **kwargs: pytest.fail("read-only config inspection must not start a manager"),
    )

    assert cli_main.main(["config", "show", "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == config_values

    assert cli_main.main(["config", "list", "--json"]) == 0
    listing = json.loads(capsys.readouterr().out)
    assert listing[0]["current"] == 4096
