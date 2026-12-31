from __future__ import annotations

from types import SimpleNamespace

import pytest

from vramd.plugins.action_authorization import ActionAuthorizationError
from vramd.plugins.toolbox_tool_dispatch import ToolboxToolDispatchService
from vramd.plugins.toolbox_tool_operation_state import ToolboxToolOperationState


class _PluginRuntime:
    def __init__(self, state):
        self.state = state
        self.calls = []

    def invoke_action(self, plugin_id, component_id, action_id, arguments, **kwargs):
        operation_id = kwargs.get("operation_id")
        if operation_id:
            active = self.state.active_operations[operation_id]
            assert active["plugin_id"] == plugin_id
            assert active["component_id"] == component_id
            assert active["action_id"] == action_id
            kwargs["on_started"]()
        self.calls.append((plugin_id, component_id, action_id, arguments, kwargs))
        return {"ok": True, "result": "done"}

    def cancel_action(self, plugin_id, operation_id):
        return None

    def force_quit(self, plugin_id, operation_id):
        return None


def _dispatcher(*, manifest=None, publisher=None):
    state = ToolboxToolOperationState()
    runtime = _PluginRuntime(state)
    context = SimpleNamespace(
        runtime_graph=SimpleNamespace(plugin_runtime_service=runtime),
        tool_operation_state=state,
        plugin_config_store=SimpleNamespace(get_config=lambda _plugin_id: {}),
        resolve_installed_plugin_manifest=lambda _plugin_id: manifest or {
            "components": [{
                "id": "sample-tool",
                "type": "tool",
                "actions": [{"id": "run"}],
            }]
        },
    )
    return ToolboxToolDispatchService(
        context=context, activity_publisher=publisher
    ), context, runtime


def test_native_dispatch_registers_operation_and_publishes_started_activity():
    published = []
    service, context, runtime = _dispatcher(publisher=lambda **event: published.append(event))

    result = service.dispatch(
        "sample.plugin", "sample-tool", "run", {"value": 1},
        conversation_id="chat-1", operation_id="a" * 32,
        request_id=17, tool_call_id="call-17", tool_name="sample.run",
    )

    assert result == {"ok": True, "result": "done"}
    assert len(runtime.calls) == 1
    assert runtime.calls[0][4]["operation_id"] == "a" * 32
    assert published == [{
        "request_id": 17,
        "tool_call_id": "call-17",
        "tool_name": "sample.run",
        "plugin_id": "sample.plugin",
        "component_id": "sample-tool",
        "action_id": "run",
        "arguments": {"value": 1},
        "tool_event_id": "a" * 32,
    }]
    assert context.tool_operation_state.active_operations == {}


def test_dispatch_rejects_an_action_missing_from_the_installed_manifest():
    service, context, runtime = _dispatcher(manifest={"components": [{
        "id": "sample-tool", "type": "tool", "actions": []
    }]})

    with pytest.raises(ActionAuthorizationError) as error:
        service.dispatch("sample.plugin", "sample-tool", "run", {})

    assert error.value.code == "unknown_plugin_action"
    assert runtime.calls == []
    assert context.tool_operation_state.active_operations == {}


def test_dispatch_fails_closed_when_force_shutdown_barrier_is_active():
    service, context, runtime = _dispatcher()
    from vramd.plugins.components import ComponentRef

    context.tool_operation_state.force_shutdown_components.add(
        ComponentRef("sample.plugin", "sample-tool")
    )
    with pytest.raises(ActionAuthorizationError) as error:
        service.dispatch(
            "sample.plugin", "sample-tool", "run", {},
            conversation_id="chat-1", operation_id="b" * 32,
        )

    assert error.value.code == "component_force_shutdown_in_progress"
    assert runtime.calls == []
    assert context.tool_operation_state.active_operations == {}
