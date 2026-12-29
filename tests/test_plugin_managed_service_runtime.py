from __future__ import annotations

import pytest

from vramd.plugins.managed_service import ManagedServiceState
from vramd.plugins.managed_service_runtime import (
    ManagedServiceRuntime,
    ManagedServiceRuntimeError,
)


class FakeHost:
    def __init__(self, *, fail=False):
        self._state = ManagedServiceState.STOPPED
        self._endpoint = None
        self.fail = fail
        self.starts = 0
        self.stops = 0

    @property
    def state(self):
        return self._state

    @property
    def endpoint(self):
        return self._endpoint if self._state == ManagedServiceState.RUNNING else None

    def start(self):
        self.starts += 1
        if self.fail:
            self._state = ManagedServiceState.FAILED
            raise RuntimeError("controlled startup failure")
        self._state = ManagedServiceState.RUNNING
        self._endpoint = f"http://127.0.0.1:{8000 + self.starts}"
        return self._endpoint

    def stop(self):
        self.stops += 1
        self._state = ManagedServiceState.STOPPED
        self._endpoint = None


def provider(installation_id="prv_service_one"):
    return {
        "installation_id": installation_id,
        "kind": "service",
        "verification_status": "verified",
        "lifecycle_state": "installed",
    }


def test_shared_service_starts_once_and_stops_after_last_plugin_releases_it():
    hosts = {}

    def factory(record):
        host = hosts.setdefault(record["installation_id"], FakeHost())
        return host

    runtime = ManagedServiceRuntime(host_factory=factory)
    first = runtime.start_for_plugin("first.plugin", [provider()])
    second = runtime.start_for_plugin("second.plugin", [provider()])

    assert first["prv_service_one"].startswith("http://127.0.0.1:")
    assert second["prv_service_one"] == first["prv_service_one"]
    assert hosts["prv_service_one"].starts == 1

    runtime.stop_for_plugin("first.plugin")
    assert hosts["prv_service_one"].stops == 0
    assert runtime.endpoint("prv_service_one") == first["prv_service_one"]

    runtime.stop_for_plugin("second.plugin")
    assert hosts["prv_service_one"].stops == 1
    assert runtime.endpoint("prv_service_one") is None


def test_failed_multi_service_start_rolls_back_services_started_by_that_request():
    hosts = {}

    def factory(record):
        installation_id = record["installation_id"]
        if installation_id not in hosts:
            hosts[installation_id] = FakeHost(fail=installation_id == "prv_service_two")
        return hosts[installation_id]

    runtime = ManagedServiceRuntime(host_factory=factory)
    with pytest.raises(ManagedServiceRuntimeError, match="could not start"):
        runtime.start_for_plugin(
            "first.plugin",
            [provider("prv_service_one"), provider("prv_service_two")],
        )

    assert hosts["prv_service_one"].starts == 1
    assert hosts["prv_service_one"].stops == 1


def test_only_verified_installed_service_providers_are_accepted():
    runtime = ManagedServiceRuntime(host_factory=lambda record: FakeHost())
    invalid = {**provider(), "verification_status": "pending"}
    with pytest.raises(ManagedServiceRuntimeError, match="verified, installed"):
        runtime.start_for_plugin("first.plugin", [invalid])


def test_repeated_plugin_start_reconciles_changed_service_references():
    hosts = {}

    def factory(record):
        return hosts.setdefault(record["installation_id"], FakeHost())

    runtime = ManagedServiceRuntime(host_factory=factory)
    runtime.start_for_plugin("first.plugin", [provider("prv_service_one")])
    runtime.start_for_plugin("first.plugin", [provider("prv_service_two")])

    assert hosts["prv_service_one"].stops == 1
    assert hosts["prv_service_two"].starts == 1


def test_active_service_lease_defers_stop_until_operation_releases_it():
    hosts = {}

    def factory(record):
        return hosts.setdefault(record["installation_id"], FakeHost())

    runtime = ManagedServiceRuntime(host_factory=factory)
    runtime.start_for_plugin("first.plugin", [provider()])
    host = hosts["prv_service_one"]

    with runtime.lease("first.plugin", "prv_service_one") as endpoint:
        assert endpoint == runtime.endpoint("prv_service_one")
        runtime.stop_for_plugin("first.plugin")
        assert host.stops == 0
        assert runtime.endpoint("prv_service_one") == endpoint

    assert host.stops == 1
    assert runtime.endpoint("prv_service_one") is None


def test_service_lease_requires_a_provider_reference_from_that_plugin():
    runtime = ManagedServiceRuntime(host_factory=lambda record: FakeHost())
    with pytest.raises(ManagedServiceRuntimeError, match="no committed runtime reference"):
        with runtime.lease("first.plugin", "prv_service_one"):
            pass


def test_distinct_integration_components_share_service_without_sharing_lifecycle():
    hosts = {}

    def factory(record):
        return hosts.setdefault(record["installation_id"], FakeHost())

    runtime = ManagedServiceRuntime(host_factory=factory)
    first_id = "web-search/search-integration"
    second_id = "other-plugin/other-integration"
    first = runtime.start_for_consumer(first_id, [provider()])
    second = runtime.start_for_consumer(second_id, [provider()])

    assert second == first
    assert hosts["prv_service_one"].starts == 1

    runtime.stop_for_consumer(first_id)
    assert hosts["prv_service_one"].stops == 0
    assert runtime.endpoint("prv_service_one") == first["prv_service_one"]

    with runtime.lease_for_consumer(second_id, "prv_service_one") as endpoint:
        assert endpoint == first["prv_service_one"]
        runtime.stop_for_consumer(second_id)
        assert hosts["prv_service_one"].stops == 0

    assert hosts["prv_service_one"].stops == 1


def test_active_service_leases_identify_the_integration_consumer():
    runtime = ManagedServiceRuntime(host_factory=lambda _record: FakeHost())
    consumer_id = "web-search/search-integration"
    runtime.start_for_consumer(consumer_id, [provider()])

    with runtime.lease_for_consumer(consumer_id, "prv_service_one"):
        active = runtime.active_references()

    assert active == [{
        "reference_id": "integration:web-search/search-integration:lease:0",
        "provider_installation_id": "prv_service_one",
        "resource_id": None,
    }]

def test_component_runtime_initializes_independently_of_legacy_plugin_runtime_toggle(monkeypatch):
    import threading
    from types import SimpleNamespace

    from vramd.api import server as api_server

    launcher_instances = []
    runtime_instances = []

    class FakeLauncher:
        def __init__(self, **kwargs):
            launcher_instances.append(kwargs)

    class FakeRuntime:
        def __init__(self, *, host_factory):
            runtime_instances.append(host_factory)

    api = object.__new__(api_server.BetterVRAMdAPI)
    api.config = SimpleNamespace(plugin_runtime_enabled=False)
    api._managed_integration_processes_lock = threading.RLock()
    api._managed_service_launcher = None
    api.managed_service_runtime = None
    api._create_managed_service_host = lambda _provider: None

    monkeypatch.setattr(api_server.sys, "platform", "linux")
    monkeypatch.setattr(api_server, "LinuxBubblewrapIntegrationLauncher", FakeLauncher)
    monkeypatch.setattr(api_server, "ManagedServiceRuntime", FakeRuntime)

    api._ensure_managed_component_runtime()
    api._ensure_managed_component_runtime()

    assert api.config.plugin_runtime_enabled is False
    assert len(launcher_instances) == 1
    assert len(runtime_instances) == 1
    assert runtime_instances[0] == api._create_managed_service_host
    assert api._managed_service_launcher is not None
    assert api.managed_service_runtime is not None



def test_instance_and_configuration_scoped_consumers_share_provider_lifecycle():
    hosts = {}

    def factory(record):
        return hosts.setdefault(record["installation_id"], FakeHost())

    runtime = ManagedServiceRuntime(host_factory=factory)
    fingerprint_one = "1" * 64
    fingerprint_two = "2" * 64
    first_id = f"web.search/search-integration/primary/{fingerprint_one}"
    second_id = f"web.search/search-integration/primary/{fingerprint_two}"
    third_id = f"web.search/search-integration/secondary/{fingerprint_one}"

    first = runtime.start_for_consumer(first_id, [provider()])
    second = runtime.start_for_consumer(second_id, [provider()])
    third = runtime.start_for_consumer(third_id, [provider()])

    assert first == second == third
    assert hosts["prv_service_one"].starts == 1

    runtime.stop_for_consumer(first_id)
    runtime.stop_for_consumer(second_id)
    assert hosts["prv_service_one"].stops == 0
    runtime.stop_for_consumer(third_id)
    assert hosts["prv_service_one"].stops == 1
