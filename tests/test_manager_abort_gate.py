"""Mock-only tests for shared-worker generation admission after failures."""

import threading

import pytest

from vramd.core.manager import VRAMdManager


def make_manager():
    manager = VRAMdManager.__new__(VRAMdManager)
    manager._inference_condition = threading.Condition(threading.RLock())
    manager._active_model_abort_reason = None
    return manager


def test_generation_admission_rejects_worker_already_marked_for_abort():
    manager = make_manager()
    manager._active_model_abort_reason = "sibling inference failed"

    with pytest.raises(RuntimeError, match="sibling inference failed"):
        manager._admit_generation()


def test_generation_admission_is_ordered_against_sibling_abort_signal():
    manager = make_manager()
    entered = threading.Event()
    outcome = []

    def admit():
        entered.set()
        try:
            manager._admit_generation()
        except Exception as exc:
            outcome.append(exc)
        else:
            outcome.append(None)

    # Hold the condition while the competing request reaches the admission
    # gate, then publish the failure before allowing that gate to proceed.
    with manager._inference_condition:
        thread = threading.Thread(target=admit)
        thread.start()
        assert entered.wait(timeout=2)
        manager._active_model_abort_reason = "first request failed"

    thread.join(timeout=2)
    assert not thread.is_alive()
    assert len(outcome) == 1
    assert isinstance(outcome[0], RuntimeError)
    assert "first request failed" in str(outcome[0])


def test_generation_admission_allows_request_when_worker_is_healthy():
    manager = make_manager()

    manager._admit_generation()
