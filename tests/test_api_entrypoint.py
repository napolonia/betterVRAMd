"""Mock-only tests for the standalone API entrypoint."""

from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from vramd.api import __main__ as api_main


def test_manager_cleanup_runs_when_api_shutdown_raises(monkeypatch):
    config = SimpleNamespace(api_enabled=True, log_level="INFO")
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

    with pytest.raises(RuntimeError, match="API shutdown failed"):
        api_main.main()

    api.stop.assert_called_once_with()
    manager.stop.assert_called_once_with()
