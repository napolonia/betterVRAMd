from __future__ import annotations

import threading

import pytest

from vramd.plugins.toolbox_tool_event_delivery import (
    ToolboxToolEventDeliveryError,
    ToolboxToolEventDeliveryService,
)


class _Owner:
    def __init__(self):
        self.events = {}
        self.finish = threading.Event()
        self.started = threading.Event()
        self.received = None

    def invoke_tool_action(
        self, plugin_id, component_id, action_id, arguments, conversation_id,
        *, request_id=None, tool_call_id=None, tool_name=None,
        new_tool_event_id=None,
    ):
        self.received = {
            "plugin_id": plugin_id,
            "component_id": component_id,
            "action_id": action_id,
            "arguments": arguments,
            "conversation_id": conversation_id,
            "request_id": request_id,
            "tool_call_id": tool_call_id,
            "tool_name": tool_name,
            "new_tool_event_id": new_tool_event_id,
        }
        self.events[new_tool_event_id] = {
            "id": new_tool_event_id,
            "conversation_id": conversation_id,
            "status": "pending",
            "updated_at": 1,
        }
        self.events[new_tool_event_id].update(status="running", updated_at=2)
        self.started.set()
        assert self.finish.wait(2)
        self.events[new_tool_event_id].update(status="completed", updated_at=3)
        return {"ok": True, "tool_event_id": new_tool_event_id}

    def get_tool_event(self, event_id):
        return dict(self.events[event_id])


def test_delivery_observes_running_and_terminal_durable_states():
    owner = _Owner()
    service = ToolboxToolEventDeliveryService(owner, poll_interval=0.001)
    seen = []

    def on_event(event):
        seen.append(event)
        if event["status"] == "running":
            owner.finish.set()

    result = service.invoke(
        "sample.plugin", "tool", "read", {"path": "README.md"}, "chat-1",
        request_id=41, tool_call_id="call-1", tool_name="read", on_event=on_event,
    )

    assert owner.started.is_set()
    assert [event["status"] for event in seen] == ["running", "completed"]
    assert result["ok"] is True
    assert result["tool_event_id"] == owner.received["new_tool_event_id"]
    assert owner.received == {
        "plugin_id": "sample.plugin",
        "component_id": "tool",
        "action_id": "read",
        "arguments": {"path": "README.md"},
        "conversation_id": "chat-1",
        "request_id": 41,
        "tool_call_id": "call-1",
        "tool_name": "read",
        "new_tool_event_id": result["tool_event_id"],
    }


def test_delivery_publishes_final_approval_state_even_for_fast_invocation():
    class FastOwner:
        def __init__(self):
            self.event = None

        def invoke_tool_action(self, *args, new_tool_event_id=None, **kwargs):
            self.event = {
                "id": new_tool_event_id,
                "status": "awaiting_approval",
                "updated_at": 2,
            }
            return {
                "ok": False,
                "approval_request": {"request_id": "approval-1"},
                "tool_event_id": new_tool_event_id,
            }

        def get_tool_event(self, event_id):
            return dict(self.event)

    owner = FastOwner()
    seen = []
    result = ToolboxToolEventDeliveryService(owner).invoke(
        "sample.plugin", "tool", "read", {}, "chat-1", on_event=seen.append
    )

    assert [event["status"] for event in seen] == ["awaiting_approval"]
    assert result["approval_request"]["request_id"] == "approval-1"
    assert result["tool_event_id"] == seen[0]["id"]


def test_delivery_tolerates_event_not_found_when_invocation_fails_before_creation():
    class MissingEvent(Exception):
        code = "tool_event_not_found"

    class FailingOwner:
        def invoke_tool_action(self, *args, new_tool_event_id=None, **kwargs):
            return {"ok": False, "error": {"code": "tool_unavailable"}}

        def get_tool_event(self, event_id):
            raise MissingEvent()

    result = ToolboxToolEventDeliveryService(FailingOwner()).invoke(
        "sample.plugin", "tool", "read", {}, "chat-1"
    )
    assert result["ok"] is False
    assert len(result["tool_event_id"]) == 32


def test_delivery_rejects_mismatched_event_snapshot():
    class MismatchedOwner:
        def invoke_tool_action(self, *args, new_tool_event_id=None, **kwargs):
            return {"ok": True, "tool_event_id": new_tool_event_id}

        def get_tool_event(self, event_id):
            return {"id": "0" * 32, "status": "completed"}

    service = ToolboxToolEventDeliveryService(MismatchedOwner())
    with pytest.raises(ToolboxToolEventDeliveryError, match="mismatched"):
        service.invoke("sample.plugin", "tool", "read", {}, "chat-1")


def test_delivery_validates_owner_and_poll_interval():
    with pytest.raises(TypeError, match="invoke_tool_action"):
        ToolboxToolEventDeliveryService(object())
    with pytest.raises(ValueError, match="poll_interval"):
        ToolboxToolEventDeliveryService(_Owner(), poll_interval=3)


def test_delivery_uses_injected_local_database_reader():
    owner = _Owner()

    def unused_owner_reader(_event_id):
        raise AssertionError("local database reader should be used")

    owner.get_tool_event = unused_owner_reader
    seen = []

    def on_event(event):
        seen.append(event["status"])
        if event["status"] == "running":
            owner.finish.set()

    result = ToolboxToolEventDeliveryService(
        owner,
        event_reader=lambda event_id: dict(owner.events[event_id]),
        poll_interval=0.001,
    ).invoke(
        "sample.plugin", "tool", "read", {}, "chat-1", on_event=on_event
    )

    assert result["ok"] is True
    assert seen == ["running", "completed"]
