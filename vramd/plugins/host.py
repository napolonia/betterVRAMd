"""Application-owned lifecycle supervision for isolated plugin processes.

This module deliberately contains no OS process launcher. A trusted sandbox
adapter must implement SandboxedPluginLauncher and enforce the application's
sandbox before it creates a child process. There is no unsandboxed fallback.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
from enum import StrEnum
import logging
import re
import threading
from typing import Any, Protocol

from .credential_channel import PrivatePluginCredentialChannel
from .sandbox_policy import SandboxPolicy


logger = logging.getLogger(__name__)


_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
PLUGIN_PROTOCOL_VERSION = "1"
DEFAULT_STARTUP_TIMEOUT = 10.0
DEFAULT_SHUTDOWN_TIMEOUT = 5.0
DEFAULT_FORCE_TIMEOUT = 2.0


class PluginHostError(RuntimeError):
    """Base error for plugin process lifecycle failures."""


class PluginSandboxUnavailableError(PluginHostError):
    """No application-enforced sandbox launcher is configured."""


class PluginStartupError(PluginHostError):
    """A plugin process failed to launch or complete its handshake."""


class PluginShutdownError(PluginHostError):
    """A plugin process could not be stopped within the escalation limits."""


class PluginProcessState(StrEnum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    EXITED = "exited"
    FAILED = "failed"


class PluginProcessConnection(Protocol):
    """Transport adapter for one owned child process.

    Implementations must use the Slice 10 JSON-RPC stdio framing, keep stderr
    separate from protocol stdout, bound all reads/writes, and never expose
    arbitrary process controls to plugin code.
    """

    @property
    def pid(self) -> int: ...

    def request(
        self, method: str, params: dict[str, Any], *, timeout: float | None = None,
        on_started: Any = None,
    ) -> Any:
        """Send one JSON-RPC request and return its result."""
        ...

    def notify(self, method: str, params: dict[str, Any] | None = None) -> None:
        """Send one JSON-RPC notification."""
        ...

    @property
    def active_request_id(self) -> int | str | None:
        """Request ID for the currently outstanding request, if any."""
        ...

    @property
    def process_may_be_alive(self) -> bool:
        """Whether the OS process may still exist, including failed cleanup."""
        return self._process_may_be_alive

    @property
    def credential_channel(self) -> PrivatePluginCredentialChannel | None:
        """Launcher-created process-bound channel, if the sandbox provides one."""
        ...

    def poll(self) -> int | None:
        """Return the process exit code, or None while it is running."""
        ...

    def wait(self, *, timeout: float) -> int:
        """Wait for exit; raise TimeoutError when the deadline expires."""
        ...

    def terminate(self) -> None:
        """Request graceful OS-level process termination."""
        ...

    def kill(self) -> None:
        """Forcefully terminate the process."""
        ...

    def close(self) -> None:
        """Close owned transport streams and reader resources."""
        ...


class SandboxedPluginLauncher(ABC):
    """Trusted application adapter that launches only inside the app sandbox.

    No concrete implementation is provided by this slice. In particular,
    this project does not yet have a production launcher capable of starting
    installed plugin code safely.
    """

    @abstractmethod
    def launch(self, plugin_id: str, policy: SandboxPolicy) -> PluginProcessConnection:
        """Launch only after enforcing the complete application-resolved policy."""
        raise NotImplementedError


class PluginProcessHost:
    """Supervise one plugin's handshake, state, and shutdown escalation."""

    def __init__(
        self,
        plugin_id: str,
        launcher: SandboxedPluginLauncher | None,
        *,
        startup_timeout: float = DEFAULT_STARTUP_TIMEOUT,
        shutdown_timeout: float = DEFAULT_SHUTDOWN_TIMEOUT,
        force_timeout: float = DEFAULT_FORCE_TIMEOUT,
        sandbox_policy: SandboxPolicy | None = None,
    ) -> None:
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise ValueError("plugin_id must be a valid lowercase plugin identifier")
        for name, value in (
            ("startup_timeout", startup_timeout),
            ("shutdown_timeout", shutdown_timeout),
            ("force_timeout", force_timeout),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"{name} must be a positive number")
        if sandbox_policy is not None and not isinstance(sandbox_policy, SandboxPolicy):
            raise ValueError("sandbox_policy must be a resolved SandboxPolicy.")
        self.plugin_id = plugin_id
        self._launcher = launcher
        self.sandbox_policy = sandbox_policy or SandboxPolicy()
        self.startup_timeout = float(startup_timeout)
        self.shutdown_timeout = float(shutdown_timeout)
        self.force_timeout = float(force_timeout)
        self._connection: PluginProcessConnection | None = None
        self._state = PluginProcessState.STOPPED
        self._exit_code: int | None = None
        self._failure: str | None = None
        self._process_may_be_alive = False
        self._action_lock = threading.Lock()
        self._operation_lock = threading.Lock()
        self._active_operation_id: str | None = None

    @property
    def state(self) -> PluginProcessState:
        self.refresh()
        return self._state

    @property
    def pid(self) -> int | None:
        return self._connection.pid if self._connection is not None else None

    @property
    def process_may_be_alive(self) -> bool:
        """Whether the OS process may still exist after launch or failed cleanup."""
        return self._process_may_be_alive

    @property
    def credential_channel(self) -> PrivatePluginCredentialChannel | None:
        """Private launcher-provided endpoint, available only while the host is active."""
        self.refresh()
        if self._connection is None or self._state != PluginProcessState.RUNNING:
            return None
        channel = getattr(self._connection, "credential_channel", None)
        if channel is None:
            return None
        if channel.plugin_id != self.plugin_id or channel.pid != self._connection.pid:
            return None
        return channel

    @property
    def exit_code(self) -> int | None:
        self.refresh()
        return self._exit_code

    @property
    def failure(self) -> str | None:
        return self._failure

    def refresh(self) -> PluginProcessState:
        """Observe unexpected child exit without attempting an automatic restart."""
        if self._connection is not None and self._state == PluginProcessState.RUNNING:
            code = self._connection.poll()
            if code is not None:
                self._exit_code = code
                self._process_may_be_alive = False
                self._state = (
                    PluginProcessState.EXITED if code == 0 else PluginProcessState.FAILED
                )
                if code != 0:
                    diagnostics = self._connection_diagnostics()
                    logger.warning(
                        "Plugin %s exited unexpectedly with code %s; stderr tail: %r",
                        self.plugin_id,
                        code,
                        diagnostics or "<empty>",
                    )
                    self._failure = (
                        f"Plugin exited unexpectedly with code {code}."
                        + (f" stderr: {diagnostics}" if diagnostics else "")
                    )
                self._close_connection()
        return self._state

    def start(self) -> None:
        """Launch through the injected sandbox adapter and negotiate the protocol."""
        if self._state in (PluginProcessState.STARTING, PluginProcessState.RUNNING,
                           PluginProcessState.STOPPING):
            raise PluginHostError(f"Plugin {self.plugin_id} is already active.")
        if self._launcher is None:
            self._state = PluginProcessState.FAILED
            self._failure = "Application sandbox launcher is not configured."
            raise PluginSandboxUnavailableError(self._failure)

        self._state = PluginProcessState.STARTING
        self._failure = None
        self._exit_code = None
        self._process_may_be_alive = False
        connection: PluginProcessConnection | None = None
        try:
            connection = self._launcher.launch(self.plugin_id, self.sandbox_policy)
            self._connection = connection
            self._process_may_be_alive = True
            if connection.poll() is not None:
                self._process_may_be_alive = False
                raise PluginStartupError("Plugin process exited before initialization.")
            result = connection.request(
                "initialize",
                {
                    "protocolVersion": PLUGIN_PROTOCOL_VERSION,
                    "pluginId": self.plugin_id,
                },
                timeout=self.startup_timeout,
            )
            if not isinstance(result, dict):
                raise PluginStartupError("Plugin initialize result must be an object.")
            if result.get("protocolVersion") != PLUGIN_PROTOCOL_VERSION:
                raise PluginStartupError("Plugin protocol version is missing or incompatible.")
            if connection.poll() is not None:
                raise PluginStartupError("Plugin process exited during initialization.")
            connection.notify("initialized", {})
            self._state = PluginProcessState.RUNNING
        except Exception as exc:
            self._failure = str(exc) or type(exc).__name__
            self._state = PluginProcessState.FAILED
            if connection is not None:
                diagnostics = self._connection_diagnostics()
                if diagnostics:
                    logger.warning(
                        "Plugin %s startup failed; stderr tail: %r",
                        self.plugin_id,
                        diagnostics,
                    )
                    self._failure += f" stderr: {diagnostics}"
                self._stop_after_start_failure(connection)
            if isinstance(exc, PluginHostError):
                raise
            raise PluginStartupError(
                f"Plugin {self.plugin_id} failed to initialize: {self._failure}"
            ) from exc

    def call_action(
        self,
        component_id: str,
        action_id: str,
        arguments: dict[str, Any],
        *,
        operation_id: str | None = None,
        on_started: Any = None,
    ) -> Any:
        """Invoke one declared Tool action, correlated to its durable operation."""
        if not isinstance(component_id, str) or not _PLUGIN_ID.fullmatch(component_id):
            raise ValueError("component_id must be a valid identifier.")
        if not isinstance(action_id, str) or not _PLUGIN_ID.fullmatch(action_id):
            raise ValueError("action_id must be a valid identifier.")
        if not isinstance(arguments, dict):
            raise TypeError("action arguments must be an object.")
        if operation_id is not None and (
            not isinstance(operation_id, str)
            or len(operation_id) != 32
            or any(char not in "0123456789abcdef" for char in operation_id)
        ):
            raise ValueError("operation_id must be a durable Tool event ID.")
        with self._action_lock:
            self.refresh()
            if self._state != PluginProcessState.RUNNING or self._connection is None:
                raise PluginHostError("Plugin must be running before an action can be invoked.")
            connection = self._connection
            if connection.poll() is not None:
                self.refresh()
                raise PluginHostError("Plugin process exited before action dispatch.")
            if operation_id is not None:
                with self._operation_lock:
                    if self._active_operation_id is not None:
                        raise PluginHostError("Another Tool operation is already active.")
                    self._active_operation_id = operation_id
            try:
                request_kwargs = {"timeout": None}
                if on_started is not None:
                    request_kwargs["on_started"] = on_started
                response = connection.request(
                    "tools/call",
                    {
                        "componentId": component_id,
                        "actionId": action_id,
                        "arguments": arguments,
                    },
                    **request_kwargs,
                )
                if connection.poll() is not None:
                    self.refresh()
                    raise PluginHostError("Plugin process exited during action invocation.")
                return response
            except Exception as exc:
                if connection.poll() is not None:
                    self.refresh()
                    raise PluginHostError(
                        "Plugin process exited during action invocation."
                    ) from exc
                raise
            finally:
                if operation_id is not None:
                    with self._operation_lock:
                        if self._active_operation_id == operation_id:
                            self._active_operation_id = None

    def cancel_action(self, operation_id: str) -> None:
        """Request cooperative cancellation for the exact active Tool operation."""
        if (
            not isinstance(operation_id, str)
            or len(operation_id) != 32
            or any(char not in "0123456789abcdef" for char in operation_id)
        ):
            raise ValueError("operation_id must be a durable Tool event ID.")
        with self._operation_lock:
            if self._active_operation_id != operation_id:
                raise PluginHostError("The requested Tool operation is no longer active.")
            connection = self._connection
            if connection is None:
                raise PluginHostError("The requested Tool operation has no active process.")
            request_id = getattr(connection, "active_request_id", None)
            if request_id is None:
                raise PluginHostError("The requested Tool operation has no outstanding RPC request.")
            # This notification is written independently of the outstanding
            # request lock, allowing a cooperative plugin to observe it.
            connection.notify("$/cancelRequest", {"id": request_id})

    def force_quit(self, operation_id: str) -> None:
        """Immediately kill and reap the exact active operation's plugin process."""
        if (
            not isinstance(operation_id, str)
            or len(operation_id) != 32
            or any(char not in "0123456789abcdef" for char in operation_id)
        ):
            raise ValueError("operation_id must be a durable Tool event ID.")
        # Keep the operation lock through termination. The action thread cannot
        # clear its active identity until this exact process has been reaped.
        with self._operation_lock:
            if self._active_operation_id != operation_id:
                raise PluginHostError("The requested Tool operation is no longer active.")
            connection = self._connection
            if connection is None:
                raise PluginHostError("The requested Tool operation has no active process.")
            exit_code = connection.poll()
            if exit_code is not None:
                self._exit_code = exit_code
                self._process_may_be_alive = False
                self._state = (
                    PluginProcessState.EXITED if exit_code == 0 else PluginProcessState.FAILED
                )
                raise PluginHostError(
                    "The requested Tool operation's process had already exited."
                )
            self._state = PluginProcessState.STOPPING
            try:
                # kill() also tears down the sandbox resource scope/process tree.
                # Do not send normal protocol shutdown or wait for cooperation.
                connection.kill()
                self._exit_code = connection.wait(timeout=self.force_timeout)
                self._process_may_be_alive = False
                self._state = PluginProcessState.STOPPED
                self._failure = None
                self._close_connection()
            except Exception as exc:
                # A failed tree kill/reap remains uncertain even if the direct
                # child exited: descendants may still exist in the sandbox.
                self._process_may_be_alive = True
                self._state = PluginProcessState.FAILED
                self._failure = f"Plugin process tree could not be force-quit and reaped: {exc}"
                self._close_connection()
                raise PluginShutdownError(self._failure) from exc

    def stop(self) -> None:
        """Request protocol shutdown, then escalate terminate -> kill if needed."""
        connection = self._connection
        if connection is None:
            if self._state not in (PluginProcessState.FAILED, PluginProcessState.EXITED):
                self._state = PluginProcessState.STOPPED
            return
        if connection.poll() is not None:
            self._exit_code = connection.poll()
            self._process_may_be_alive = False
            self._state = (
                PluginProcessState.EXITED if self._exit_code == 0 else PluginProcessState.FAILED
            )
            self._close_connection()
            return

        self._state = PluginProcessState.STOPPING
        shutdown_error: Exception | None = None
        try:
            connection.request("shutdown", {}, timeout=self.shutdown_timeout)
        except Exception as exc:
            shutdown_error = exc

        try:
            self._exit_code = connection.wait(timeout=self.shutdown_timeout)
            self._process_may_be_alive = False
            self._state = PluginProcessState.STOPPED if self._exit_code == 0 else PluginProcessState.FAILED
            self._close_connection()
            if shutdown_error is not None:
                self._failure = f"Plugin exited after shutdown request error: {shutdown_error}"
            return
        except TimeoutError:
            pass
        except Exception as exc:
            shutdown_error = shutdown_error or exc

        try:
            logger.warning(
                "Plugin %s pid %s: sending SIGTERM after graceful shutdown timed out",
                self.plugin_id,
                connection.pid,
            )
            connection.terminate()
            self._exit_code = connection.wait(timeout=self.force_timeout)
            self._process_may_be_alive = False
            self._state = PluginProcessState.STOPPED if self._exit_code == 0 else PluginProcessState.FAILED
            self._close_connection()
            return
        except TimeoutError:
            pass
        except Exception as exc:
            shutdown_error = shutdown_error or exc

        try:
            logger.error(
                "Plugin %s pid %s: sending SIGKILL after SIGTERM did not stop the process",
                self.plugin_id,
                connection.pid,
            )
            connection.kill()
            self._exit_code = connection.wait(timeout=self.force_timeout)
            self._process_may_be_alive = False
            self._state = PluginProcessState.STOPPED if self._exit_code == 0 else PluginProcessState.FAILED
            self._close_connection()
        except Exception as exc:
            self._state = PluginProcessState.FAILED
            self._failure = f"Plugin process could not be reaped: {exc}"
            # Even when the OS process cannot be reaped, release our pipe and
            # transport handles so the host does not leak local resources.
            self._close_connection()
            raise PluginShutdownError(self._failure) from exc

    def _stop_after_start_failure(self, connection: PluginProcessConnection) -> None:
        """Best-effort cleanup after failed startup; never mask startup cause."""
        try:
            exit_code = connection.poll()
            if exit_code is None:
                try:
                    logger.warning(
                        "Plugin %s pid %s: sending SIGTERM during startup-failure cleanup",
                        self.plugin_id,
                        connection.pid,
                    )
                    connection.terminate()
                    exit_code = connection.wait(timeout=self.force_timeout)
                except Exception:
                    logger.error(
                        "Plugin %s pid %s: sending SIGKILL after startup-failure SIGTERM failed",
                        self.plugin_id,
                        connection.pid,
                    )
                    connection.kill()
                    exit_code = connection.wait(timeout=self.force_timeout)
            self._exit_code = exit_code
            self._process_may_be_alive = False
        except Exception:
            self._failure = (self._failure or "startup failed") + "; process cleanup failed"
        finally:
            self._close_connection()

    def _connection_diagnostics(self) -> str:
        """Capture bounded trusted-launch/plugin stderr before transport close."""
        connection = self._connection
        if connection is None:
            return ""
        try:
            value = getattr(connection, "diagnostics", "")
            if callable(value):
                value = value()
            if not isinstance(value, str):
                return ""
            # Keep diagnostics bounded and prevent multiline log injection.
            return value[-4096:].replace("\r", "\\r").replace("\n", "\\n")
        except Exception:
            logger.debug("Could not read diagnostics for plugin %s", self.plugin_id, exc_info=True)
            return ""

    def _close_connection(self) -> None:
        connection, self._connection = self._connection, None
        if connection is not None:
            channel = getattr(connection, "credential_channel", None)
            if channel is not None:
                try:
                    channel.close()
                except Exception:
                    pass
            try:
                connection.close()
            except Exception:
                # Closing streams must not overwrite the lifecycle outcome.
                pass


__all__ = [
    "DEFAULT_FORCE_TIMEOUT",
    "DEFAULT_SHUTDOWN_TIMEOUT",
    "DEFAULT_STARTUP_TIMEOUT",
    "PLUGIN_PROTOCOL_VERSION",
    "PluginHostError",
    "PluginProcessHost",
    "PluginProcessState",
    "PluginSandboxUnavailableError",
    "PluginShutdownError",
    "PluginStartupError",
    "SandboxedPluginLauncher",
]
