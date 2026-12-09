"""Mock-only tests for the standalone API entrypoint."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vramd.api import __main__ as api_main


def test_manager_cleanup_runs_when_api_shutdown_raises(monkeypatch):
    config = SimpleNamespace(api_enabled=True, log_level="INFO", debug=False)
    manager = Mock()
    api = Mock()
    api.address = ("127.0.0.1", 8080)
    api.stop.side_effect = RuntimeError("API shutdown failed")

    class InterruptingEvent:
        def wait(self):
            raise KeyboardInterrupt

    monkeypatch.setattr(api_main, "load_config", lambda: config)
    monkeypatch.setattr(api_main, "create_application", lambda config: manager)
    monkeypatch.setattr(api_main, "BetterVRAMdAPI", lambda manager, config: api)
    monkeypatch.setattr(api_main.threading, "Event", InterruptingEvent)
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
    monkeypatch.setattr(api_main, "create_application", lambda config: manager)
    monkeypatch.setattr(api_main, "BetterVRAMdAPI", lambda manager, config: api)
    monkeypatch.setattr(api_main.threading, "Event", InterruptingEvent)
    monkeypatch.setattr(api_main.signal, "signal", record_signal)

    assert api_main.main() == 0
    assert events == [
        ("signal", api_main.signal.SIGINT, api_main.signal.SIG_IGN),
        ("api_stop",),
        ("manager_stop",),
    ]
