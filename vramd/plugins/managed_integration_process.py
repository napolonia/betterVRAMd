"""Application-owned lifecycle for package-declared Integration subprocesses.

The Integration process is separate from the plugin Tool host and MCP protocol
client. This host owns only process launch, exit observation, shutdown, and the
release of Service dependencies retained for the process lifetime.
"""
from __future__ import annotations

from enum import StrEnum
from typing import Any, Callable, Mapping

from .integration_launch import IntegrationLaunchSpec
from .integration_process import IntegrationProcess
from .sandbox_policy import SandboxPolicy


class ManagedIntegrationProcessError(RuntimeError):
    """A managed Integration process could not be started or stopped."""


class ManagedIntegrationProcessState(StrEnum):
    STOPPED = "stopped"
    RUNNING = "running"
    FAILED = "failed"


class ManagedIntegrationProcessHost:
    """Own one Integration process and its Service dependency references."""

    def __init__(
        self,
        *,
        launcher: Any,
        launch_spec: IntegrationLaunchSpec,
        policy: SandboxPolicy,
        environment: Mapping[str, str] | None = None,
        credentials: Any = None,
        release_dependencies: Callable[[], None] | None = None,
    ) -> None:
        if not callable(getattr(launcher, "launch", None)):
            raise TypeError("launcher must provide launch(launch_spec, policy)")
        if not isinstance(launch_spec, IntegrationLaunchSpec):
            raise TypeError("launch_spec must be an IntegrationLaunchSpec")
        if not isinstance(policy, SandboxPolicy):
            raise TypeError("policy must be a SandboxPolicy")
        values = {} if environment is None else dict(environment)
        if any(
            not isinstance(key, str) or not key or "=" in key or "\x00" in key
            or not isinstance(value, str) or "\x00" in value
            for key, value in values.items()
        ):
            raise ValueError("Integration environment must contain NUL-free string values.")
        if release_dependencies is not None and not callable(release_dependencies):
            raise TypeError("release_dependencies must be callable")
        self._launcher = launcher
        self._launch_spec = launch_spec
        self._policy = policy
        self._environment = values
        self._credentials = credentials
        self._release_dependencies = release_dependencies
        self._dependencies_released = False
        self._process: IntegrationProcess | None = None
        self._state = ManagedIntegrationProcessState.STOPPED
        self._failure: str | None = None

    @property
    def state(self) -> ManagedIntegrationProcessState:
        return self.refresh()

    @property
    def process(self) -> IntegrationProcess | None:
        self.refresh()
        return self._process

    @property
    def failure(self) -> str | None:
        return self._failure

    def start(self) -> IntegrationProcess:
        if self._process is not None or self._state == ManagedIntegrationProcessState.RUNNING:
            raise ManagedIntegrationProcessError("Integration process is already active.")
        self._failure = None
        try:
            if self._credentials is None:
                process = self._launcher.launch(
                    self._launch_spec,
                    self._policy,
                    environment=self._environment,
                )
            else:
                credentials, self._credentials = self._credentials, None
                try:
                    process = self._launcher.launch(
                        self._launch_spec,
                        self._policy,
                        environment=self._environment,
                        credentials=credentials,
                    )
                finally:
                    credentials.close()
            if not isinstance(process, IntegrationProcess):
                raise ManagedIntegrationProcessError(
                    "Integration launcher returned an invalid process handle."
                )
            self._process = process
            exit_code = process.poll()
            if exit_code is not None:
                diagnostics = process.diagnostics()
                detail = f" stderr: {diagnostics}" if diagnostics else ""
                raise ManagedIntegrationProcessError(
                    f"Integration process exited during startup (code {exit_code}).{detail}"
                )
            self._state = ManagedIntegrationProcessState.RUNNING
            return process
        except Exception as exc:
            self._failure = str(exc) or type(exc).__name__
            self._state = ManagedIntegrationProcessState.FAILED
            if self._credentials is not None:
                try:
                    self._credentials.close()
                finally:
                    self._credentials = None
            self._close_exited_process()
            self._release_dependencies()
            if isinstance(exc, ManagedIntegrationProcessError):
                raise
            raise ManagedIntegrationProcessError(
                f"Integration process could not start: {self._failure}"
            ) from exc

    def refresh(self) -> ManagedIntegrationProcessState:
        process = self._process
        if process is not None:
            exit_code = process.poll()
            if exit_code is not None:
                if self._state == ManagedIntegrationProcessState.RUNNING:
                    diagnostics = process.diagnostics()
                    self._failure = (
                        f"Integration process exited unexpectedly with code {exit_code}."
                        + (f" stderr: {diagnostics}" if diagnostics else "")
                    )
                self._state = ManagedIntegrationProcessState.FAILED
                try:
                    self._close_exited_process()
                finally:
                    self._release_dependencies()
        return self._state

    def force_quit(self) -> int | None:
        """Immediately kill and reap this Integration process.

        Service dependencies remain leased until process exit is confirmed.
        This does not stop the Tool, Service, or any other Integration instance.
        """
        process = self._process
        if process is None:
            if self._state != ManagedIntegrationProcessState.FAILED:
                self._state = ManagedIntegrationProcessState.STOPPED
            self._release_dependencies()
            return None
        try:
            if process.poll() is None:
                process.kill()
            exit_code = process.wait(timeout=5.0)
            process.close()
            self._process = None
            self._state = ManagedIntegrationProcessState.STOPPED
            self._failure = None
            return exit_code
        except Exception as exc:
            self._failure = f"Integration process could not be force-quit and reaped: {exc}"
            self._state = ManagedIntegrationProcessState.FAILED
            raise ManagedIntegrationProcessError(self._failure) from exc
        finally:
            # Never release a Service dependency while the Integration child
            # may still be alive, even after a failed force-quit attempt.
            if process.poll() is not None:
                self._release_dependencies()

    def stop(self) -> None:
        process = self._process
        try:
            if process is not None:
                if process.poll() is None:
                    process.terminate(timeout=5.0)
                process.close()
                self._process = None
            if self._state != ManagedIntegrationProcessState.FAILED:
                self._state = ManagedIntegrationProcessState.STOPPED
        except Exception as exc:
            self._failure = f"Integration process could not be stopped and reaped: {exc}"
            self._state = ManagedIntegrationProcessState.FAILED
            raise ManagedIntegrationProcessError(self._failure) from exc
        finally:
            # Never stop a dependency while its Integration child may still
            # be alive. A failed termination keeps the dependency reference.
            if process is None or process.poll() is not None:
                self._release_dependencies()

    def _close_exited_process(self) -> None:
        process = self._process
        if process is None or process.poll() is None:
            return
        try:
            process.close()
        finally:
            self._process = None

    def _release_dependencies(self) -> None:
        if self._dependencies_released:
            return
        self._dependencies_released = True
        callback, self._release_dependencies = self._release_dependencies, None
        if callback is not None:
            callback()


__all__ = [
    "ManagedIntegrationProcessError",
    "ManagedIntegrationProcessHost",
    "ManagedIntegrationProcessState",
]
