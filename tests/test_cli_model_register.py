from types import SimpleNamespace

import pytest

from vramd.cli.main import create_parser
import vramd.cli.model as cli_model


class RegistrationManager:
    config = SimpleNamespace(
        debug=False,
        model_directory="/models",
    )

    def __init__(self, candidates):
        self.candidates = candidates
        self.registered = None

    def discover_models(self):
        return list(self.candidates)

    def register_model(self, path, *, mmproj_path=None, progress_callback=None):
        self.registered = (path, mmproj_path, progress_callback)
        return {"name": "registered-model"}


def _run_register(monkeypatch, args, manager):
    monkeypatch.setattr(
        cli_model,
        "run_with_manager",
        lambda operation, manager=None, **_kwargs: operation(manager),
    )
    return cli_model.handle_register(args, manager)


def test_model_register_path_is_optional():
    args = create_parser().parse_args(["model", "register"])
    assert args.path is None


def test_model_register_chooser_selects_discovered_unregistered_model(
    monkeypatch, capsys
):
    manager = RegistrationManager([
        {
            "name": "already-registered",
            "path": "/models/already-registered.gguf",
            "registered": True,
        },
        {
            "name": "qwen-test",
            "filename": "qwen-test.gguf",
            "path": "/models/qwen-test.gguf",
            "registered": False,
        },
    ])

    class InteractiveInput:
        def isatty(self):
            return True

    monkeypatch.setattr(cli_model.sys, "stdin", InteractiveInput())
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1")
    args = create_parser().parse_args([
        "model", "register", "--mmproj", "/models/mmproj.gguf"
    ])

    assert _run_register(monkeypatch, args, manager) == 0
    captured = capsys.readouterr()
    assert "qwen-test" in captured.err
    assert "already-registered" not in captured.err
    assert manager.registered[0] == "/models/qwen-test.gguf"
    assert manager.registered[1] == "/models/mmproj.gguf"
    assert callable(manager.registered[2])


def test_model_register_without_tty_lists_choices_and_requests_path(
    monkeypatch, capsys
):
    manager = RegistrationManager([
        {
            "name": "qwen-test",
            "path": "/models/qwen-test.gguf",
            "registered": False,
        }
    ])

    class NonInteractiveInput:
        def isatty(self):
            return False

    monkeypatch.setattr(cli_model.sys, "stdin", NonInteractiveInput())
    args = create_parser().parse_args(["model", "register"])

    with pytest.raises(ValueError, match="No GGUF_PATH was supplied"):
        _run_register(monkeypatch, args, manager)

    captured = capsys.readouterr()
    assert "qwen-test" in captured.err
    assert "/models/qwen-test.gguf" in captured.err
    assert manager.registered is None


def test_model_register_no_discovered_models_explains_explicit_path(
    monkeypatch,
):
    manager = RegistrationManager([])
    args = create_parser().parse_args(["model", "register"])

    with pytest.raises(ValueError, match="No unregistered GGUF models"):
        _run_register(monkeypatch, args, manager)


def test_model_register_explicit_path_skips_discovery(monkeypatch):
    manager = RegistrationManager([])
    args = create_parser().parse_args([
        "model", "register", "/outside/models/custom.gguf"
    ])

    assert _run_register(monkeypatch, args, manager) == 0
    assert manager.registered[0] == "/outside/models/custom.gguf"


def test_model_register_chooser_can_be_cancelled(monkeypatch):
    manager = RegistrationManager([
        {
            "name": "qwen-test",
            "path": "/models/qwen-test.gguf",
            "registered": False,
        }
    ])

    class InteractiveInput:
        def isatty(self):
            return True

    monkeypatch.setattr(cli_model.sys, "stdin", InteractiveInput())
    monkeypatch.setattr("builtins.input", lambda _prompt="": "0")
    args = create_parser().parse_args(["model", "register"])

    with pytest.raises(ValueError, match="registration cancelled"):
        _run_register(monkeypatch, args, manager)

    assert manager.registered is None



def test_model_register_directory_discovers_nested_unregistered_models(
    monkeypatch, tmp_path
):
    nested = tmp_path / "publisher" / "model"
    nested.mkdir(parents=True)
    model_file = nested / "nested-model.gguf"
    model_file.write_bytes(b"GGUF")
    projector = nested / "mmproj-nested-model.gguf"
    projector.write_bytes(b"GGUF")
    registered_file = tmp_path / "already" / "registered.gguf"
    registered_file.parent.mkdir()
    registered_file.write_bytes(b"GGUF")

    class DirectoryManager(RegistrationManager):
        def list_models(self):
            return [{"name": "registered", "path": str(registered_file)}]

    manager = DirectoryManager([])
    class InteractiveInput:
        def isatty(self):
            return True

    monkeypatch.setattr(cli_model.sys, "stdin", InteractiveInput())
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1")
    args = create_parser().parse_args(["model", "register", str(tmp_path)])

    assert _run_register(monkeypatch, args, manager) == 0
    assert manager.registered[0] == str(model_file.resolve())


class UnregisterManager:
    config = SimpleNamespace(debug=False)

    def __init__(self):
        self.removed = None

    def list_models(self):
        return [
            {"name": "zeta-model", "path": "/models/zeta.gguf"},
            {"name": "alpha-model", "path": "/models/alpha.gguf"},
        ]

    def unregister_model(self, name):
        self.removed = name
        return {"unregistered": name}


def test_model_unregister_without_name_offers_sorted_choices(
    monkeypatch, capsys
):
    manager = UnregisterManager()

    class InteractiveInput:
        def isatty(self):
            return True

    monkeypatch.setattr(cli_model.sys, "stdin", InteractiveInput())
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1")
    monkeypatch.setattr(
        cli_model,
        "run_with_manager",
        lambda operation, manager=None, **_kwargs: operation(manager),
    )
    args = create_parser().parse_args(["model", "unregister"])

    assert cli_model.handle_unregister(args, manager) == 0
    assert manager.removed == "alpha-model"
    assert "alpha-model" in capsys.readouterr().err


def test_model_unregister_chooser_can_be_cancelled(monkeypatch):
    manager = UnregisterManager()

    class InteractiveInput:
        def isatty(self):
            return True

    monkeypatch.setattr(cli_model.sys, "stdin", InteractiveInput())
    monkeypatch.setattr("builtins.input", lambda _prompt="": "0")
    monkeypatch.setattr(
        cli_model,
        "run_with_manager",
        lambda operation, manager=None, **_kwargs: operation(manager),
    )
    args = create_parser().parse_args(["model", "unregister"])

    with pytest.raises(ValueError, match="unregistration cancelled"):
        cli_model.handle_unregister(args, manager)

    assert manager.removed is None


def test_model_unregister_without_name_non_tty_lists_models(monkeypatch, capsys):
    manager = UnregisterManager()

    class NonInteractiveInput:
        def isatty(self):
            return False

    monkeypatch.setattr(cli_model.sys, "stdin", NonInteractiveInput())
    monkeypatch.setattr(
        cli_model,
        "run_with_manager",
        lambda operation, manager=None, **_kwargs: operation(manager),
    )
    args = create_parser().parse_args(["model", "unregister"])

    with pytest.raises(ValueError, match="No MODEL was supplied"):
        cli_model.handle_unregister(args, manager)

    assert manager.removed is None
    assert "alpha-model" in capsys.readouterr().err
