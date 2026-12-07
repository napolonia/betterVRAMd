from types import SimpleNamespace

from vramd.cli.execution import run_with_manager


def test_run_with_manager_returns_interrupt_exit_code_for_existing_manager(capsys):
    manager = SimpleNamespace(config=SimpleNamespace(debug=False))

    def interrupted(_manager):
        raise KeyboardInterrupt

    assert run_with_manager(interrupted, manager=manager) == 130
    assert "Interrupted." in capsys.readouterr().err
