"""Shared managed Integration/Service runtime construction and dependencies.

This object is deliberately independent of the HTTP API. The application
supplies canonical stores, the process-serialization lock, and the consumer
identity function; API and future Runtime Owner adapters can share this same
runtime object without constructing competing Service registries.
"""
from __future__ import annotations

import sys
import threading
from pathlib import Path
from typing import Any, Callable

from .integration_process_state import IntegrationProcessState
from .linux_integration_launcher import LinuxBubblewrapIntegrationLauncher
from .managed_service_runtime import ManagedServiceRuntime
from .managed_service_host_factory import create_managed_service_host


class ManagedComponentRuntime:
    """Own lazy sandbox launcher, shared Service runtime, and dependency leases."""

    def __init__(
        self,
        *,
        config: Any,
        state_store: Any,
        registry: Any,
        plugin_root: Path,
        process_lock: threading.RLock,
        consumer_id_factory: Callable[..., str],
        python_executable: str = sys.executable,
        application_package: Path,
        runtime_roots: tuple[Path, ...],
        launcher_factory: Callable[..., Any] | None = None,
        service_runtime_factory: Callable[..., Any] = ManagedServiceRuntime,
        platform: str | None = None,
    ) -> None:
        if not callable(consumer_id_factory):
            raise TypeError("consumer_id_factory must be callable")
        if not hasattr(process_lock, "__enter__") or not hasattr(process_lock, "__exit__"):
            raise TypeError("process_lock must be a context manager")
        self.config = config
        self.state_store = state_store
        self.registry = registry
        self.plugin_root = Path(plugin_root)
        self.process_lock = process_lock
        self.consumer_id_factory = consumer_id_factory
        self.python_executable = python_executable
        self.application_package = Path(application_package)
        self.runtime_roots = tuple(Path(root) for root in runtime_roots)
        self.launcher_factory = launcher_factory or LinuxBubblewrapIntegrationLauncher
        self.service_runtime_factory = service_runtime_factory
        self.platform = sys.platform if platform is None else platform
        self.launcher: Any | None = None
        self.service_runtime: Any | None = None

    def ensure(self) -> None:
        """Lazily initialize one launcher and one shared Service runtime."""
        if not self.platform.startswith("linux"):
            raise RuntimeError("Managed Integration sandbox runtime requires Linux.")
        with self.process_lock:
            if self.launcher is None:
                try:
                    self.launcher = self.launcher_factory(
                        application_package=self.application_package,
                        runtime_roots=self.runtime_roots,
                    )
                except Exception as exc:
                    raise RuntimeError(
                        "Managed Integration sandbox launcher is unavailable."
                    ) from exc
            if self.service_runtime is None:
                self.service_runtime = self.service_runtime_factory(
                    host_factory=self.create_service_host
                )

    def create_service_host(self, provider: dict[str, Any]) -> Any:
        """Resolve a committed provider using this runtime's canonical stores."""
        return create_managed_service_host(
            provider,
            launcher=self.launcher,
            state_store=self.state_store,
            registry=self.registry,
            plugin_root=self.plugin_root,
            config=self.config,
            python_executable=self.python_executable,
        )

    def start_service_dependencies(
        self,
        plugin_id: str,
        component_id: str,
        instance_ref: Any = None,
        config_fingerprint: str | None = None,
    ) -> dict[str, str]:
        """Start committed Service references for one Integration consumer."""
        if (
            not isinstance(plugin_id, str) or not plugin_id
            or not isinstance(component_id, str) or not component_id
        ):
            raise ValueError("Integration component identity is invalid.")
        consumer_id = self.consumer_id_factory(
            plugin_id, component_id, instance_ref, config_fingerprint
        )
        state = self.state_store.read_state()
        provider_ids = {
            edge["provider_installation_id"]
            for edge in state["consumers"]
            if edge["state"] == "committed"
            and edge["consumer"]["plugin_id"] == plugin_id
            and edge["consumer"]["component_id"] == component_id
        }
        providers = [
            provider for provider in state["providers"]
            if provider["installation_id"] in provider_ids
            and provider["kind"] == "service"
        ]
        if not providers:
            return {}
        self.ensure()
        runtime = self.service_runtime
        if runtime is None:
            raise RuntimeError("Managed Service runtime is unavailable.")
        return runtime.start_for_consumer(consumer_id, providers)

    def stop_service_dependencies(
        self,
        plugin_id: str,
        component_id: str,
        instance_ref: Any = None,
        config_fingerprint: str | None = None,
    ) -> None:
        """Release one Integration consumer's committed Service references."""
        runtime = self.service_runtime
        if runtime is None:
            return
        consumer_id = self.consumer_id_factory(
            plugin_id, component_id, instance_ref, config_fingerprint
        )
        runtime.stop_for_consumer(consumer_id)

    def lease_service_dependency(
        self,
        plugin_id: str,
        component_id: str,
        provider_installation_id: str,
        instance_ref: Any = None,
        config_fingerprint: str | None = None,
    ):
        """Return a lease context manager for one active Service dependency."""
        runtime = self.service_runtime
        if runtime is None:
            raise RuntimeError("Managed Service runtime is unavailable.")
        consumer_id = self.consumer_id_factory(
            plugin_id, component_id, instance_ref, config_fingerprint
        )
        return runtime.lease_for_consumer(consumer_id, provider_installation_id)


__all__ = ["ManagedComponentRuntime"]
