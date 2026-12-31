from vramd.plugins.toolbox_tool_activity import ToolboxToolActivityService
from vramd.plugins.toolbox_tool_operation_state import ToolboxToolOperationState


def _publish(service, **overrides):
    values = {
        "request_id": 41,
        "tool_call_id": "call-1",
        "tool_name": "lookup",
        "plugin_id": "sample.plugin",
        "component_id": "search",
        "action_id": "run",
        "arguments": {"query": "hello"},
        "tool_event_id": "event-1",
    }
    values.update(overrides)
    service.publish_started(**values)


def test_activity_service_registers_and_publishes_to_exact_live_worker_callback():
    service = ToolboxToolActivityService(state=ToolboxToolOperationState())
    published = []
    service.register(41, "call-1", published.append)

    _publish(service)

    assert published == [{
        "activity_id": "41:call-1",
        "tool_call_id": "call-1",
        "request_id": "41",
        "name": "lookup",
        "plugin_id": "sample.plugin",
        "action_id": "run",
        "arguments": {"query": "hello"},
        "status": "running",
        "tool_event_id": "event-1",
    }]
    service.unregister(41, "call-1")
    assert service.state.activity_callbacks == {}


def test_activity_service_uses_stream_transport_when_no_live_callback_exists():
    service = ToolboxToolActivityService(state=ToolboxToolOperationState())
    events = []
    service.bind_stream_publisher(lambda request_id, event: events.append((request_id, event)))

    _publish(service, request_id="42", tool_call_id=None)

    assert events == [(42, {
        "type": "delta",
        "channel": "tool_activity",
        "token": {
            "activity_id": "42:event-1",
            "tool_call_id": None,
            "request_id": "42",
            "name": "lookup",
            "plugin_id": "sample.plugin",
            "action_id": "run",
            "arguments": {"query": "hello"},
            "status": "running",
            "tool_event_id": "event-1",
        },
    })]


def test_activity_service_does_not_publish_without_request_identity():
    service = ToolboxToolActivityService(state=ToolboxToolOperationState())
    events = []
    service.bind_stream_publisher(lambda *args: events.append(args))

    _publish(service, request_id=None)

    assert events == []


def test_activity_service_enforces_callback_identity_and_capacity():
    state = ToolboxToolOperationState()
    service = ToolboxToolActivityService(state=state)
    callback = lambda _activity: None
    service.register("request", "call", callback)

    try:
        service.register("request", "call", callback)
    except RuntimeError as exc:
        assert "already registered" in str(exc)
    else:
        raise AssertionError("duplicate callback identity was accepted")

    service.unregister("request", "call")
    for index in range(128):
        service.register("request", f"call-{index}", callback)
    try:
        service.register("request", "overflow", callback)
    except RuntimeError as exc:
        assert "Too many" in str(exc)
    else:
        raise AssertionError("activity callback capacity was not enforced")
    assert len(state.activity_callbacks) == 128



def test_activity_service_publishes_bounded_owner_event_snapshot_to_exact_worker():
    service = ToolboxToolActivityService(state=ToolboxToolOperationState())
    published = []
    service.register(41, "call-1", published.append)

    service.publish_event({
        "id": "a" * 32,
        "conversation_id": "chat-1",
        "plugin_id": "sample.plugin",
        "component_id": "search",
        "action_id": "run",
        "request_id": 41,
        "tool_call_id": "call-1",
        "tool_name": "lookup",
        "status": "completed",
        "updated_at": "2026-12-31T12:00:00+00:00",
    })

    assert published == [{
        "activity_id": "41:call-1",
        "tool_call_id": "call-1",
        "request_id": "41",
        "name": "lookup",
        "plugin_id": "sample.plugin",
        "action_id": "run",
        "status": "completed",
        "tool_event_id": "a" * 32,
    }]


def test_activity_service_publishes_owner_snapshot_to_stream_without_live_callback():
    service = ToolboxToolActivityService(state=ToolboxToolOperationState())
    events = []
    service.bind_stream_publisher(lambda request_id, event: events.append((request_id, event)))

    service.publish_event({
        "id": "b" * 32,
        "request_id": "42",
        "tool_call_id": None,
        "component_id": "search",
        "status": "failed",
    })

    assert events == [(42, {
        "type": "delta",
        "channel": "tool_activity",
        "token": {
            "activity_id": f"42:{'b' * 32}",
            "tool_call_id": None,
            "request_id": "42",
            "name": "search",
            "plugin_id": None,
            "action_id": None,
            "status": "failed",
            "tool_event_id": "b" * 32,
        },
    })]
