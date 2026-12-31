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



def test_api_toolbox_lifecycle_adapters_delegate_only_to_persistent_owner():
    calls = []

    class Owner:
        def plugin_runtime_snapshot(self):
            calls.append(("snapshot",))
            return {"plugins": [{"plugin_id": "sample.plugin"}]}

        def start_plugin_components(self, plugin_id, **kwargs):
            calls.append(("start", plugin_id, kwargs))
            return {"started": True}

        def stop_plugin_components(self, plugin_id):
            calls.append(("stop", plugin_id))
            return {"stopped": True}

        def force_shutdown_plugin_components(self, plugin_id):
            calls.append(("force-shutdown", plugin_id))
            return {"forced": True}

        def start_auto_start_tools(self):
            calls.append(("auto-start",))
            return {"started": True}

        def uninstall_package(self, plugin_id, *, data_policy):
            calls.append(("uninstall", plugin_id, data_policy))
            return {"plugin_id": plugin_id, "status": "removed"}

        def update_package(self, plugin_id, package_path):
            calls.append(("update", plugin_id, package_path))
            return {"plugin_id": plugin_id, "status": "updated"}

    api = object.__new__(BetterVRAMdAPI)
    api._toolbox_runtime_owner = Owner()

    assert api.plugin_runtime_snapshot() == {
        "plugins": [{"plugin_id": "sample.plugin"}]
    }
    assert api.start_plugin_components(
        "sample.plugin",
        tool_component_ids=["search"],
        conversation_id="chat-1",
        integration_selections=[{
            "tool_plugin_id": "sample.plugin",
            "tool_component_id": "search",
            "integration_plugin_id": "provider.plugin",
            "integration_component_id": "provider",
            "instance_id": "instance-1",
        }],
    ) == {"started": True}
    assert api.stop_plugin_components("sample.plugin") == {"stopped": True}
    assert api.force_shutdown_plugin_components("sample.plugin") == {"forced": True}
    assert api.start_auto_start_tools() is None
    assert api.uninstall_plugin_package(
        "sample.plugin", data_policy="delete"
    ) == {"plugin_id": "sample.plugin", "status": "removed"}
    assert api.update_plugin_package(
        "sample.plugin", "/tmp/package.bvrplugin"
    ) == {"plugin_id": "sample.plugin", "status": "updated"}

    assert calls == [
        ("snapshot",),
        ("start", "sample.plugin", {
            "tool_component_ids": ["search"],
            "conversation_id": "chat-1",
            "integration_selections": [{
                "tool_plugin_id": "sample.plugin",
                "tool_component_id": "search",
                "integration_plugin_id": "provider.plugin",
                "integration_component_id": "provider",
                "instance_id": "instance-1",
            }],
        }),
        ("stop", "sample.plugin"),
        ("force-shutdown", "sample.plugin"),
        ("auto-start",),
        ("uninstall", "sample.plugin", "delete"),
        ("update", "sample.plugin", "/tmp/package.bvrplugin"),
    ]
