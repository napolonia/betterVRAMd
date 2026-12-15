"""Application-owned plugin process runtime and lifecycle service.

The service never launches a plugin without an explicitly configured sandbox
launcher. Its default application factory is Linux-only and fails closed.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import logging
import os
from pathlib import Path
import re
import sys
import threading
from typing import Any, Callable, Iterator

from .host import (
    PluginHostError,
    PluginProcessHost,
    PluginProcessState,
    PluginShutdownError,
)
from .linux_sandbox_launcher import (
    LinuxBubblewrapPluginLauncher,
    LinuxPluginLaunchContextResolver,
)
from .sandbox_policy import SandboxPolicy, default_sandbox_policy

logger = logging.getLogger(__name__)
_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")


class PluginRuntimeServiceError(RuntimeError):
    """Safe application-facing plugin runtime failure."""

    def __init__(self, message: str, *, code: str = "plugin_runtime_error") -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True, slots=True)
class PluginRuntimeAvailability:
    enabled: bool
    available: bool
    reason: str | None = None


class PluginRuntimeService:
    """Own one supervised process host per plugin.

    The resolver is called before each start to derive the restrictive baseline
    policy from application-owned package/data/workspace paths. The launcher
    resolves again immediately before process creation, so the installed
    registry and manifest are independently revalidated at the trust boundary.
    """

    def __init__(
        self,
        *,
        enabled: bool,
        resolver: Callable[[str], Any] | None = None,
        launcher: Any | None = None,
        unavailable_reason: str | None = None,
        policy_factory: Callable[[Any], SandboxPolicy] | None = None,
    ) -> None:
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean.")
        if policy_factory is not None and not callable(policy_factory):
            raise TypeError("policy_factory must be callable.")
        if policy_factory is None:
            policy_factory = lambda context: default_sandbox_policy(
                plugin_package=context.plugin_package,
                plugin_data=context.plugin_data,
                plugin_workspace=context.plugin_workspace,
            )
        self._enabled = enabled
        self._resolver = resolver
        self._launcher = launcher
        self._policy_factory = policy_factory
        self._unavailable_reason = unavailable_reason
        self._hosts: dict[str, PluginProcessHost] = {}
        self._lock = threading.RLock()
        self._closed = False

        if enabled and launcher is not None and not callable(getattr(launcher, "launch", None)):
            raise TypeError("launcher must provide a callable launch method.")
        if enabled and launcher is not None and not callable(resolver):
            raise TypeError("resolver is required when a launcher is configured.")
        if enabled and launcher is None and unavailable_reason is None:
            self._unavailable_reason = "Application sandbox launcher is not configured."

    @classmethod
    def from_application(
        cls,
        *,
        enabled: bool,
        registry: Any,
        plugin_root: str | os.PathLike[str],
        python_executable: str | os.PathLike[str],
        application_package: str | os.PathLike[str],
        runtime_roots: tuple[str | os.PathLike[str], ...],
        data_root: str | os.PathLike[str],
        workspace_root: str | os.PathLike[str],
        cgroup_root: str | os.PathLike[str] | None = None,
    ) -> "PluginRuntimeService":
        """Build the only supported application launcher, without fallback."""
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean.")
        if not enabled:
            return cls(enabled=False)
        if not sys.platform.startswith("linux"):
            return cls(
                enabled=True,
                unavailable_reason="The application plugin sandbox is unavailable on this platform.",
            )
        try:
            resolver = LinuxPluginLaunchContextResolver(
                python_executable=python_executable,
                application_package=application_package,
                runtime_roots=runtime_roots,
                plugin_root=plugin_root,
                data_root=data_root,
                workspace_root=workspace_root,
                registry=registry,
            )
            launcher = LinuxBubblewrapPluginLauncher(
                resolver,
                cgroup_root=cgroup_root,
            )
        except Exception:
            logger.exception("Linux plugin sandbox initialization failed")
            return cls(
                enabled=True,
                unavailable_reason="Linux sandbox prerequisites or application paths are unavailable.",
            )
        return cls(enabled=True, resolver=resolver, launcher=launcher)

    @property
    def availability(self) -> PluginRuntimeAvailability:
        with self._lock:
            if not self._enabled:
                return PluginRuntimeAvailability(False, False, "Plugin runtime is disabled.")
            if self._closed:
                return PluginRuntimeAvailability(True, False, "Plugin runtime is shutting down.")
            if self._launcher is None or self._resolver is None:
                return PluginRuntimeAvailability(
                    True, False, self._unavailable_reason or "Application sandbox launcher is unavailable."
                )
            return PluginRuntimeAvailability(True, True)

    def _require_ready(self) -> None:
        availability = self.availability
        if not availability.enabled:
            raise PluginRuntimeServiceError("Plugin runtime is disabled by application configuration.", code="plugin_runtime_disabled")
        if not availability.available:
            raise PluginRuntimeServiceError(
                availability.reason or "Plugin sandbox is unavailable.",
                code="plugin_sandbox_unavailable",
            )

    @staticmethod
    def _validate_plugin_id(plugin_id: str) -> None:
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginRuntimeServiceError("Invalid plugin id.", code="invalid_plugin_id")

    @staticmethod
    def _snapshot_host(host: PluginProcessHost) -> dict[str, Any]:
        state = host.state
        return {
            "state": state.value,
            "pid": host.pid if state == PluginProcessState.RUNNING else None,
            "exit_code": host.exit_code,
            # A live process is expected while running; cleanup is pending only
            # when the host is not healthy but the OS process may still exist.
            "cleanup_pending": (
                state != PluginProcessState.RUNNING and host.process_may_be_alive
            ),
            "failure": "Plugin process failed. Check application logs." if host.failure else None,
        }

    @staticmethod
    def _host_may_be_alive(host: PluginProcessHost) -> bool:
        state = host.state
        if state in {
            PluginProcessState.STARTING, PluginProcessState.RUNNING, PluginProcessState.STOPPING
        }:
            return True
        # A failed startup/shutdown with no observed exit code is ambiguous:
        # the OS process may still exist even though transport handles closed.
        return host.process_may_be_alive

    def is_active(self, plugin_id: str) -> bool:
        """Return whether a plugin may still own a live process."""
        self._validate_plugin_id(plugin_id)
        with self._lock:
            host = self._hosts.get(plugin_id)
            return host is not None and self._host_may_be_alive(host)

    @contextmanager
    def mutation_guard(self, plugin_id: str) -> Iterator[None]:
        """Serialize package update/uninstall against plugin start and stop."""
        self._validate_plugin_id(plugin_id)
        with self._lock:
            host = self._hosts.get(plugin_id)
            if host is not None and self._host_may_be_alive(host):
                raise PluginRuntimeServiceError(
                    "Stop the plugin before changing its installed package.",
                    code="plugin_active",
                )
            yield

    def status(self, plugin_id: str) -> dict[str, Any]:
        self._validate_plugin_id(plugin_id)
        with self._lock:
            host = self._hosts.get(plugin_id)
            if host is None:
                return {"plugin_id": plugin_id, "state": PluginProcessState.STOPPED.value,
                        "pid": None, "exit_code": None, "cleanup_pending": False, "failure": None}
            return {"plugin_id": plugin_id, **self._snapshot_host(host)}

    def snapshot(self) -> dict[str, Any]:
        availability = self.availability
        with self._lock:
            return {
                "enabled": availability.enabled,
                "available": availability.available,
                "reason": availability.reason,
                "plugins": {
                    plugin_id: self._snapshot_host(host)
                    for plugin_id, host in sorted(self._hosts.items())
                },
            }

    def start(self, plugin_id: str) -> dict[str, Any]:
        self._validate_plugin_id(plugin_id)
        with self._lock:
            self._require_ready()
            if self._closed:
                raise PluginRuntimeServiceError("Plugin runtime is shutting down.", code="plugin_runtime_stopping")
            host = self._hosts.get(plugin_id)
            if host is not None and self._host_may_be_alive(host):
                code = "plugin_process_unreaped" if host.state == PluginProcessState.FAILED else "plugin_already_active"
                raise PluginRuntimeServiceError("Plugin process may still be active.", code=code)
            try:
                context = self._resolver(plugin_id)
                policy = self._policy_factory(context)
                if not isinstance(policy, SandboxPolicy):
                    raise TypeError("Policy factory returned an invalid sandbox policy.")
                if host is None:
                    host = PluginProcessHost(plugin_id, self._launcher, sandbox_policy=policy)
                    self._hosts[plugin_id] = host
                else:
                    host.sandbox_policy = policy
                host.start()
            except PluginRuntimeServiceError:
                raise
            except Exception as exc:
                logger.exception("Plugin %s failed to start", plugin_id)
                raise PluginRuntimeServiceError(
                    "Plugin could not be started inside the configured sandbox.",
                    code="plugin_start_failed",
                ) from exc
            return {"plugin_id": plugin_id, **self._snapshot_host(host)}

    def stop(self, plugin_id: str) -> dict[str, Any]:
        self._validate_plugin_id(plugin_id)
        with self._lock:
            host = self._hosts.get(plugin_id)
            if host is None:
                return self.status(plugin_id)
            try:
                host.stop()
            except PluginShutdownError as exc:
                logger.exception("Plugin %s did not shut down cleanly", plugin_id)
                raise PluginRuntimeServiceError(
                    "Plugin process could not be reaped during shutdown.",
                    code="plugin_shutdown_failed",
                ) from exc
            except PluginHostError as exc:
                raise PluginRuntimeServiceError(
                    "Plugin shutdown failed.",
                    code="plugin_shutdown_failed",
                ) from exc
            return {"plugin_id": plugin_id, **self._snapshot_host(host)}

    def credential_channel(self, plugin_id: str):
        """Return the host-validated private channel for credential delivery."""
        self._validate_plugin_id(plugin_id)
        with self._lock:
            host = self._hosts.get(plugin_id)
            return host.credential_channel if host is not None else None

    def stop_all(self) -> None:
        """Stop every host while leaving the service reusable after API restart."""
        with self._lock:
            for plugin_id, host in list(self._hosts.items()):
                try:
                    host.stop()
                    if host.process_may_be_alive:
                        logger.error(
                            "Plugin %s may still be alive after shutdown escalation",
                            plugin_id,
                        )
                except Exception:
                    logger.exception("Plugin %s failed during application shutdown", plugin_id)

    def close(self) -> None:
        """Permanently close the service after stopping all owned hosts."""
        with self._lock:
            if self._closed:
                return
            self._closed = True
            self.stop_all()

    def __enter__(self) -> "PluginRuntimeService":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


__all__ = [
    "PluginRuntimeAvailability",
    "PluginRuntimeServiceError",
    "PluginRuntimeService",
]
