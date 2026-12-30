"""Application-owned plugin process runtime and lifecycle service.

The service never launches a plugin without an explicitly configured sandbox
launcher. Its default application factory is Linux-only and fails closed.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import json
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
from .sandbox_policy_store import SandboxPolicyStore
from .config_schema import ConfigSchemaError, validate_integration_config

logger = logging.getLogger(__name__)
MAX_ACTION_ARGUMENT_BYTES = 256 * 1024
MAX_ACTION_RESULT_BYTES = 1024 * 1024
MAX_ACTION_JSON_DEPTH = 32
_ACTION_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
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
        policy_store: SandboxPolicyStore | None = None,
        service_start_callback: Callable[[str], Any] | None = None,
        service_stop_callback: Callable[[str], Any] | None = None,
    ) -> None:
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean.")
        if policy_factory is not None and not callable(policy_factory):
            raise TypeError("policy_factory must be callable.")
        if service_start_callback is not None and not callable(service_start_callback):
            raise TypeError("service_start_callback must be callable.")
        if service_stop_callback is not None and not callable(service_stop_callback):
            raise TypeError("service_stop_callback must be callable.")
        if policy_store is not None and not isinstance(policy_store, SandboxPolicyStore):
            raise TypeError("policy_store must be a SandboxPolicyStore.")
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
        self._policy_store = policy_store
        self._service_start_callback = service_start_callback
        self._service_stop_callback = service_stop_callback
        self._unavailable_reason = unavailable_reason
        self._hosts: dict[str, PluginProcessHost] = {}
        self._lock = threading.RLock()
        self._host_control_counts: dict[str, int] = {}
        self._stopping_plugins: set[str] = set()
        self._service_release_lock = threading.RLock()
        self._released_service_plugins: set[str] = set()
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
        policy_store: SandboxPolicyStore | None = None,
        service_start_callback: Callable[[str], Any] | None = None,
        service_stop_callback: Callable[[str], Any] | None = None,
    ) -> "PluginRuntimeService":
        """Build the only supported application launcher, without fallback."""
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean.")
        if not enabled:
            return cls(
                enabled=False,
                policy_store=policy_store,
                service_start_callback=service_start_callback,
                service_stop_callback=service_stop_callback,
            )
        if not sys.platform.startswith("linux"):
            return cls(
                enabled=True,
                policy_store=policy_store,
                unavailable_reason="The application plugin sandbox is unavailable on this platform.",
                service_start_callback=service_start_callback,
                service_stop_callback=service_stop_callback,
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
                policy_store=policy_store,
                unavailable_reason="Linux sandbox prerequisites or application paths are unavailable.",
                service_start_callback=service_start_callback,
                service_stop_callback=service_stop_callback,
            )
        return cls(
            enabled=True,
            resolver=resolver,
            launcher=launcher,
            policy_store=policy_store,
            service_start_callback=service_start_callback,
            service_stop_callback=service_stop_callback,
        )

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
    def mutation_guard(
        self, plugin_id: str, *, stop_if_active: bool = False
    ) -> Iterator[None]:
        """Serialize package mutation against runtime start and stop.

        Updates may request an orderly stop while holding the same lock, so a
        concurrent start cannot race between shutdown and package replacement.
        """
        self._validate_plugin_id(plugin_id)
        with self._lock:
            if self._host_control_counts.get(plugin_id, 0):
                raise PluginRuntimeServiceError(
                    "Plugin lifecycle control is already in progress.",
                    code="plugin_lifecycle_in_progress",
                )
            host = self._hosts.get(plugin_id)
            needs_stop = host is not None and self._host_may_be_alive(host)
            if needs_stop and not stop_if_active:
                raise PluginRuntimeServiceError(
                    "Stop the plugin before changing its installed package.",
                    code="plugin_active",
                )
            if needs_stop:
                self._begin_host_control(plugin_id)
        try:
            if needs_stop and host is not None:
                try:
                    # Release the service-wide lock while shutdown waits so an
                    # operation-specific Force Quit can still reach this host.
                    host.stop()
                except (PluginShutdownError, PluginHostError) as exc:
                    logger.exception("Plugin %s could not be stopped before package mutation", plugin_id)
                    raise PluginRuntimeServiceError(
                        "Plugin process could not be reaped before its package was updated.",
                        code="plugin_shutdown_failed",
                    ) from exc
            with self._lock:
                if host is not None and self._host_may_be_alive(host):
                    raise PluginRuntimeServiceError(
                        "Plugin process may still be active; package update was not started.",
                        code="plugin_process_unreaped",
                    )
                # Keep the lifecycle lock through package mutation. A concurrent
                # start cannot race between the confirmed stop and the update.
                yield
        finally:
            if needs_stop:
                with self._lock:
                    self._end_host_control(plugin_id)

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

    def _begin_host_control(self, plugin_id: str) -> None:
        self._host_control_counts[plugin_id] = self._host_control_counts.get(plugin_id, 0) + 1

    def _end_host_control(self, plugin_id: str) -> None:
        count = self._host_control_counts.get(plugin_id, 0)
        if count <= 1:
            self._host_control_counts.pop(plugin_id, None)
        else:
            self._host_control_counts[plugin_id] = count - 1

    def _release_services_once(self, plugin_id: str) -> None:
        with self._service_release_lock:
            if plugin_id in self._released_service_plugins:
                return
            if self._service_stop_callback is not None:
                self._service_stop_callback(plugin_id)
            self._released_service_plugins.add(plugin_id)

    def start(self, plugin_id: str) -> dict[str, Any]:
        self._validate_plugin_id(plugin_id)
        with self._lock:
            self._require_ready()
            if self._closed:
                raise PluginRuntimeServiceError("Plugin runtime is shutting down.", code="plugin_runtime_stopping")
            if self._host_control_counts.get(plugin_id, 0):
                raise PluginRuntimeServiceError(
                    "Plugin lifecycle control is still in progress.",
                    code="plugin_lifecycle_in_progress",
                )
            host = self._hosts.get(plugin_id)
            if host is not None and self._host_may_be_alive(host):
                code = "plugin_process_unreaped" if host.state == PluginProcessState.FAILED else "plugin_already_active"
                raise PluginRuntimeServiceError("Plugin process may still be active.", code=code)
            services_started = False
            try:
                if self._service_start_callback is not None:
                    self._service_start_callback(plugin_id)
                    services_started = True
                with self._service_release_lock:
                    self._released_service_plugins.discard(plugin_id)
                context = self._resolver(plugin_id)
                policy = self._policy_factory(context)
                if not isinstance(policy, SandboxPolicy):
                    raise TypeError("Policy factory returned an invalid sandbox policy.")
                if self._policy_store is not None:
                    policy = self._policy_store.resolve(policy, plugin_id)
                if host is None:
                    host = PluginProcessHost(plugin_id, self._launcher, sandbox_policy=policy)
                    self._hosts[plugin_id] = host
                else:
                    host.sandbox_policy = policy
                host.start()
            except PluginRuntimeServiceError:
                if services_started:
                    try:
                        self._release_services_once(plugin_id)
                    except Exception:
                        logger.exception("Service dependency rollback failed for plugin %s", plugin_id)
                raise
            except Exception as exc:
                if services_started and self._service_stop_callback is not None:
                    try:
                        self._service_stop_callback(plugin_id)
                    except Exception:
                        logger.exception("Service dependency rollback failed for plugin %s", plugin_id)
                logger.exception("Plugin %s failed to start", plugin_id)
                raise PluginRuntimeServiceError(
                    "Plugin could not be started inside the configured sandbox.",
                    code="plugin_start_failed",
                ) from exc
            return {"plugin_id": plugin_id, **self._snapshot_host(host)}

    @staticmethod
    def _bounded_json_size(value: Any, *, limit: int, label: str) -> int:
        def check_depth(item: Any, depth: int = 0) -> None:
            if depth > MAX_ACTION_JSON_DEPTH:
                raise PluginRuntimeServiceError(
                    f"{label} exceeds the maximum JSON nesting depth.",
                    code=f"invalid_action_{label.replace(' ', '_')}",
                )
            if isinstance(item, dict):
                for key, child in item.items():
                    if not isinstance(key, str):
                        raise PluginRuntimeServiceError(
                            f"{label} contains a non-string object key.",
                            code=f"invalid_action_{label.replace(' ', '_')}",
                        )
                    check_depth(child, depth + 1)
            elif isinstance(item, list):
                for child in item:
                    check_depth(child, depth + 1)
            elif item is None or isinstance(item, (str, bool, int, float)):
                return
            else:
                raise PluginRuntimeServiceError(
                    f"{label} contains a value that is not valid JSON data.",
                    code=f"invalid_action_{label.replace(' ', '_')}",
                )

        try:
            check_depth(value)
            encoded = json.dumps(
                value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
            ).encode("utf-8")
        except PluginRuntimeServiceError:
            raise
        except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
            raise PluginRuntimeServiceError(
                f"{label} must contain only finite JSON-compatible values.",
                code=f"invalid_action_{label.replace(' ', '_')}",
            ) from exc
        if len(encoded) > limit:
            raise PluginRuntimeServiceError(
                f"{label} exceeds the {limit}-byte limit.",
                code=f"action_{label.replace(' ', '_')}_too_large",
            )
        return len(encoded)

    def invoke_action(
        self,
        plugin_id: str,
        component_id: str,
        action_id: str,
        arguments: dict[str, Any],
        *,
        operation_id: str | None = None,
        on_started: Any = None,
    ) -> dict[str, Any]:
        """Invoke a manifest-declared Tool action on an already-running plugin."""
        self._validate_plugin_id(plugin_id)
        if not isinstance(component_id, str) or not _ACTION_ID.fullmatch(component_id):
            raise PluginRuntimeServiceError("Invalid component id.", code="invalid_component_id")
        if not isinstance(action_id, str) or not _ACTION_ID.fullmatch(action_id):
            raise PluginRuntimeServiceError("Invalid action id.", code="invalid_action_id")
        if not isinstance(arguments, dict):
            raise PluginRuntimeServiceError("Action arguments must be a JSON object.", code="invalid_action_arguments")
        self._bounded_json_size(arguments, limit=MAX_ACTION_ARGUMENT_BYTES, label="arguments")
        if operation_id is not None and (
            not isinstance(operation_id, str)
            or len(operation_id) != 32
            or any(char not in "0123456789abcdef" for char in operation_id)
        ):
            raise PluginRuntimeServiceError(
                "Invalid Tool operation identity.", code="invalid_tool_operation_id"
            )

        # Validate the installed action and capture its host under the service
        # lock, but never hold that global lock while waiting for plugin code.
        # Operation-level Force Quit must be able to reach the host concurrently.
        with self._lock:
            self._require_ready()
            if self._closed:
                raise PluginRuntimeServiceError("Plugin runtime is shutting down.", code="plugin_runtime_stopping")
            host = self._hosts.get(plugin_id)
            if host is None or host.state != PluginProcessState.RUNNING:
                raise PluginRuntimeServiceError(
                    "Plugin must already be running before an action can be invoked.",
                    code="plugin_not_running",
                )
            try:
                context = self._resolver(plugin_id)
                manifest = getattr(context, "manifest", None)
                if not isinstance(manifest, dict) or manifest.get("plugin", {}).get("id") != plugin_id:
                    raise PluginRuntimeServiceError(
                        "The installed plugin manifest could not be resolved.",
                        code="plugin_manifest_unavailable",
                    )
                component = next(
                    (item for item in manifest.get("components", [])
                     if isinstance(item, dict) and item.get("id") == component_id and item.get("type") == "tool"),
                    None,
                )
                if component is None:
                    raise PluginRuntimeServiceError("Tool component is not declared by this plugin.", code="unknown_plugin_component")
                action = next(
                    (item for item in component.get("actions", [])
                     if isinstance(item, dict) and item.get("id") == action_id),
                    None,
                )
                if action is None:
                    raise PluginRuntimeServiceError("Action is not declared by this Tool component.", code="unknown_plugin_action")
                try:
                    validate_integration_config(action.get("input_schema", {
                        "type": "object", "properties": {}, "additionalProperties": False
                    }), arguments)
                except ConfigSchemaError as exc:
                    raise PluginRuntimeServiceError(
                        "Action arguments do not match the installed manifest schema.",
                        code="invalid_action_arguments",
                    ) from exc
            except PluginRuntimeServiceError:
                raise
            except Exception as exc:
                logger.exception("Plugin %s action declaration validation failed", plugin_id)
                raise PluginRuntimeServiceError(
                    "Plugin action declaration could not be validated.",
                    code="plugin_manifest_unavailable",
                ) from exc

        try:
            response = host.call_action(
                component_id, action_id, arguments, operation_id=operation_id,
                on_started=on_started,
            )
            self._bounded_json_size(response, limit=MAX_ACTION_RESULT_BYTES, label="result")
            if not isinstance(response, dict) or set(response) not in (
                {"ok", "result"}, {"ok", "error"}
            ) or type(response.get("ok")) is not bool:
                raise PluginRuntimeServiceError(
                    "Plugin returned an invalid action response.",
                    code="invalid_plugin_action_response",
                )
            if response["ok"] is True:
                if set(response) != {"ok", "result"}:
                    raise PluginRuntimeServiceError(
                        "Plugin returned an invalid success response.",
                        code="invalid_plugin_action_response",
                    )
                return {"ok": True, "result": response["result"]}
            error = response.get("error")
            if (
                not isinstance(error, dict)
                or set(error) != {"code", "message"}
                or not isinstance(error.get("code"), str)
                or not re.fullmatch(r"[a-z][a-z0-9_]{0,63}", error["code"])
                or not isinstance(error.get("message"), str)
            ):
                raise PluginRuntimeServiceError(
                    "Plugin returned an invalid action response.",
                    code="invalid_plugin_action_response",
                )
            return {
                "ok": False,
                "error": {"code": error["code"], "message": "Plugin action failed."},
            }
        except PluginRuntimeServiceError:
            raise
        except Exception as exc:
            if getattr(exc, "code", None) == -32800:
                raise PluginRuntimeServiceError(
                    "The plugin Tool operation was cancelled by the plugin process.",
                    code="tool_operation_cancelled",
                ) from exc
            logger.exception("Plugin %s action %s/%s failed", plugin_id, component_id, action_id)
            raise PluginRuntimeServiceError(
                "Plugin action failed because the process or RPC connection failed.",
                code="plugin_action_failed",
            ) from exc

    def cancel_action(self, plugin_id: str, operation_id: str) -> dict[str, Any]:
        """Request cooperative cancellation of the exact active Tool operation."""
        self._validate_plugin_id(plugin_id)
        if (
            not isinstance(operation_id, str)
            or len(operation_id) != 32
            or any(char not in "0123456789abcdef" for char in operation_id)
        ):
            raise PluginRuntimeServiceError(
                "Invalid Tool operation identity.", code="invalid_tool_operation_id"
            )
        with self._lock:
            host = self._hosts.get(plugin_id)
        if host is None:
            raise PluginRuntimeServiceError(
                "The Tool operation is no longer active.", code="tool_operation_not_active"
            )
        try:
            host.cancel_action(operation_id)
        except PluginHostError as exc:
            raise PluginRuntimeServiceError(
                str(exc), code="tool_operation_not_active"
            ) from exc
        except Exception as exc:
            logger.exception("Plugin %s operation %s cancellation request failed", plugin_id, operation_id)
            raise PluginRuntimeServiceError(
                "The Tool operation could not receive a cancellation request.",
                code="plugin_cancel_failed",
            ) from exc
        return {"plugin_id": plugin_id, "tool_event_id": operation_id, "cancel_requested": True}

    def force_quit(self, plugin_id: str, operation_id: str) -> dict[str, Any]:
        """Force-quit only the process hosting the exact active Tool operation."""
        self._validate_plugin_id(plugin_id)
        if (
            not isinstance(operation_id, str)
            or len(operation_id) != 32
            or any(char not in "0123456789abcdef" for char in operation_id)
        ):
            raise PluginRuntimeServiceError(
                "Invalid Tool operation identity.", code="invalid_tool_operation_id"
            )
        with self._lock:
            host = self._hosts.get(plugin_id)
            if host is None:
                raise PluginRuntimeServiceError(
                    "The Tool operation is no longer active.", code="tool_operation_not_active"
                )
            self._begin_host_control(plugin_id)
        try:
            try:
                host.force_quit(operation_id)
            except PluginShutdownError as exc:
                logger.exception("Plugin %s operation %s could not be force-quit", plugin_id, operation_id)
                raise PluginRuntimeServiceError(
                    "Plugin process could not be force-quit and reaped.",
                    code="plugin_force_quit_failed",
                ) from exc
            except PluginHostError as exc:
                if not host.process_may_be_alive:
                    try:
                        self._release_services_once(plugin_id)
                    except Exception as release_exc:
                        raise PluginRuntimeServiceError(
                            "Plugin process exited, but its Service dependency could not be released.",
                            code="plugin_service_stop_failed",
                        ) from release_exc
                raise PluginRuntimeServiceError(
                    str(exc), code="tool_operation_not_active"
                ) from exc
            if host.process_may_be_alive:
                raise PluginRuntimeServiceError(
                    "Plugin process cleanup remains uncertain.",
                    code="plugin_force_quit_failed",
                )
            try:
                self._release_services_once(plugin_id)
            except Exception as exc:
                raise PluginRuntimeServiceError(
                    "Plugin process stopped, but a required Service dependency could not be released.",
                    code="plugin_service_stop_failed",
                ) from exc
            return {"plugin_id": plugin_id, **self._snapshot_host(host)}
        finally:
            with self._lock:
                self._end_host_control(plugin_id)

    def stop(self, plugin_id: str) -> dict[str, Any]:
        self._validate_plugin_id(plugin_id)
        with self._lock:
            host = self._hosts.get(plugin_id)
            if host is None:
                return self.status(plugin_id)
            if plugin_id in self._stopping_plugins:
                raise PluginRuntimeServiceError(
                    "Plugin shutdown is already in progress.",
                    code="plugin_lifecycle_in_progress",
                )
            self._stopping_plugins.add(plugin_id)
            self._begin_host_control(plugin_id)
        try:
            # Do not hold the service-wide lock while waiting for the process.
            # Operation-specific Force Quit must still be able to reach it.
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
            try:
                self._release_services_once(plugin_id)
            except Exception as exc:
                raise PluginRuntimeServiceError(
                    "Plugin stopped, but a required Service dependency could not be released.",
                    code="plugin_service_stop_failed",
                ) from exc
            return {"plugin_id": plugin_id, **self._snapshot_host(host)}
        finally:
            with self._lock:
                self._end_host_control(plugin_id)
                self._stopping_plugins.discard(plugin_id)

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
                    if self._service_stop_callback is not None:
                        self._service_stop_callback(plugin_id)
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
