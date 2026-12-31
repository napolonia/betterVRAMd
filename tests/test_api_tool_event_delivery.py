from types import SimpleNamespace

from vramd.api.server import BetterVRAMdAPI


def test_native_worker_owner_invocation_bridges_durable_event_snapshots_to_host_activity():
    published = []
    calls = []

    class Activity:
        def publish_event(self, event):
            published.append(dict(event))

    class Delivery:
        def invoke(
            self, plugin_id, component_id, action_id, arguments, conversation_id,
            *, request_id, tool_call_id, tool_name, on_event,
        ):
            calls.append((
                plugin_id, component_id, action_id, arguments, conversation_id,
                request_id, tool_call_id, tool_name,
            ))
            snapshot = {
                "id": "a" * 32,
                "request_id": request_id,
                "tool_call_id": tool_call_id,
                "status": "running",
            }
            on_event(snapshot)
            return {"ok": True, "result": {"text": "done"}, "tool_event_id": "a" * 32}

    api = object.__new__(BetterVRAMdAPI)
    api._tool_event_delivery_service = Delivery()
    api._toolbox_context = SimpleNamespace(tool_activity=Activity())

    result = api._invoke_owner_tool_action(
        "sample.plugin",
        "search",
        "run",
        {"query": "hello"},
        "chat-1",
        request_id=41,
        tool_call_id="call-1",
        tool_name="lookup",
    )

    assert result == {
        "ok": True,
        "result": {"text": "done"},
        "tool_event_id": "a" * 32,
    }
    assert calls == [(
        "sample.plugin", "search", "run", {"query": "hello"}, "chat-1",
        41, "call-1", "lookup",
    )]
    assert published == [{
        "id": "a" * 32,
        "request_id": 41,
        "tool_call_id": "call-1",
        "status": "running",
    }]
