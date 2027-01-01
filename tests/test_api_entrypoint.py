"""Mock-only tests for the standalone API entrypoint."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vramd.api import __main__ as api_main


def test_startup_prints_application_banner_before_runtime_initialisation(monkeypatch, capsys):
    config = SimpleNamespace(api_enabled=True, log_level="INFO", debug=False)
    manager = Mock()
    api = Mock()
    api.address = ("127.0.0.1", 8080)
    api.restart_requested = False
    api.wait_for_shutdown.side_effect = KeyboardInterrupt

    monkeypatch.setattr(api_main, "load_config", lambda: config)
    monkeypatch.setattr(api_main, "VRAMdManager", lambda config: manager)
    monkeypatch.setattr(api_main, "BetterVRAMdAPI", lambda manager, config: api)

    assert api_main.main() == 0

    output = capsys.readouterr().out
    assert "betterVRAMd" in output
    assert "Local Model Runtime Manager" in output
    assert output.index("betterVRAMd") < output.index("API listening")


def test_manager_cleanup_runs_when_api_shutdown_raises(monkeypatch):
    config = SimpleNamespace(api_enabled=True, log_level="INFO", debug=False)
    manager = Mock()
    api = Mock()
    api.address = ("127.0.0.1", 8080)
    api.restart_requested = False
    api.stop.side_effect = RuntimeError("API shutdown failed")

    monkeypatch.setattr(api_main, "load_config", lambda: config)
    monkeypatch.setattr(api_main, "VRAMdManager", lambda config: manager)
    monkeypatch.setattr(api_main, "BetterVRAMdAPI", lambda manager, config: api)
    monkeypatch.setattr(api_main.signal, "signal", lambda *_args: None)

    with pytest.raises(RuntimeError, match="API shutdown failed"):
        api_main.main()

    api.stop.assert_called_once_with()
    manager.stop.assert_called_once_with()


def test_repeated_sigint_is_ignored_before_api_and_manager_cleanup(monkeypatch):
    config = SimpleNamespace(api_enabled=True, log_level="INFO", debug=False)
    manager = Mock()
    api = Mock()
    api.address = ("127.0.0.1", 8080)
    api.restart_requested = False
    events = []

    class InterruptingEvent:
        def wait(self):
            raise KeyboardInterrupt

    def record_signal(signum, handler):
        events.append(("signal", signum, handler))

    def stop_api():
        events.append(("api_stop",))

    def stop_manager():
        events.append(("manager_stop",))

    api.wait_for_shutdown.side_effect = KeyboardInterrupt
    api.stop.side_effect = stop_api
    manager.stop.side_effect = stop_manager
    monkeypatch.setattr(api_main, "load_config", lambda: config)
    monkeypatch.setattr(api_main, "VRAMdManager", lambda config: manager)
    monkeypatch.setattr(api_main, "BetterVRAMdAPI", lambda manager, config: api)
    monkeypatch.setattr(api_main.signal, "signal", record_signal)

    assert api_main.main() == 0
    assert events == [
        ("signal", api_main.signal.SIGINT, api_main.signal.SIG_IGN),
        ("api_stop",),
        ("manager_stop",),
    ]


def test_restart_reexecutes_original_python_invocation_after_cleanup(monkeypatch):
    config = SimpleNamespace(api_enabled=True, log_level="INFO", debug=False)
    manager = Mock()
    api = Mock()
    api.address = ("127.0.0.1", 8080)
    api.restart_requested = True
    events = []

    api.stop.side_effect = lambda: events.append(("api_stop",))
    manager.stop.side_effect = lambda: events.append(("manager_stop",))
    monkeypatch.setattr(
        api_main.signal,
        "signal",
        lambda signum, handler: events.append(("signal", signum, handler)),
    )
    monkeypatch.setattr(api_main, "load_config", lambda: config)
    monkeypatch.setattr(api_main, "VRAMdManager", lambda config: manager)
    monkeypatch.setattr(api_main, "BetterVRAMdAPI", lambda manager, config: api)
    monkeypatch.setattr(api_main.sys, "orig_argv", ["python", "-m", "vramd.api"], raising=False)
    monkeypatch.setattr(
        api_main.os,
        "execv",
        lambda executable, argv: events.append(("execv", executable, argv)),
    )

    assert api_main.main() == 0
    assert events == [
        ("signal", api_main.signal.SIGINT, api_main.signal.SIG_IGN),
        ("api_stop",),
        ("manager_stop",),
        ("signal", api_main.signal.SIGINT, api_main.signal.SIG_DFL),
        ("execv", api_main.sys.executable, [api_main.sys.executable, "-m", "vramd.api"]),
    ]


def test_restart_does_not_reexec_when_api_cleanup_fails(monkeypatch):
    config = SimpleNamespace(api_enabled=True, log_level="INFO", debug=False)
    manager = Mock()
    api = Mock()
    api.address = ("127.0.0.1", 8080)
    api.restart_requested = True
    api.stop.side_effect = RuntimeError("API shutdown failed")
    execv = Mock()

    monkeypatch.setattr(api_main, "load_config", lambda: config)
    monkeypatch.setattr(api_main, "VRAMdManager", lambda config: manager)
    monkeypatch.setattr(api_main, "BetterVRAMdAPI", lambda manager, config: api)
    monkeypatch.setattr(api_main.signal, "signal", lambda *_args: None)
    monkeypatch.setattr(api_main.os, "execv", execv)

    with pytest.raises(RuntimeError, match="API shutdown failed"):
        api_main.main()

    execv.assert_not_called()
    manager.stop.assert_called_once_with()


def test_runtime_owner_is_registered_before_manager_start_and_stopped_with_manager(monkeypatch):
    config = SimpleNamespace(api_enabled=True, log_level="INFO", debug=False)
    events = []

    class Manager:
        def __init__(self):
            self.components = {}

        def register_component(self, name, component):
            events.append(("register", name))
            self.components[name] = component

        def start(self):
            events.append(("manager_start",))

        def stop(self):
            events.append(("manager_stop",))

    manager = Manager()
    api = Mock()
    api.address = ("127.0.0.1", 8080)
    api.restart_requested = False
    api.wait_for_shutdown.side_effect = KeyboardInterrupt

    monkeypatch.setattr(api_main, "load_config", lambda: config)
    monkeypatch.setattr(api_main, "VRAMdManager", lambda _config: manager)
    monkeypatch.setattr(api_main, "BetterVRAMdAPI", lambda _manager, _config: api)
    monkeypatch.setattr(api_main.signal, "signal", lambda *_args: None)

    assert api_main.main() == 0
    assert events == [
        ("register", "toolbox_runtime_owner"),
        ("manager_start",),
        ("manager_stop",),
    ]
    assert api.stop.call_count == 1
