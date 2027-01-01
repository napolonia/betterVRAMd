"""Application-owned MCP Integration connections.

A connection owns the Integration subprocess protocol session. Process creation
and reaping remain delegated to the API's existing managed-process lifecycle.
"""
from __future__ import annotations

import hashlib
import json
import threading
from typing import Any, Callable

from .integration_process import IntegrationProcess
from .mcp_stdio import MCPStdioClient, MCPStdioError, MCPRequestCancelledError
from .config_schema import ConfigSchemaError, validate_integration_config
from .components import ComponentRef
from .integrations import IntegrationInstanceRef, IntegrationInUseError, IntegrationUsageTracker


class IntegrationConnectionError(RuntimeError):
    """An Integration could not be connected or invoked."""

    def __init__(self, message: str, *, code: str = "integration_invocation_failed") -> None:
        super().__init__(message)
        self.code = code


class IntegrationConnection:
    """One initialized MCP session backed by one managed Integration process."""

    def __init__(
        self,
        process: IntegrationProcess,
        *,
        stop_process: Callable[[], None],
        force_quit_process: Callable[[], None] | None = None,
    ) -> None:
        if not isinstance(process, IntegrationProcess):
            raise TypeError("process must be an IntegrationProcess")
        if not callable(stop_process):
            raise TypeError("stop_process must be callable")
        self.process = process
        self.client = MCPStdioClient(process)
        self._stop_process = stop_process
        if force_quit_process is not None and not callable(force_quit_process):
            raise TypeError("force_quit_process must be callable")
        self._force_quit_process = force_quit_process
        self._lock = threading.RLock()
        self._call_lock = threading.Lock()
        self._active_operation_id: str | None = None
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

    def call_tool(
        self, name: str, arguments: dict[str, Any], *, operation_id: str | None = None,
        on_started: Any = None,
    ) -> dict[str, Any]:
        with self._call_lock:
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
                if operation_id is not None:
                    if (
                        not isinstance(operation_id, str)
                        or len(operation_id) != 32
                        or any(char not in "0123456789abcdef" for char in operation_id)
                    ):
                        raise IntegrationConnectionError("Tool operation identity is invalid.")
                    if self._active_operation_id is not None:
                        raise IntegrationConnectionError("Another Tool operation is already active on this Integration.")
                    self._active_operation_id = operation_id
            try:
                if operation_id is None:
                    return self.client.call_tool(name, arguments)
                return self.client.call_tool(
                    name, arguments, operation_id=operation_id, on_started=on_started
                )
            except MCPRequestCancelledError as exc:
                raise IntegrationConnectionError(
                    "The Integration Tool operation was cancelled by the MCP server.",
                    code="tool_operation_cancelled",
                ) from exc
            except MCPStdioError as exc:
                detail = str(exc).strip() or "The MCP server returned no error detail."
                raise IntegrationConnectionError(
                    f"Integration MCP tool invocation failed: {detail[:1000]}"
                ) from exc
            finally:
                if operation_id is not None:
                    with self._lock:
                        if self._active_operation_id == operation_id:
                            self._active_operation_id = None

    def cancel_tool(self, operation_id: str) -> int:
        with self._lock:
            if self._active_operation_id != operation_id:
                raise IntegrationConnectionError("The requested Tool operation is no longer active.")
        try:
            return self.client.cancel_request(operation_id)
        except MCPStdioError as exc:
            raise IntegrationConnectionError(str(exc)) from exc

    def force_quit_tool(self, operation_id: str) -> int:
        """Force-quit only the managed process hosting this active Tool operation."""
        with self._lock:
            if self._active_operation_id != operation_id:
                raise IntegrationConnectionError("The requested Tool operation is no longer active.")
            if self.process.poll() is not None:
                raise IntegrationConnectionError(
                    "The Integration process had already exited before Force Quit.",
                    code="tool_operation_not_active",
                )
            force_quit = self._force_quit_process
        if force_quit is None:
            raise IntegrationConnectionError(
                "Operation-specific Integration Force Quit is unavailable."
            )
        force_quit()
        exit_code = self.process.poll()
        if exit_code is None:
            raise IntegrationConnectionError(
                "Integration process cleanup remains uncertain.",
                code="integration_force_quit_failed",
            )
        self.client.mark_process_terminated()
        with self._lock:
            self._closed = True
        return exit_code

    def _require_open(self) -> None:
        if self._closed or self.process.poll() is not None:
            raise IntegrationConnectionError("Integration connection is not running.")

    def close(self) -> None:
        # Preserve the existing Stop contract: component shutdown waits for an
        # in-flight action. Operation cancellation deliberately bypasses this
        # lock through cancel_tool().
        with self._call_lock:
            with self._lock:
                if self._closed:
                    return
                self._closed = True
                try:
                    self.client.close()
                finally:
                    self._stop_process()


class IntegrationConnectionManager:
    """Lazily connect and reuse one MCP session per immutable process identity."""

    def __init__(
        self,
        *,
        start_process: Callable[[str, str, IntegrationInstanceRef | None, dict[str, Any], str], IntegrationProcess],
        stop_process: Callable[[str, str, IntegrationInstanceRef | None, str], None],
        usage_tracker: IntegrationUsageTracker | None = None,
        force_quit_process: Callable[[str, str, IntegrationInstanceRef | None, str], None] | None = None,
    ) -> None:
        if not callable(start_process) or not callable(stop_process):
            raise TypeError("Integration process lifecycle callbacks are required.")
        self._start_process = start_process
        self._stop_process = stop_process
        if force_quit_process is not None and not callable(force_quit_process):
            raise TypeError("force_quit_process must be callable")
        self._force_quit_process = force_quit_process
        if usage_tracker is not None and not isinstance(usage_tracker, IntegrationUsageTracker):
            raise TypeError("usage_tracker must be an IntegrationUsageTracker")
        self._usage_tracker = usage_tracker
        self._connections: dict[tuple[str, str, str | None, str], IntegrationConnection] = {}
        self._active_operations: dict[str, IntegrationConnection] = {}
        self._active_operations_lock = threading.RLock()
        self._lock = threading.RLock()

    @staticmethod
    def _identity(plugin_id, component_id, instance_ref, config, config_fingerprint):
        if not isinstance(plugin_id, str) or not plugin_id or not isinstance(component_id, str) or not component_id:
            raise IntegrationConnectionError("Integration component identity is invalid.")
        if instance_ref is not None and (
            not isinstance(instance_ref, IntegrationInstanceRef)
            or instance_ref.component != ComponentRef(plugin_id, component_id)
        ):
            raise IntegrationConnectionError("Integration instance reference does not match the connection component.")
        if not isinstance(config, dict):
            raise IntegrationConnectionError("Effective Integration configuration must be an object.")
        try:
            canonical = json.dumps(
                config, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
            ).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise IntegrationConnectionError("Effective Integration configuration is not canonical JSON.") from exc
        computed = hashlib.sha256(canonical).hexdigest()
        if config_fingerprint is not None and config_fingerprint != computed:
            raise IntegrationConnectionError("Effective Integration configuration fingerprint does not match its values.")
        instance_id = instance_ref.instance_id if instance_ref is not None else None
        return (plugin_id, component_id, instance_id, computed), computed

    def bind_instance(self, plugin_id, component_id, instance_ref) -> None:
        """Validate a selected instance without mutating or evicting other sessions."""
        if (
            not isinstance(instance_ref, IntegrationInstanceRef)
            or instance_ref.component != ComponentRef(plugin_id, component_id)
        ):
            raise IntegrationConnectionError(
                "Integration instance reference does not match the connection component."
            )

    def is_connected(
        self, plugin_id, component_id, *, instance_ref=None, config=None,
        config_fingerprint=None,
    ) -> bool:
        """Return whether this exact immutable Integration identity is connected."""
        if config is not None and not isinstance(config, dict):
            raise IntegrationConnectionError("Effective Integration configuration must be an object.")
        effective_config = {} if config is None else dict(config)
        key, _fingerprint = self._identity(
            plugin_id, component_id, instance_ref, effective_config, config_fingerprint
        )
        with self._lock:
            connection = self._connections.get(key)
            if connection is None:
                return False
            try:
                connection._require_open()
            except IntegrationConnectionError:
                return False
            return True

    def connect(
        self, plugin_id, component_id, *, instance_ref=None, config=None, config_fingerprint=None
    ) -> IntegrationConnection:
        """Connect and initialize one exact Integration identity, reusing a live session."""
        connection, _created = self.connect_with_status(
            plugin_id,
            component_id,
            instance_ref=instance_ref,
            config=config,
            config_fingerprint=config_fingerprint,
        )
        return connection

    def connect_with_status(
        self, plugin_id, component_id, *, instance_ref=None, config=None,
        config_fingerprint=None,
    ) -> tuple[IntegrationConnection, bool]:
        """Connect and report atomically whether this call created the session."""
        if config is not None and not isinstance(config, dict):
            raise IntegrationConnectionError("Effective Integration configuration must be an object.")
        effective_config = {} if config is None else dict(config)
        key, fingerprint = self._identity(
            plugin_id, component_id, instance_ref, effective_config, config_fingerprint
        )
        with self._lock:
            existing = self._connections.get(key)
            if existing is not None:
                try:
                    existing._require_open()
                    return existing, False
                except IntegrationConnectionError:
                    self._connections.pop(key, None)
                    try:
                        existing.close()
                    except Exception:
                        pass
            process = self._start_process(
                plugin_id, component_id, instance_ref, effective_config, fingerprint
            )
            connection_kwargs = {
                "stop_process": lambda: self._stop_process(
                    plugin_id, component_id, instance_ref, fingerprint
                ),
            }
            if self._force_quit_process is not None:
                connection_kwargs["force_quit_process"] = lambda: self._force_quit_process(
                    plugin_id, component_id, instance_ref, fingerprint
                )
            connection = IntegrationConnection(process, **connection_kwargs)
            self._connections[key] = connection
            return connection, True

    def call_tool(
        self, plugin_id, component_id, tool_name, arguments, *,
        instance_ref=None, config=None, config_fingerprint=None, operation_id=None,
        on_started=None,
    ) -> dict[str, Any]:
        connection = self.connect(
            plugin_id, component_id, instance_ref=instance_ref,
            config=config, config_fingerprint=config_fingerprint,
        )
        if operation_id is not None:
            if (
                not isinstance(operation_id, str)
                or len(operation_id) != 32
                or any(char not in "0123456789abcdef" for char in operation_id)
            ):
                raise IntegrationConnectionError("Tool operation identity is invalid.")
            with self._active_operations_lock:
                if operation_id in self._active_operations:
                    raise IntegrationConnectionError("Tool operation identity is already active.")
                self._active_operations[operation_id] = connection
        try:
            call_kwargs = {}
            if operation_id is not None:
                call_kwargs["operation_id"] = operation_id
            if on_started is not None:
                call_kwargs["on_started"] = on_started
            return connection.call_tool(tool_name, arguments, **call_kwargs)
        finally:
            if operation_id is not None:
                with self._active_operations_lock:
                    if self._active_operations.get(operation_id) is connection:
                        self._active_operations.pop(operation_id, None)

    def cancel_tool(self, operation_id: str) -> int:
        with self._active_operations_lock:
            connection = self._active_operations.get(operation_id)
        if connection is None:
            raise IntegrationConnectionError("The requested Tool operation is no longer active.")
        return connection.cancel_tool(operation_id)

    def force_quit_tool(self, operation_id: str) -> int:
        # Do not acquire the connection-map lock here: normal component Stop
        # may be holding it while waiting for the active call lock. Force Quit
        # must remain able to terminate that exact call and release the wait.
        with self._active_operations_lock:
            connection = self._active_operations.get(operation_id)
        if connection is None:
            raise IntegrationConnectionError("The requested Tool operation is no longer active.")
        exit_code = connection.force_quit_tool(operation_id)
        with self._active_operations_lock:
            if self._active_operations.get(operation_id) is connection:
                self._active_operations.pop(operation_id, None)
        with self._lock:
            keys = [key for key, value in self._connections.items() if value is connection]
            for key in keys:
                if self._connections.get(key) is connection:
                    self._connections.pop(key, None)
        return exit_code

    def _stop_key(self, key) -> None:
        plugin_id, component_id, instance_id, fingerprint = key
        connection = self._connections.pop(key, None)
        if connection is not None:
            connection.close()
        else:
            ref = IntegrationInstanceRef(ComponentRef(plugin_id, component_id), instance_id) if instance_id else None
            self._stop_process(plugin_id, component_id, ref, fingerprint)

    def _stop_key_if_unused(self, key) -> None:
        if self._usage_tracker is None or key[2] is None:
            self._stop_key(key)
            return
        ref = IntegrationInstanceRef(ComponentRef(key[0], key[1]), key[2])
        try:
            self._usage_tracker.run_if_unused(ref, lambda: self._stop_key(key))
        except IntegrationInUseError as exc:
            raise IntegrationConnectionError(
                "Integration cannot be stopped while an operation is using its instance.",
                code="integration_in_use",
            ) from exc

    def stop(self, plugin_id, component_id, *, instance_ref=None, config_fingerprint=None) -> None:
        if instance_ref is not None and (
            not isinstance(instance_ref, IntegrationInstanceRef)
            or instance_ref.component != ComponentRef(plugin_id, component_id)
        ):
            raise IntegrationConnectionError(
                "Integration instance reference does not match the connection component."
            )
        with self._lock:
            keys = [
                key for key in self._connections
                if key[0] == plugin_id and key[1] == component_id
                and (instance_ref is None or key[2] == instance_ref.instance_id)
                and (config_fingerprint is None or key[3] == config_fingerprint)
            ]
            errors = []
            for key in keys:
                try:
                    self._stop_key_if_unused(key)
                except Exception as exc:
                    errors.append(exc)
            if errors:
                if len(errors) == 1 and isinstance(errors[0], IntegrationConnectionError):
                    raise errors[0]
                raise IntegrationConnectionError(
                    "One or more matching Integration connections could not be stopped."
                ) from errors[0]

    def stop_plugin(self, plugin_id: str) -> None:
        with self._lock:
            keys = [key for key in self._connections if key[0] == plugin_id]
            errors = []
            for key in keys:
                try:
                    self._stop_key_if_unused(key)
                except Exception as exc:
                    errors.append(exc)
            if errors:
                if all(
                    getattr(error, "code", None) == "integration_in_use"
                    for error in errors
                ):
                    raise IntegrationConnectionError(
                        "One or more Integration connections are leased by active operations.",
                        code="integration_in_use",
                    ) from errors[0]
                if len(errors) == 1 and isinstance(errors[0], IntegrationConnectionError):
                    raise errors[0]
                raise IntegrationConnectionError(
                    "One or more Integration connections could not be stopped.",
                    code="integration_stop_failed",
                ) from errors[0]

    def stop_all(self) -> None:
        with self._lock:
            keys = list(self._connections)
            errors = []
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
