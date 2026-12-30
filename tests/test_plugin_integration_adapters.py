from __future__ import annotations

import pytest

from vramd.plugins.integration_adapters import (
    IntegrationAdapterError,
    IntegrationAdapterRegistry,
    MCPStdioIntegrationAdapter,
)


class RecordingAdapter:
    def __init__(self):
        self.calls = []

    def invoke(self, **kwargs):
        self.calls.append(kwargs)
        return {"ok": True}


def test_registry_exposes_generic_adapter_choices_without_fake_handlers():
    registry = IntegrationAdapterRegistry()

    assert registry.registered_types == ("builtin", "http.api", "mcp.stdio")
    assert registry.resolve("builtin").adapter is None
    assert registry.resolve("builtin").execution_mode == "application"
    assert registry.resolve("http.api").adapter is None
    assert registry.resolve("http.api").execution_mode == "application"
    assert registry.resolve("mcp.stdio").adapter is None
    assert registry.resolve("mcp.stdio").execution_mode == "managed_process"

    with pytest.raises(IntegrationAdapterError, match="no executable handler"):
        registry.invoke(
            "http.api",
            plugin_id="provider.plugin",
            component_id="api",
            operation="request",
            arguments={},
            instance_ref=None,
            config={},
            config_fingerprint="0" * 64,
        )


def test_registry_dispatches_only_through_registered_adapter_handler():
    registry = IntegrationAdapterRegistry()
    adapter = RecordingAdapter()
    registry.register("builtin", adapter, replace=True)

    result = registry.invoke(
        "builtin",
        plugin_id="provider.plugin",
        component_id="native",
        operation="lookup",
        arguments={"query": "test"},
        instance_ref=None,
        config={"enabled": True},
        config_fingerprint="1" * 64,
    )

    assert result == {"ok": True}
    assert adapter.calls == [{
        "plugin_id": "provider.plugin",
        "component_id": "native",
        "operation": "lookup",
        "arguments": {"query": "test"},
        "instance_ref": None,
        "config": {"enabled": True},
        "config_fingerprint": "1" * 64,
        "operation_id": None,
    }]


def test_registry_rejects_duplicate_and_unknown_adapter_types():
    registry = IntegrationAdapterRegistry()

    with pytest.raises(IntegrationAdapterError, match="already registered"):
        registry.register("builtin")

    with pytest.raises(IntegrationAdapterError, match="not registered"):
        registry.resolve("unknown.adapter")


def test_mcp_adapter_preserves_existing_connection_manager_contract():
    class FakeConnections:
        def __init__(self):
            self.calls = []

        def call_tool(self, *args, **kwargs):
            self.calls.append((args, kwargs))
            return {"content": [{"type": "text", "text": "ok"}]}

    connections = FakeConnections()
    adapter = MCPStdioIntegrationAdapter(connections)
    registry = IntegrationAdapterRegistry(mcp_adapter=adapter)
    assert registry.resolve("mcp.stdio").execution_mode == "managed_process"
    result = registry.invoke(
        "mcp.stdio",
        plugin_id="provider.plugin",
        component_id="mcp",
        operation="search",
        arguments={"query": "test"},
        instance_ref=None,
        config={"endpoint": "http://127.0.0.1"},
        config_fingerprint="2" * 64,
        operation_id="c" * 32,
    )

    assert result == {"content": [{"type": "text", "text": "ok"}]}
    assert connections.calls == [(
        ("provider.plugin", "mcp", "search", {"query": "test"}),
        {
            "instance_ref": None,
            "config": {"endpoint": "http://127.0.0.1"},
            "config_fingerprint": "2" * 64,
            "operation_id": "c" * 32,
        },
    )]
