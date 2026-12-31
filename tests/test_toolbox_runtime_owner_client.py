from __future__ import annotations

from vramd.plugins.toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient


class _Client:
    def __init__(self):
        self.calls = []

    def call(self, operation, payload=None):
        self.calls.append((operation, payload))
        if operation == "toolbox.runtime.snapshot":
            return {"plugins": {}}
        return {"ok": True}


def test_typed_owner_client_maps_runtime_operations_to_allowlisted_rpc():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    assert client.runtime_snapshot() == {"plugins": {}}
    assert client.start_auto_start_tools() == {"ok": True}
    assert client.start_plugin_components(
        "sample.plugin",
        tool_component_ids=["tool-a"],
        conversation_id="chat-1",
        integration_selections=[{
            "tool_plugin_id": "sample.plugin",
            "tool_component_id": "tool-a",
            "integration_plugin_id": "sample.plugin",
            "integration_component_id": "integration-a",
            "instance_id": "primary",
        }],
    ) == {"ok": True}
    assert client.stop_plugin_components("sample.plugin") == {"ok": True}
    assert client.force_shutdown_plugin_components("sample.plugin") == {"ok": True}

    assert transport.calls == [
        ("toolbox.runtime.snapshot", None),
        ("toolbox.runtime.auto-start", None),
        ("toolbox.runtime.start", {
            "plugin_id": "sample.plugin",
            "tool_component_ids": ["tool-a"],
            "conversation_id": "chat-1",
            "integration_selections": [{
                "tool_plugin_id": "sample.plugin",
                "tool_component_id": "tool-a",
                "integration_plugin_id": "sample.plugin",
                "integration_component_id": "integration-a",
                "instance_id": "primary",
            }],
        }),
        ("toolbox.runtime.stop", {"plugin_id": "sample.plugin"}),
        ("toolbox.runtime.force-shutdown", {"plugin_id": "sample.plugin"}),
    ]


def test_typed_owner_client_omits_optional_start_fields():
    transport = _Client()
    client = ToolboxRuntimeOwnerClient("installation_manager.json", client=transport)

    client.start_plugin_components("sample.plugin")

    assert transport.calls == [
        ("toolbox.runtime.start", {"plugin_id": "sample.plugin"})
    ]


def test_typed_owner_client_rejects_non_object_snapshot():
    class InvalidClient:
        def call(self, _operation, _payload=None):
            return []

    client = ToolboxRuntimeOwnerClient(
        "installation_manager.json", client=InvalidClient()
    )
    import pytest
    with pytest.raises(RuntimeError, match="invalid runtime snapshot"):
        client.runtime_snapshot()
