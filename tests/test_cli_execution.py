from types import SimpleNamespace

import pytest

from vramd.cli.execution import run_with_manager


def test_run_with_manager_returns_interrupt_exit_code_for_existing_manager(capsys):
    manager = SimpleNamespace(config=SimpleNamespace(debug=False))

    def interrupted(_manager):
        raise KeyboardInterrupt

    assert run_with_manager(interrupted, manager=manager) == 130
    assert "Interrupted." in capsys.readouterr().err


def test_inference_execution_disables_console_logs_but_keeps_file_logging(monkeypatch):
    from vramd.cli import execution

    captured = {}

    class Config:
        debug = False
        console_logging = True
        file_logging = True

        def model_copy(self, update):
            values = {
                "debug": self.debug,
                "console_logging": self.console_logging,
                "file_logging": self.file_logging,
            }
            values.update(update)
            return SimpleNamespace(**values)

    class App:
        def stop(self):
            pass

    monkeypatch.setattr(execution, "load_config", lambda: Config())
    monkeypatch.setattr(execution, "create_application", lambda config: (
        captured.setdefault("config", config),
        App(),
    )[1])

    assert execution.run_with_manager(
        lambda _app: 0,
        suppress_console_logs=True,
    ) == 0
    assert captured["config"].console_logging is False
    assert captured["config"].file_logging is True


def test_quiet_model_load_disables_console_lifecycle_logs(monkeypatch):
    from types import SimpleNamespace

    from vramd.cli import model

    captured = {}

    def fake_run_with_manager(operation, manager=None, **kwargs):
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(model, "run_with_manager", fake_run_with_manager)
    args = SimpleNamespace(
        name=None,
        force=False,
        gpu=None,
        context_size=None,
        threads=None,
        quiet=True,
        debug=None,
        json=False,
    )

    assert model.handle_load(args) == 0
    assert captured["suppress_console_logs"] is True



@pytest.mark.parametrize(
    "argv",
    [["chat", "--quiet"], ["run", "hello"]],
)
def test_cli_inference_dispatch_suppresses_console_logs(monkeypatch, argv):
    import vramd.cli.main as cli_main

    captured = {}

    def fake_run_with_manager(operation, **kwargs):
        captured.update(kwargs)
        return 0

    monkeypatch.setattr(cli_main, "run_with_manager", fake_run_with_manager)

    assert cli_main.main(argv) == 0
    assert captured["suppress_console_logs"] is True


def test_run_with_manager_preserves_interrupt_status_when_shutdown_fails(
    monkeypatch, capsys
):
    from vramd.cli import execution

    class Config:
        debug = False

        def model_copy(self, update):
            return SimpleNamespace(debug=update.get("debug", self.debug))

    class App:
        def stop(self):
            raise RuntimeError("shutdown failed")

    monkeypatch.setattr(execution, "load_config", lambda: Config())
    monkeypatch.setattr(execution, "create_application", lambda _config: App())

    def interrupted(_app):
        raise KeyboardInterrupt

    assert run_with_manager(interrupted) == 130
    captured = capsys.readouterr()
    assert "Interrupted." in captured.err
    assert "shutdown failed" in captured.err



def test_run_with_manager_treats_user_cancellation_as_success(capsys):
    from vramd.cli.execution import CommandCancelled

    manager = SimpleNamespace(config=SimpleNamespace(debug=False))

    def cancelled(_manager):
        raise CommandCancelled("selection declined")

    assert run_with_manager(cancelled, manager=manager) == 0
    captured = capsys.readouterr()
    assert captured.err == "Cancelled.\n"
    assert captured.out == ""


def test_run_with_manager_keeps_real_errors_as_failures(capsys):
    manager = SimpleNamespace(config=SimpleNamespace(debug=False))

    def failed(_manager):
        raise ValueError("invalid selection")

    assert run_with_manager(failed, manager=manager) == 1
    assert "Error: invalid selection" in capsys.readouterr().err



def test_run_with_manager_configures_owned_components_before_start_and_stops_them(
    monkeypatch,
):
    from vramd.cli import execution

    events = []

    class Config:
        debug = False

        def model_copy(self, update):
            return self

    class Manager:
        config = Config()

        def start(self):
            events.append(("start",))

        def stop(self):
            events.append(("stop",))

    manager = Manager()

    def create(config, *, configure_manager):
        configure_manager(manager)
        manager.start()
        return manager

    monkeypatch.setattr(execution, "load_config", lambda: Config())
    monkeypatch.setattr(execution, "create_application", create)

    result = run_with_manager(
        lambda _manager: events.append(("operation",)) or 0,
        configure_manager=lambda _manager: events.append(("register",)),
    )

    assert result == 0
    assert events == [("register",), ("start",), ("operation",), ("stop",)]
