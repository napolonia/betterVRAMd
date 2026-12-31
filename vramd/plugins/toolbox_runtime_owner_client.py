"""Typed client adapter for the persistent Toolbox Runtime Owner.

The generic RuntimeOwnerClient owns framing and authentication. This adapter
keeps application-level operation names and payload shapes out of API/CLI
presentation code and provides the narrow runtime contract needed by hosts.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .runtime_owner import RuntimeOwnerClient


class ToolboxRuntimeOwnerClient:
    """Expose the owner-managed Toolbox runtime through typed local methods."""

    def __init__(
        self,
        state_path: str | Path,
        *,
        timeout: float = 2.0,
        client: Any | None = None,
    ) -> None:
        self._client = client or RuntimeOwnerClient(state_path, timeout=timeout)

    def ping(self) -> dict[str, Any]:
        return self._client.call("owner.ping")

    def runtime_snapshot(self) -> dict[str, Any]:
        result = self._client.call("toolbox.runtime.snapshot")
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid runtime snapshot.")
        return result

    def start_auto_start_tools(self) -> dict[str, Any]:
        return self._client.call("toolbox.runtime.auto-start")

    def start_plugin_components(
        self,
        plugin_id: str,
        *,
        tool_component_ids: list[str] | None = None,
        conversation_id: str | None = None,
        integration_selections: list[Mapping[str, str]] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"plugin_id": plugin_id}
        if tool_component_ids is not None:
            payload["tool_component_ids"] = list(tool_component_ids)
        if conversation_id is not None:
            payload["conversation_id"] = conversation_id
        if integration_selections is not None:
            payload["integration_selections"] = [
                dict(selection) for selection in integration_selections
            ]
        return self._client.call("toolbox.runtime.start", payload)

    def stop_plugin_components(self, plugin_id: str) -> dict[str, Any]:
        return self._client.call(
            "toolbox.runtime.stop", {"plugin_id": plugin_id}
        )

    def force_shutdown_plugin_components(self, plugin_id: str) -> dict[str, Any]:
        return self._client.call(
            "toolbox.runtime.force-shutdown", {"plugin_id": plugin_id}
        )


__all__ = ["ToolboxRuntimeOwnerClient"]
