"""Unit tests for current VRAMDManager lifecycle orchestration.

All worker, backend, registry and scheduler interactions are mocked.
"""

from threading import RLock
from types import SimpleNamespace
from unittest.mock import Mock, call

import pytest

from vramd.core.manager import ManagerState, VRAMdManager
from vramd.core.scheduler import InferenceRequest, RequestStatus


@pytest.fixture
def manager():
    """Create a manager shell without initializing hardware components."""
    instance = VRAMdManager.__new__(VRAMdManager)
    instance._operation_lock = RLock()
    instance.state = ManagerState.RUNNING
    instance.config = SimpleNamespace(gpu_offload="auto")
    instance.lifecycle = Mock()
    instance.lifecycle.active_model = "example"
    instance.lifecycle.get_model_state.return_value = "awake"
    instance.lifecycle.backend.is_ready.return_value = True
    instance.model_registry = Mock()
    instance.scheduler = Mock()
    instance.get_resource_budget = Mock(return_value=object())
    instance.scheduler.next_request.return_value = InferenceRequest(
        request_id=7,
        model_name="example",
        prompt="hello",
    )
    return instance


def test_register_model_delegates_to_lifecycle(manager):
    registered = object()
    manager.lifecycle.register_model.return_value = registered

    result = manager.register_model("/models/example.gguf")

    manager.lifecycle.register_model.assert_called_once_with(
        "/models/example.gguf"
    )
    assert result is registered


def test_unregister_model_delegates_to_lifecycle(manager):
    manager.unregister_model("example")

    manager.lifecycle.unregister_model.assert_called_once_with("example")


def test_execute_request_prepares_then_generates_then_sleeps(manager):
    result = object()
    manager.lifecycle.backend.generate.return_value = result
    completed = object()
    manager.scheduler.complete.return_value = completed
    order = Mock()
    order.attach_mock(manager.lifecycle.prepare_model_for_inference, "prepare")
    order.attach_mock(manager.lifecycle.backend.generate, "generate")
    order.attach_mock(manager.lifecycle.sleep_model, "sleep")

    returned = manager.execute_next()

    assert returned is completed
    assert order.mock_calls == [
        call.prepare(name="example", budget=manager.get_resource_budget.return_value, gpu="auto"),
        call.generate("hello", max_tokens=512, temperature=0.7, top_p=0.95, stop=None, timeout=None),
        call.sleep("example"),
    ]
    manager.scheduler.complete.assert_called_once_with(7, result)


def test_execute_request_sleeps_even_when_generation_fails(manager):
    manager.lifecycle.backend.generate.side_effect = RuntimeError("generation failed")
    failed = object()
    manager.scheduler.fail.return_value = failed

    returned = manager.execute_next()

    assert returned is failed
    manager.lifecycle.sleep_model.assert_called_once_with("example")
    manager.scheduler.fail.assert_called_once_with(7, "generation failed")
    manager.scheduler.complete.assert_not_called()


def test_execute_request_does_not_sleep_if_preparation_fails(manager):
    manager.lifecycle.prepare_model_for_inference.side_effect = RuntimeError(
        "preparation failed"
    )
    failed = object()
    manager.scheduler.fail.return_value = failed

    returned = manager.execute_next()

    assert returned is failed
    manager.lifecycle.backend.generate.assert_not_called()
    manager.lifecycle.sleep_model.assert_not_called()
    manager.scheduler.fail.assert_called_once_with(7, "preparation failed")


def test_recovered_sleep_failure_preserves_completed_inference(manager):
    manager.lifecycle.backend.generate.return_value = object()
    manager.lifecycle.sleep_model.return_value = False
    completed = object()
    manager.scheduler.complete.return_value = completed

    returned = manager.execute_next()

    assert returned is completed
    manager.scheduler.complete.assert_called_once_with(
        7, manager.lifecycle.backend.generate.return_value
    )
    manager.scheduler.fail.assert_not_called()


def test_cleanup_exception_fails_request_even_after_generation(manager):
    manager.lifecycle.backend.generate.return_value = object()
    manager.lifecycle.sleep_model.side_effect = RuntimeError(
        "sleep failed and worker cleanup failed"
    )
    failed = object()
    manager.scheduler.fail.return_value = failed

    returned = manager.execute_next()

    assert returned is failed
    manager.scheduler.complete.assert_not_called()
    manager.scheduler.fail.assert_called_once_with(
        7, "sleep failed and worker cleanup failed"
    )
