from types import SimpleNamespace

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
    monkeypatch.setattr(
        execution,
        "create_application",
        lambda config: captured.setdefault("config", config) or App(),
    )
    # Avoid relying on truthiness of the fake application in the factory.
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
