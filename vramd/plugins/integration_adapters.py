"""Application-owned Integration adapter contract and registry.

Adapter selection is independent of Integration capability identity. The
registry can describe adapter types before an executable handler exists; an
unbound registration is discoverable/configurable but cannot execute actions.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

from .integrations import IntegrationInstanceRef


class IntegrationAdapterError(RuntimeError):
    """An Integration adapter is unknown, unbound, or failed its contract."""


class IntegrationAdapter(Protocol):
    """Protocol-neutral boundary for one authorized Integration operation."""

    def invoke(
        self,
        *,
        plugin_id: str,
        component_id: str,
        operation: str,
        arguments: dict[str, Any],
        instance_ref: IntegrationInstanceRef | None,
        config: dict[str, Any],
        config_fingerprint: str,
        operation_id: str | None = None,
        on_operation_started: Any = None,
    ) -> dict[str, Any]:
        """Invoke one application-authorized operation."""


@dataclass(frozen=True, slots=True)
class IntegrationAdapterRegistration:
    adapter_type: str
    adapter: IntegrationAdapter | None
    execution_mode: str


class IntegrationAdapterRegistry:
    """Resolve manifest-declared adapter types to application-owned handlers.

    Built-in and direct HTTP/API are registered as supported adapter choices,
    but intentionally have no generic executor yet. MCP STDIO is connected to
    its existing implementation by application wiring.
    """

    def __init__(self, *, mcp_adapter: IntegrationAdapter | None = None) -> None:
        self._registrations: dict[str, IntegrationAdapterRegistration] = {}
        self.register("builtin", execution_mode="application")
        self.register("http.api", execution_mode="application")
        self.register("mcp.stdio", mcp_adapter, execution_mode="managed_process")

    @property
    def registered_types(self) -> tuple[str, ...]:
        return tuple(sorted(self._registrations))

    def register(
        self,
        adapter_type: str,
        adapter: IntegrationAdapter | None = None,
        *,
        execution_mode: str = "application",
        replace: bool = False,
    ) -> None:
        if (
            not isinstance(adapter_type, str)
            or not adapter_type
            or len(adapter_type) > 64
            or not adapter_type[0].islower()
            or any(not (char.islower() or char.isdigit() or char in "._-") for char in adapter_type)
        ):
            raise IntegrationAdapterError("Integration adapter type is invalid.")
        if execution_mode not in {"application", "managed_process"}:
            raise IntegrationAdapterError(
                "Integration adapter execution_mode must be 'application' or 'managed_process'."
            )
        if adapter is not None and not callable(getattr(adapter, "invoke", None)):
            raise IntegrationAdapterError("Integration adapter must implement invoke().")
        if adapter_type in self._registrations and not replace:
            raise IntegrationAdapterError(f"Integration adapter type {adapter_type!r} is already registered.")
        self._registrations[adapter_type] = IntegrationAdapterRegistration(
            adapter_type, adapter, execution_mode
        )

    def resolve(self, adapter_type: str) -> IntegrationAdapterRegistration:
        if not isinstance(adapter_type, str) or not adapter_type:
            raise IntegrationAdapterError("Integration adapter type is missing.")
        registration = self._registrations.get(adapter_type)
        if registration is None:
            raise IntegrationAdapterError(f"Integration adapter type {adapter_type!r} is not registered.")
        return registration

    def invoke(
        self,
        adapter_type: str,
        *,
        plugin_id: str,
        component_id: str,
        operation: str,
        arguments: dict[str, Any],
        instance_ref: IntegrationInstanceRef | None,
        config: dict[str, Any],
        config_fingerprint: str,
        operation_id: str | None = None,
        on_operation_started: Any = None,
    ) -> dict[str, Any]:
        registration = self.resolve(adapter_type)
        if registration.adapter is None:
            raise IntegrationAdapterError(
                f"Integration adapter {adapter_type!r} is registered but has no executable handler."
            )
        invoke_kwargs = {
            "plugin_id": plugin_id,
            "component_id": component_id,
            "operation": operation,
            "arguments": arguments,
            "instance_ref": instance_ref,
            "config": config,
            "config_fingerprint": config_fingerprint,
        }
        if operation_id is not None:
            invoke_kwargs["operation_id"] = operation_id
        if on_operation_started is not None:
            invoke_kwargs["on_operation_started"] = on_operation_started
        result = registration.adapter.invoke(**invoke_kwargs)
        if not isinstance(result, dict):
            raise IntegrationAdapterError("Integration adapter returned an invalid result.")
        return result


class MCPStdioIntegrationAdapter:
    """Protocol-neutral wrapper around the existing MCP STDIO connection manager."""

    def __init__(self, connections: Any) -> None:
        if not callable(getattr(connections, "call_tool", None)):
            raise TypeError("MCP Integration connections must provide call_tool().")
        self._connections = connections

    def invoke(
        self,
        *,
        plugin_id: str,
        component_id: str,
        operation: str,
        arguments: dict[str, Any],
        instance_ref: IntegrationInstanceRef | None,
        config: dict[str, Any],
        config_fingerprint: str,
        operation_id: str | None = None,
        on_operation_started: Any = None,
    ) -> dict[str, Any]:
        connection_kwargs = {
            "instance_ref": instance_ref,
            "config": config,
            "config_fingerprint": config_fingerprint,
        }
        if operation_id is not None:
            connection_kwargs["operation_id"] = operation_id
        if operation_id is not None and on_operation_started is not None:
            connection_kwargs["on_started"] = on_operation_started
        return self._connections.call_tool(
            plugin_id, component_id, operation, arguments, **connection_kwargs
        )


__all__ = [
    "IntegrationAdapter",
    "IntegrationAdapterError",
    "IntegrationAdapterRegistration",
    "IntegrationAdapterRegistry",
    "MCPStdioIntegrationAdapter",
]
