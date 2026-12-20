"""Application-owned MCP Integration connections.

A connection owns the Integration subprocess protocol session. Process creation
and reaping remain delegated to the API's existing managed-process lifecycle.
"""
from __future__ import annotations

import threading
from typing import Any, Callable

from .integration_process import IntegrationProcess
from .mcp_stdio import MCPStdioClient, MCPStdioError
from .config_schema import ConfigSchemaError, validate_integration_config
from .components import ComponentRef
from .integrations import IntegrationInstanceRef, IntegrationInUseError, IntegrationUsageTracker


class IntegrationConnectionError(RuntimeError):
    """An Integration could not be connected or invoked."""


class IntegrationConnection:
    """One initialized MCP session backed by one managed Integration process."""

    def __init__(
        self,
        process: IntegrationProcess,
        *,
        stop_process: Callable[[], None],
    ) -> None:
        if not isinstance(process, IntegrationProcess):
            raise TypeError("process must be an IntegrationProcess")
        if not callable(stop_process):
            raise TypeError("stop_process must be callable")
        self.process = process
        self.client = MCPStdioClient(process)
        self._stop_process = stop_process
        self._lock = threading.RLock()
        self._tools: dict[str, dict[str, Any]] = {}
        self._closed = False
        try:
            self.server_info = self.client.initialize()
            self.refresh_tools()
        except Exception:
            self.close()
            raise

    @property
    def tools(self) -> tuple[dict[str, Any], ...]:
        with self._lock:
            return tuple(dict(item) for item in self._tools.values())

    def refresh_tools(self) -> tuple[dict[str, Any], ...]:
        with self._lock:
            self._require_open()
            discovered = self.client.list_tools()
            tools: dict[str, dict[str, Any]] = {}
            for item in discovered:
                name = item.get("name")
                if not isinstance(name, str) or not name.strip():
                    raise IntegrationConnectionError(
                        "MCP server declared a tool without a valid name."
                    )
                if name in tools:
                    raise IntegrationConnectionError(
                        f"MCP server declared duplicate tool {name!r}."
                    )
                tools[name] = dict(item)
            self._tools = tools
            return self.tools

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._require_open()
            declaration = self._tools.get(name)
            if declaration is None:
                raise IntegrationConnectionError(
                    f"Integration does not provide MCP tool {name!r}."
                )
            input_schema = declaration.get("inputSchema")
            if isinstance(input_schema, dict):
                try:
                    validate_integration_config(input_schema, arguments)
                except ConfigSchemaError as exc:
                    raise IntegrationConnectionError(
                        f"Arguments do not match the MCP tool {name!r} input schema."
                    ) from exc
            try:
                return self.client.call_tool(name, arguments)
            except MCPStdioError as exc:
                detail = str(exc).strip() or "The MCP server returned no error detail."
                raise IntegrationConnectionError(
                    f"Integration MCP tool invocation failed: {detail[:1000]}"
                ) from exc

    def _require_open(self) -> None:
        if self._closed or self.process.poll() is not None:
            raise IntegrationConnectionError("Integration connection is not running.")

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._closed = True
            try:
                self.client.close()
            finally:
                self._stop_process()


class IntegrationConnectionManager:
    """Lazily connect and reuse one MCP session per Integration component."""

    def __init__(
        self,
        *,
        start_process: Callable[[str, str], IntegrationProcess],
        stop_process: Callable[[str, str], None],
        usage_tracker: IntegrationUsageTracker | None = None,
    ) -> None:
        if not callable(start_process) or not callable(stop_process):
            raise TypeError("Integration process lifecycle callbacks are required.")
        self._start_process = start_process
        self._stop_process = stop_process
        if usage_tracker is not None and not isinstance(usage_tracker, IntegrationUsageTracker):
            raise TypeError("usage_tracker must be an IntegrationUsageTracker")
        self._usage_tracker = usage_tracker
        self._connections: dict[tuple[str, str], IntegrationConnection] = {}
        self._connection_instances: dict[tuple[str, str], IntegrationInstanceRef] = {}
        self._lock = threading.RLock()

    def bind_instance(
        self, plugin_id: str, component_id: str, instance_ref: IntegrationInstanceRef
    ) -> None:
        """Bind the component-scoped connection to the selected single instance."""
        key = (plugin_id, component_id)
        if (
            not isinstance(instance_ref, IntegrationInstanceRef)
            or instance_ref.component != ComponentRef(plugin_id, component_id)
        ):
            raise IntegrationConnectionError(
                "Integration instance reference does not match the connection component."
            )
        with self._lock:
            current_ref = self._connection_instances.get(key)
            if current_ref is None or current_ref == instance_ref:
                self._connection_instances[key] = instance_ref
                return
            if self._usage_tracker is None:
                raise IntegrationConnectionError(
                    "The component-scoped Integration connection is already bound to a different instance."
                )
            try:
                self._usage_tracker.run_if_unused(
                    current_ref, lambda: self._stop_key(key)
                )
            except IntegrationInUseError as exc:
                raise IntegrationConnectionError(
                    "The previous Integration instance is still in use."
                ) from exc
            self._connection_instances[key] = instance_ref

    def connect(
        self,
        plugin_id: str,
        component_id: str,
        *,
        instance_ref: IntegrationInstanceRef | None = None,
    ) -> IntegrationConnection:
        key = (plugin_id, component_id)
        if instance_ref is not None and (
            not isinstance(instance_ref, IntegrationInstanceRef)
            or instance_ref.component != ComponentRef(plugin_id, component_id)
        ):
            raise IntegrationConnectionError("Integration instance reference does not match the connection component.")
        if instance_ref is not None:
            self.bind_instance(plugin_id, component_id, instance_ref)
        with self._lock:
            existing = self._connections.get(key)
            if existing is not None:
                try:
                    existing._require_open()
                    if instance_ref is not None:
                        self._connection_instances[key] = instance_ref
                    return existing
                except IntegrationConnectionError:
                    self._connections.pop(key, None)
                    try:
                        existing.close()
                    except Exception:
                        pass
            process = self._start_process(plugin_id, component_id)
            try:
                connection = IntegrationConnection(
                    process,
                    stop_process=lambda: self._stop_process(plugin_id, component_id),
                )
            except Exception:
                # Connection initialization already closes the managed process.
                raise
            self._connections[key] = connection
            if instance_ref is not None:
                self._connection_instances[key] = instance_ref
            return connection

    def call_tool(
        self,
        plugin_id: str,
        component_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        instance_ref: IntegrationInstanceRef | None = None,
    ) -> dict[str, Any]:
        return self.connect(
            plugin_id, component_id, instance_ref=instance_ref
        ).call_tool(tool_name, arguments)

    def _stop_key(self, key: tuple[str, str]) -> None:
        plugin_id, component_id = key
        connection = self._connections.pop(key, None)
        self._connection_instances.pop(key, None)
        if connection is not None:
            connection.close()
        else:
            self._stop_process(plugin_id, component_id)

    def _stop_key_if_unused(self, key: tuple[str, str]) -> None:
        if self._usage_tracker is None:
            self._stop_key(key)
            return
        ref = self._connection_instances.get(key) or IntegrationInstanceRef(
            ComponentRef(*key), "default"
        )
        try:
            self._usage_tracker.run_if_unused(
                ref,
                lambda: self._stop_key(key),
                retire_on_success=False,
            )
        except IntegrationInUseError as exc:
            raise IntegrationConnectionError(
                "Integration cannot be stopped while an operation is using its instance."
            ) from exc

    def stop(self, plugin_id: str, component_id: str) -> None:
        key = (plugin_id, component_id)
        with self._lock:
            self._stop_key_if_unused(key)

    def stop_plugin(self, plugin_id: str) -> None:
        with self._lock:
            keys = [key for key in self._connections if key[0] == plugin_id]
            errors: list[Exception] = []
            for key in keys:
                try:
                    self._stop_key_if_unused(key)
                except Exception as exc:
                    errors.append(exc)
            if errors:
                raise IntegrationConnectionError(
                    "One or more Integration connections could not be stopped."
                ) from errors[0]

    def stop_all(self) -> None:
        with self._lock:
            keys = list(self._connections)
            errors: list[Exception] = []
            for key in keys:
                try:
                    self._stop_key_if_unused(key)
                except Exception as exc:
                    errors.append(exc)
            if errors:
                raise IntegrationConnectionError(
                    "One or more Integration connections could not be stopped."
                ) from errors[0]


__all__ = [
    "IntegrationConnection",
    "IntegrationConnectionError",
    "IntegrationConnectionManager",
]
