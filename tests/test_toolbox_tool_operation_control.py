from __future__ import annotations

import pytest

from vramd.plugins.action_authorization import ActionAuthorizationError
from vramd.plugins.toolbox_tool_operation_control import ToolboxToolOperationControl
from vramd.plugins.toolbox_tool_operation_state import ToolboxToolOperationState


EVENT_ID = "a" * 32


class FakeDatabase:
    def __init__(self, event=None):
        self.event = event

    def get_tool_event(self, operation_id):
        assert operation_id == EVENT_ID
        if self.event is None:
            raise ValueError("missing")
        return dict(self.event)


def _event(**overrides):
    event = {
        "conversation_id": "chat-1",
        "status": "running",
        "plugin_id": "plugin",
        "component_id": "search",
        "action_id": "lookup",
        "request_id": "42",
        "tool_call_id": "call-1",
    }
    event.update(overrides)
    return event


def _control(event=None):
    state = ToolboxToolOperationState()
    database = FakeDatabase(event)
    return ToolboxToolOperationControl(database=database, state=state), state, database


def test_force_quit_validates_durable_identity_and_invokes_exact_active_handle():
    control, state, _database = _control(_event())
    calls = []
    state.active_operations[EVENT_ID] = {
        **_event(),
        "force_quit": lambda: calls.append("quit"),
    }

    result = control.force_quit_plugin_action("chat-1", EVENT_ID)

    assert result == {
        "tool_event_id": EVENT_ID,
        "conversation_id": "chat-1",
        "force_quit": True,
    }
    assert calls == ["quit"]
    assert EVENT_ID in state.force_quit_requested
    assert control.consume_force_quit_request(EVENT_ID) is True
    assert control.consume_force_quit_request(EVENT_ID) is False


@pytest.mark.parametrize(
    ("conversation_id", "event", "code"),
    [
        ("", _event(), "tool_event_identity_invalid"),
        ("chat-2", _event(), "tool_operation_not_active"),
        ("chat-1", _event(status="completed"), "tool_operation_not_active"),
        ("chat-1", None, "tool_event_not_found"),
    ],
)
def test_force_quit_rejects_invalid_or_nonrunning_durable_events(
    conversation_id, event, code
):
    control, _state, _database = _control(event)
    with pytest.raises(ActionAuthorizationError) as error:
        control.force_quit_plugin_action(conversation_id, EVENT_ID)
    assert error.value.code == code


def test_force_quit_requires_exact_live_operation_metadata():
    control, state, _database = _control(_event())
    state.active_operations[EVENT_ID] = {
        **_event(),
        "action_id": "different",
        "force_quit": lambda: None,
    }
    with pytest.raises(ActionAuthorizationError) as error:
        control.force_quit_plugin_action("chat-1", EVENT_ID)
    assert error.value.code == "tool_operation_force_quit_unavailable"


def test_force_quit_failure_releases_pending_marker():
    control, state, _database = _control(_event())

    def fail():
        raise RuntimeError("could not reap")

    state.active_operations[EVENT_ID] = {**_event(), "force_quit": fail}
    with pytest.raises(ActionAuthorizationError) as error:
        control.force_quit_plugin_action("chat-1", EVENT_ID)
    assert error.value.code == "tool_force_quit_failed"
    assert EVENT_ID not in state.force_quit_requested


def test_force_quit_is_idempotently_blocked_while_request_is_pending():
    control, state, _database = _control(_event())
    calls = []
    state.active_operations[EVENT_ID] = {
        **_event(),
        "force_quit": lambda: calls.append("quit"),
    }
    state.force_quit_requested.add(EVENT_ID)

    with pytest.raises(ActionAuthorizationError) as error:
        control.force_quit_plugin_action("chat-1", EVENT_ID)
    assert error.value.code == "tool_operation_force_quit_pending"
    assert calls == []



def test_database_provider_is_resolved_for_each_operation():
    first = FakeDatabase(_event())
    current = {"database": first}
    state = ToolboxToolOperationState()
    control = ToolboxToolOperationControl(
        database_provider=lambda: current["database"],
        state=state,
    )
    assert control.read_tool_event(EVENT_ID) == first.event

    second = FakeDatabase(_event(action_id="updated"))
    current["database"] = second
    assert control.read_tool_event(EVENT_ID) == second.event

def test_read_tool_event_uses_canonical_database():
    control, _state, database = _control(_event())
    assert control.read_tool_event(EVENT_ID) == database.event


def test_cancel_validates_durable_identity_and_invokes_exact_active_handle():
    control, state, _database = _control(_event())
    calls = []
    state.active_operations[EVENT_ID] = {
        **_event(),
        "cancel": lambda: calls.append("cancel"),
    }

    result = control.cancel_plugin_action("chat-1", EVENT_ID)

    assert result == {
        "tool_event_id": EVENT_ID,
        "conversation_id": "chat-1",
        "cancel_requested": True,
    }
    assert calls == ["cancel"]
    assert EVENT_ID in state.cancel_requested
    assert control.consume_cancel_request(EVENT_ID) is True
    assert control.consume_cancel_request(EVENT_ID) is False


@pytest.mark.parametrize(
    ("conversation_id", "event", "code"),
    [
        ("", _event(), "tool_event_identity_invalid"),
        ("chat-2", _event(), "tool_operation_not_active"),
        ("chat-1", _event(status="completed"), "tool_operation_not_active"),
        ("chat-1", None, "tool_event_not_found"),
    ],
)
def test_cancel_rejects_invalid_or_nonrunning_durable_events(
    conversation_id, event, code
):
    control, _state, _database = _control(event)
    with pytest.raises(ActionAuthorizationError) as error:
        control.cancel_plugin_action(conversation_id, EVENT_ID)
    assert error.value.code == code


def test_cancel_requires_exact_live_operation_metadata():
    control, state, _database = _control(_event())
    state.active_operations[EVENT_ID] = {
        **_event(),
        "tool_call_id": "different",
        "cancel": lambda: None,
    }
    with pytest.raises(ActionAuthorizationError) as error:
        control.cancel_plugin_action("chat-1", EVENT_ID)
    assert error.value.code == "tool_operation_not_active"


def test_cancel_failure_releases_pending_marker():
    control, state, _database = _control(_event())

    def fail():
        raise RuntimeError("cancel channel unavailable")

    state.active_operations[EVENT_ID] = {**_event(), "cancel": fail}
    with pytest.raises(ActionAuthorizationError) as error:
        control.cancel_plugin_action("chat-1", EVENT_ID)
    assert error.value.code == "tool_cancel_failed"
    assert EVENT_ID not in state.cancel_requested


def test_cancel_is_blocked_while_cancel_or_force_quit_is_pending():
    control, state, _database = _control(_event())
    calls = []
    state.active_operations[EVENT_ID] = {
        **_event(),
        "cancel": lambda: calls.append("cancel"),
    }
    state.cancel_requested.add(EVENT_ID)
    with pytest.raises(ActionAuthorizationError) as error:
        control.cancel_plugin_action("chat-1", EVENT_ID)
    assert error.value.code == "tool_cancel_already_requested"

    state.cancel_requested.clear()
    state.force_quit_requested.add(EVENT_ID)
    with pytest.raises(ActionAuthorizationError) as error:
        control.cancel_plugin_action("chat-1", EVENT_ID)
    assert error.value.code == "tool_operation_force_quit_pending"
    assert calls == []


def test_operation_control_reads_session_local_events_without_database():
    event = {
        "id": EVENT_ID,
        "conversation_id": "cli-session-1",
        "plugin_id": "sample.plugin",
        "component_id": "tool",
        "action_id": "read",
        "request_id": None,
        "tool_call_id": "call-1",
        "status": "running",
    }
    control = ToolboxToolOperationControl(
        event_reader=lambda event_id: event if event_id == EVENT_ID else None,
        state=ToolboxToolOperationState(),
    )

    assert control.read_tool_event(EVENT_ID) == event
