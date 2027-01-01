from __future__ import annotations

from types import SimpleNamespace

import pytest

from vramd.plugins.integration_process_runtime import (
    IntegrationCredentialStoreState,
    IntegrationProcessRuntime,
)
from vramd.plugins.integration_connections import (
    IntegrationConnectionError,
    IntegrationConnectionManager,
)
from vramd.plugins import integration_process_runtime as runtime_module
from vramd.plugins.integration_process_state import IntegrationProcessState
from vramd.plugins.integrations import IntegrationUsageTracker


class FakeHost:
    def __init__(self, *, process=None, stop_error=None, force_error=None):
        self.process = process
        self.stop_error = stop_error
        self.force_error = force_error
        self.events = []

    def stop(self):
        self.events.append("stop")
        if self.stop_error:
            raise self.stop_error
        self.process = None

    def force_quit(self):
        self.events.append("force_quit")
        if self.force_error:
            raise self.force_error
        self.process = None


def make_runtime(state=None):
    state = state or IntegrationProcessState()
    runtime = IntegrationProcessRuntime(
        process_state=state,
        managed_component_runtime=SimpleNamespace(),
        config_store=SimpleNamespace(usage_tracker=IntegrationUsageTracker()),
        registry=object(),
        plugin_root=".",
        state_store=object(),
        catalog=object(),
        credential_store_state=IntegrationCredentialStoreState(object()),
    )
    return runtime, state


def test_consumer_id_preserves_component_and_immutable_instance_identity():
    runtime, _state = make_runtime()
    assert runtime.consumer_id("sample.plugin", "search") == "sample.plugin/search"
    assert runtime.consumer_id(
        "sample.plugin", "search", None, "a" * 64
    ) == f"sample.plugin/search/__unbound__/{'a' * 64}"


def test_consumer_id_rejects_mismatched_instance_component():
    runtime, _state = make_runtime()
    from vramd.plugins.components import ComponentRef
    from vramd.plugins.integrations import IntegrationInstanceRef

    ref = IntegrationInstanceRef(ComponentRef("other.plugin", "search"), "primary")
    with pytest.raises(ValueError, match="does not match"):
        runtime.consumer_id("sample.plugin", "search", ref, "a" * 64)


def test_stop_reaps_before_removing_registry_entry():
    runtime, state = make_runtime()
    host = FakeHost(process=object())
    state.processes["sample.plugin/search"] = host

    runtime.stop("sample.plugin", "search")

    assert host.events == ["stop"]
    assert state.processes == {}


def test_failed_stop_keeps_registry_entry_for_safe_recovery():
    runtime, state = make_runtime()
    host = FakeHost(process=object(), stop_error=RuntimeError("still active"))
    state.processes["sample.plugin/search"] = host

    with pytest.raises(RuntimeError, match="still active"):
        runtime.stop("sample.plugin", "search")

    assert state.processes["sample.plugin/search"] is host


def test_force_quit_keeps_registry_entry_when_process_cleanup_is_uncertain():
    runtime, state = make_runtime()
    host = FakeHost(process=object())
    state.processes["sample.plugin/search"] = host
    host.force_quit = lambda: None

    with pytest.raises(RuntimeError, match="uncertain"):
        runtime.force_quit("sample.plugin", "search")

    assert state.processes["sample.plugin/search"] is host


def test_active_process_status_is_scoped_to_component_and_live_child():
    runtime, state = make_runtime()
    alive = SimpleNamespace(process=SimpleNamespace(poll=lambda: None))
    exited = SimpleNamespace(process=SimpleNamespace(poll=lambda: 0))
    state.processes.update({
        "sample.plugin/search/primary/" + "a" * 64: alive,
        "sample.plugin/search/secondary/" + "b" * 64: exited,
        "sample.plugin/fetch/primary/" + "c" * 64: alive,
    })

    assert runtime.has_active_process("sample.plugin", "search") is True
    assert runtime.has_active_process("sample.plugin", "fetch") is True
    assert runtime.has_active_process("sample.plugin", "other") is False


def test_stop_plugin_only_stops_that_plugins_children():
    runtime, state = make_runtime()
    first = FakeHost(process=object())
    second = FakeHost(process=object())
    other = FakeHost(process=object())
    state.processes.update({
        "sample.plugin/search": first,
        "sample.plugin/fetch/primary/" + "a" * 64: second,
        "other.plugin/search": other,
    })

    runtime.stop_plugin_processes("sample.plugin")

    assert first.events == ["stop"]
    assert second.events == ["stop"]
    assert other.events == []
    assert set(state.processes) == {"other.plugin/search"}


def test_stop_all_attempts_every_child_and_retains_uncertain_child():
    runtime, state = make_runtime()
    failed = FakeHost(process=object(), stop_error=RuntimeError("still active"))
    stopped = FakeHost(process=object())
    state.processes.update({"a.plugin/search": failed, "b.plugin/search": stopped})

    with pytest.raises(RuntimeError, match="a.plugin/search: still active"):
        runtime.stop_all()

    assert failed.events == ["stop"]
    assert stopped.events == ["stop"]
    assert state.processes == {"a.plugin/search": failed}



def test_package_mutation_marks_barrier_before_stopping_sessions_and_children():
    runtime, state = make_runtime()
    events = []
    host = FakeHost(process=object())
    state.processes["sample.plugin/search"] = host
    runtime.connection_manager = SimpleNamespace(
        stop_plugin=lambda plugin_id: events.append(
            ("connections", plugin_id, plugin_id in state.mutating_plugins)
        )
    )

    runtime.begin_package_mutation("sample.plugin")

    assert events == [("connections", "sample.plugin", True)]
    assert host.events == ["stop"]
    assert state.processes == {}
    assert "sample.plugin" in state.mutating_plugins
    runtime.end_package_mutation("sample.plugin")
    assert "sample.plugin" not in state.mutating_plugins


def test_failed_package_mutation_cleanup_releases_barrier_but_retains_child():
    runtime, state = make_runtime()
    host = FakeHost(process=object(), stop_error=RuntimeError("cannot reap"))
    state.processes["sample.plugin/search"] = host
    runtime.connection_manager = SimpleNamespace(stop_plugin=lambda _plugin: None)

    with pytest.raises(RuntimeError, match="cannot reap"):
        runtime.begin_package_mutation("sample.plugin")

    assert "sample.plugin" not in state.mutating_plugins
    assert state.processes["sample.plugin/search"] is host


def test_package_mutation_preserves_active_integration_lease_blocker():
    from vramd.plugins.components import ComponentRef
    from vramd.plugins.integrations import IntegrationInstanceRef

    runtime, state = make_runtime()
    tracker = IntegrationUsageTracker()
    instance_refs = [
        IntegrationInstanceRef(ComponentRef("sample.plugin", "provider"), "primary"),
        IntegrationInstanceRef(ComponentRef("sample.plugin", "provider"), "secondary"),
    ]
    for instance_ref in instance_refs:
        tracker.acquire(instance_ref)
    manager = IntegrationConnectionManager(
        start_process=lambda *_args: None,
        stop_process=lambda *_args: None,
        usage_tracker=tracker,
    )
    manager._connections.update({
        ("sample.plugin", "provider", "primary", "fingerprint-a"): object(),
        ("sample.plugin", "provider", "secondary", "fingerprint-b"): object(),
    })
    runtime.connection_manager = manager

    with pytest.raises(IntegrationConnectionError) as caught:
        runtime.begin_package_mutation("sample.plugin")

    assert caught.value.code == "integration_in_use"
    assert [tracker.usage_count(item) for item in instance_refs] == [1, 1]
    assert "sample.plugin" not in state.mutating_plugins


def test_credential_store_is_created_lazily_and_reused(monkeypatch):
    registry = object()
    created = []

    class FakeCredentialStore:
        def __init__(self, *, registry):
            created.append(registry)

    monkeypatch.setattr(runtime_module, "PluginCredentialStore", FakeCredentialStore)
    state = IntegrationCredentialStoreState(registry)
    assert state.value is None
    first = state.get_or_create()
    assert state.get_or_create() is first
    assert state.value is first
    assert created == [registry]


def test_connection_manager_callbacks_are_owned_by_runtime():
    runtime, _state = make_runtime()
    manager = runtime.create_connection_manager()

    assert runtime.create_connection_manager() is manager
    assert manager._start_process.__self__ is runtime
    assert manager._stop_process.__self__ is runtime
    assert manager._force_quit_process.__self__ is runtime
