import threading

from vramd.plugins.components import ComponentRef
from vramd.plugins.toolbox_tool_operation_state import ToolboxToolOperationState


def test_tool_operation_state_exposes_one_canonical_registry_and_barriers():
    state = ToolboxToolOperationState()

    assert isinstance(state.lock, type(threading.RLock()))
    assert state.active_operations == {}
    assert state.cancel_requested == set()
    assert state.force_quit_requested == set()
    assert state.force_shutdown_components == set()

    operation = {"plugin_id": "example"}
    state.active_operations["event-1"] = operation
    state.cancel_requested.add("event-1")
    state.force_quit_requested.add("event-2")
    component = ComponentRef("example", "tool")
    state.force_shutdown_components.add(component)

    assert state.active_operations["event-1"] is operation
    assert "event-1" in state.cancel_requested
    assert "event-2" in state.force_quit_requested
    assert component in state.force_shutdown_components


def test_tool_operation_activity_callbacks_have_separate_synchronized_registry():
    state = ToolboxToolOperationState()
    callback = lambda _activity: None

    assert state.activity_callbacks_lock is not state.lock
    state.activity_callbacks[("request-1", "call-1")] = callback

    with state.activity_callbacks_lock:
        assert state.activity_callbacks[("request-1", "call-1")] is callback
