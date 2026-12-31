"""Tests for the API-independent Managed Service host factory."""
import pytest

from vramd.plugins.managed_service_host_factory import create_managed_service_host


def test_managed_service_factory_fails_closed_without_launcher():
    class UnexpectedStateStore:
        def read_state(self):
            raise AssertionError("state must not be read without a launcher")

    with pytest.raises(RuntimeError, match="sandbox launcher is unavailable"):
        create_managed_service_host(
            {"installation_id": "provider-1"},
            launcher=None,
            state_store=UnexpectedStateStore(),
            registry=object(),
            plugin_root="/tmp/plugins",
            config=object(),
        )
