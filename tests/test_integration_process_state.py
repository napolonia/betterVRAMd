"""Tests for shared Integration process coordination state."""
import threading

import pytest

from vramd.plugins.integration_process_state import IntegrationProcessState


def test_process_state_exposes_one_shared_registry_and_mutation_barrier():
    state = IntegrationProcessState()

    assert state.processes == {}
    assert state.mutating_plugins == set()
    assert state.lock is not None

    marker = object()
    state.processes["plugin/component/instance"] = marker
    assert state.processes["plugin/component/instance"] is marker


def test_mutation_barrier_marks_plugin_until_explicit_release():
    state = IntegrationProcessState()

    state.begin_mutation("example.plugin")
    try:
        assert "example.plugin" in state.mutating_plugins
        with pytest.raises(RuntimeError, match="already active"):
            state.begin_mutation("example.plugin")
        assert "example.plugin" in state.mutating_plugins
    finally:
        state.end_mutation("example.plugin")

    assert "example.plugin" not in state.mutating_plugins


def test_mutation_barrier_serializes_other_threads():
    state = IntegrationProcessState()
    state.begin_mutation("example.plugin")
    acquired = threading.Event()

    def acquire_registry():
        with state.lock:
            acquired.set()

    thread = threading.Thread(target=acquire_registry)
    thread.start()
    try:
        assert not acquired.wait(0.05)
    finally:
        state.end_mutation("example.plugin")

    thread.join(timeout=2)
    assert not thread.is_alive()
    assert acquired.is_set()


def test_mutation_guard_releases_barrier_after_exception():
    state = IntegrationProcessState()

    with pytest.raises(ValueError, match="test failure"):
        with state.mutation_guard("example.plugin"):
            assert "example.plugin" in state.mutating_plugins
            raise ValueError("test failure")

    assert "example.plugin" not in state.mutating_plugins
    assert state.lock.acquire(blocking=False)
    state.lock.release()


def test_mutation_barrier_rejects_unbalanced_release():
    state = IntegrationProcessState()

    with pytest.raises(RuntimeError, match="not active"):
        state.end_mutation("example.plugin")
