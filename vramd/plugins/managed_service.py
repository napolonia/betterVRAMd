"""Application-owned lifecycle for package-managed local Service processes.

A Service is a local runtime dependency, not a model-facing Tool or an
Integration instance. The host owns process startup, loopback readiness,
endpoint publication, shutdown, and reaping. Launch policy and the concrete
sandboxed launcher remain application supplied.
"""
from __future__ import annotations

from collections.abc import Callable
from enum import StrEnum
import socket
import time
from typing import Any
from urllib.error import URLError
from urllib.request import urlopen

from .integration_launch import IntegrationLaunchSpec
from .integration_process import IntegrationProcess
from .sandbox_policy import SandboxPolicy


DEFAULT_SERVICE_STARTUP_TIMEOUT = 90.0
DEFAULT_SERVICE_PROBE_TIMEOUT = 1.0
DEFAULT_SERVICE_POLL_INTERVAL = 0.1
DEFAULT_SERVICE_STOP_TIMEOUT = 5.0


class ManagedServiceError(RuntimeError):
    """Base error for managed Service lifecycle failures."""


class ManagedServiceStartupError(ManagedServiceError):
    """A managed Service failed to start or become ready."""


class ManagedServiceState(StrEnum):
    STOPPED = "stopped"
    STARTING = "starting"
    RUNNING = "running"
    STOPPING = "stopping"
    FAILED = "failed"


class ManagedServiceLauncher:
    """Structural Service-launch contract implemented by the sandbox launcher."""

    def launch_service(
        self, launch_spec: IntegrationLaunchSpec, policy: SandboxPolicy
    ) -> IntegrationProcess:
        raise NotImplementedError


class ManagedServiceHost:
    """Own one local Service process and publish it only after HTTP readiness."""

    def __init__(
        self,
        *,
        launcher: Any,
        launch_spec_factory: Callable[[int], IntegrationLaunchSpec],
        policy: SandboxPolicy,
        readiness_path: str = "/",
        startup_timeout: float = DEFAULT_SERVICE_STARTUP_TIMEOUT,
        probe_timeout: float = DEFAULT_SERVICE_PROBE_TIMEOUT,
        poll_interval: float = DEFAULT_SERVICE_POLL_INTERVAL,
        port_allocator: Callable[[], int] | None = None,
        http_open: Callable[..., Any] = urlopen,
    ) -> None:
        if not callable(getattr(launcher, "launch_service", None)):
            raise TypeError("launcher must provide launch_service(launch_spec, policy)")
        if not callable(launch_spec_factory):
            raise TypeError("launch_spec_factory must be callable")
        if not isinstance(policy, SandboxPolicy):
            raise TypeError("policy must be a SandboxPolicy")
        if (
            not isinstance(readiness_path, str)
            or not readiness_path.startswith("/")
            or "\\x00" in readiness_path
        ):
            raise ValueError("readiness_path must be an absolute URL path")
        for name, value in (
            ("startup_timeout", startup_timeout),
            ("probe_timeout", probe_timeout),
            ("poll_interval", poll_interval),
        ):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f"{name} must be a positive number")
        if not callable(http_open):
            raise TypeError("http_open must be callable")
        self._launcher = launcher
        self._launch_spec_factory = launch_spec_factory
        self._policy = policy
        self._readiness_path = readiness_path
        self._startup_timeout = float(startup_timeout)
        self._probe_timeout = float(probe_timeout)
        self._poll_interval = float(poll_interval)
        self._port_allocator = port_allocator or allocate_loopback_port
        self._http_open = http_open
        self._process: IntegrationProcess | None = None
        self._state = ManagedServiceState.STOPPED
        self._endpoint: str | None = None
        self._failure: str | None = None

    @property
    def state(self) -> ManagedServiceState:
        self.refresh()
        return self._state

    @property
    def endpoint(self) -> str | None:
        self.refresh()
        return self._endpoint if self._state == ManagedServiceState.RUNNING else None

    @property
    def failure(self) -> str | None:
        return self._failure

    @property
    def pid(self) -> int | None:
        return self._process.pid if self._process is not None else None

    def start(self) -> str:
        """Launch the Service and return its loopback endpoint after readiness."""
        if self._state in (ManagedServiceState.STARTING, ManagedServiceState.RUNNING,
                           ManagedServiceState.STOPPING):
            raise ManagedServiceError("Managed Service is already active.")
        self._state = ManagedServiceState.STARTING
        self._failure = None
        self._endpoint = None
        process: IntegrationProcess | None = None
        try:
            port = self._port_allocator()
            if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
                raise ManagedServiceStartupError("Loopback port allocator returned an invalid port.")
            endpoint = f"http://127.0.0.1:{port}"
            launch_spec = self._launch_spec_factory(port)
            if not isinstance(launch_spec, IntegrationLaunchSpec):
                raise ManagedServiceStartupError("Managed Service launch specification is invalid.")
            process = self._launcher.launch_service(launch_spec, self._policy)
            self._process = process
            deadline = time.monotonic() + self._startup_timeout
            readiness_url = endpoint + self._readiness_path
            while True:
                exit_code = process.poll()
                if exit_code is not None:
                    diagnostics = process.diagnostics()
                    detail = f" stderr: {diagnostics}" if diagnostics else ""
                    raise ManagedServiceStartupError(
                        f"Managed Service exited before becoming ready (code {exit_code}).{detail}"
                    )
                try:
                    with self._http_open(readiness_url, timeout=self._probe_timeout) as response:
                        status = getattr(response, "status", None)
                        if status is None:
                            status = response.getcode()
                    if isinstance(status, int) and 200 <= status < 400:
                        self._endpoint = endpoint
                        self._state = ManagedServiceState.RUNNING
                        return endpoint
                except (OSError, TimeoutError, URLError):
                    pass
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise ManagedServiceStartupError(
                        "Managed Service did not become ready before the startup deadline."
                    )
                time.sleep(min(self._poll_interval, remaining))
        except Exception as exc:
            self._failure = str(exc) or type(exc).__name__
            self._state = ManagedServiceState.FAILED
            if process is not None:
                try:
                    self._stop_process(process)
                except Exception as cleanup_error:
                    self._failure += f"; process cleanup failed: {cleanup_error}"
            self._endpoint = None
            if isinstance(exc, ManagedServiceError):
                raise
            raise ManagedServiceStartupError(
                f"Managed Service could not start: {self._failure}"
            ) from exc

    def refresh(self) -> ManagedServiceState:
        """Observe unexpected Service exit without automatically restarting it."""
        process = self._process
        if process is not None and self._state == ManagedServiceState.RUNNING:
            exit_code = process.poll()
            if exit_code is not None:
                diagnostics = process.diagnostics()
                self._failure = (
                    f"Managed Service exited unexpectedly with code {exit_code}."
                    + (f" stderr: {diagnostics}" if diagnostics else "")
                )
                self._close_process(process)
                self._endpoint = None
                self._state = ManagedServiceState.FAILED
        return self._state

    def stop(self) -> None:
        """Stop and reap the Service process, then release its streams."""
        process = self._process
        if process is None:
            self._endpoint = None
            if self._state != ManagedServiceState.FAILED:
                self._state = ManagedServiceState.STOPPED
            return
        self._state = ManagedServiceState.STOPPING
        try:
            if process.poll() is None:
                process.terminate(timeout=DEFAULT_SERVICE_STOP_TIMEOUT)
            self._close_process(process)
            self._endpoint = None
            self._state = ManagedServiceState.STOPPED
        except Exception as exc:
            self._failure = f"Managed Service could not be stopped and reaped: {exc}"
            self._state = ManagedServiceState.FAILED
            raise ManagedServiceError(self._failure) from exc

    def _stop_process(self, process: IntegrationProcess) -> None:
        try:
            if process.poll() is None:
                process.terminate(timeout=DEFAULT_SERVICE_STOP_TIMEOUT)
        finally:
            self._close_process(process)

    def _close_process(self, process: IntegrationProcess) -> None:
        if process.poll() is None:
            raise ManagedServiceError("Cannot close a running Service process.")
        process.close()
        if self._process is process:
            self._process = None


def allocate_loopback_port() -> int:
    """Ask the OS for an available ephemeral loopback TCP port."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        listener.bind(("127.0.0.1", 0))
        return int(listener.getsockname()[1])


__all__ = [
    "DEFAULT_SERVICE_POLL_INTERVAL",
    "DEFAULT_SERVICE_PROBE_TIMEOUT",
    "DEFAULT_SERVICE_STARTUP_TIMEOUT",
    "DEFAULT_SERVICE_STOP_TIMEOUT",
    "ManagedServiceError",
    "ManagedServiceHost",
    "ManagedServiceStartupError",
    "ManagedServiceState",
    "allocate_loopback_port",
]
