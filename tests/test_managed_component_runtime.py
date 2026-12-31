from __future__ import annotations

import threading
from pathlib import Path

import pytest

from vramd.plugins.managed_component_runtime import ManagedComponentRuntime


class FakeStateStore:
    def __init__(self, state):
        self.state = state
        self.read_count = 0

    def read_state(self):
        self.read_count += 1
        return self.state


class FakeServiceRuntime:
    def __init__(self, *, host_factory):
        self.host_factory = host_factory
        self.started = []
        self.stopped = []
        self.leases = []

    def start_for_consumer(self, consumer_id, providers):
        self.started.append((consumer_id, providers))
        return {"service-install-1": "http://127.0.0.1:1234"}

    def stop_for_consumer(self, consumer_id):
        self.stopped.append(consumer_id)

    def lease_for_consumer(self, consumer_id, installation_id):
        self.leases.append((consumer_id, installation_id))
        return ("lease", consumer_id, installation_id)


def _runtime(*, state, launcher_factory=None, platform="linux"):
    store = FakeStateStore(state)
    launcher_calls = []

    def make_launcher(**kwargs):
        launcher_calls.append(kwargs)
        if launcher_factory is not None:
            return launcher_factory(**kwargs)
        return object()

    runtime_calls = []

    def make_runtime(**kwargs):
        runtime = FakeServiceRuntime(**kwargs)
        runtime_calls.append(runtime)
        return runtime

    runtime = ManagedComponentRuntime(
        config=object(),
        state_store=store,
        registry=object(),
        plugin_root=Path("/plugins"),
        process_lock=threading.RLock(),
        consumer_id_factory=lambda plugin, component, instance, fingerprint: (
            f"{plugin}/{component}"
        ),
        application_package=Path("/app"),
        runtime_roots=(Path("/python"),),
        launcher_factory=make_launcher,
        service_runtime_factory=make_runtime,
        platform=platform,
    )
    return runtime, store, launcher_calls, runtime_calls


def test_no_service_dependencies_do_not_initialize_sandbox_runtime():
    runtime, store, launcher_calls, runtime_calls = _runtime(
        state={"consumers": [], "providers": []}
    )

    assert runtime.start_service_dependencies("sample.plugin", "worker") == {}
    assert store.read_count == 1
    assert launcher_calls == []
    assert runtime_calls == []
    assert runtime.launcher is None
    assert runtime.service_runtime is None


def test_committed_service_dependency_initializes_one_shared_runtime():
    provider = {
        "installation_id": "service-install-1",
        "kind": "service",
        "lifecycle_state": "installed",
        "verification_status": "verified",
    }
    state = {
        "consumers": [{
            "state": "committed",
            "consumer": {
                "plugin_id": "sample.plugin",
                "component_id": "worker",
            },
            "provider_installation_id": "service-install-1",
        }],
        "providers": [provider],
    }
    runtime, _store, launcher_calls, runtime_calls = _runtime(state=state)

    endpoints = runtime.start_service_dependencies("sample.plugin", "worker")

    assert endpoints == {"service-install-1": "http://127.0.0.1:1234"}
    assert len(launcher_calls) == 1
    assert len(runtime_calls) == 1
    assert runtime_calls[0].started == [("sample.plugin/worker", [provider])]
    assert runtime.launcher is not None
    assert runtime.service_runtime is runtime_calls[0]


def test_ensure_is_idempotent_and_reuses_launcher_and_service_runtime():
    runtime, _store, launcher_calls, runtime_calls = _runtime(
        state={"consumers": [], "providers": []}
    )

    runtime.ensure()
    runtime.ensure()

    assert len(launcher_calls) == 1
    assert len(runtime_calls) == 1


def test_service_dependency_stop_and_lease_delegate_to_shared_runtime():
    runtime, _store, _launcher_calls, runtime_calls = _runtime(
        state={"consumers": [], "providers": []}
    )
    runtime.ensure()

    runtime.stop_service_dependencies("sample.plugin", "worker")
    lease = runtime.lease_service_dependency(
        "sample.plugin", "worker", "service-install-1"
    )

    assert runtime_calls[0].stopped == ["sample.plugin/worker"]
    assert runtime_calls[0].leases == [
        ("sample.plugin/worker", "service-install-1")
    ]
    assert lease == ("lease", "sample.plugin/worker", "service-install-1")


def test_non_linux_platform_fails_closed_before_initialization():
    runtime, _store, launcher_calls, runtime_calls = _runtime(
        state={"consumers": [], "providers": []},
        platform="win32",
    )

    with pytest.raises(RuntimeError, match="requires Linux"):
        runtime.ensure()

    assert launcher_calls == []
    assert runtime_calls == []
    assert runtime.launcher is None
    assert runtime.service_runtime is None


def test_launcher_initialization_failure_does_not_create_service_runtime():
    def fail_launcher(**_kwargs):
        raise OSError("sandbox unavailable")

    runtime, _store, _launcher_calls, runtime_calls = _runtime(
        state={"consumers": [], "providers": []},
        launcher_factory=fail_launcher,
    )

    with pytest.raises(RuntimeError, match="launcher is unavailable"):
        runtime.ensure()

    assert runtime.launcher is None
    assert runtime.service_runtime is None
    assert runtime_calls == []
