"""API-independent Integration child-process lifecycle runtime.

The runtime owns the managed Integration process registry operations and is
constructed from canonical application stores and runtime dependencies. HTTP
handlers remain adapters and do not own child process lifecycle.
"""
from __future__ import annotations

import json
import re
import sys
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from .components import ComponentRef, resolve_components
from .credentials import PluginCredentialStore
from .integration_config import IntegrationConfigStore
from .integration_launch import (
    resolve_integration_launch_spec,
    resolve_provider_backed_integration_launch_spec,
)
from .integration_process_state import IntegrationProcessState
from .integration_provider_resolution import resolve_integration_python_provider
from .integrations import IntegrationInstanceRef
from .integration_connections import IntegrationConnectionManager
from .managed_component_runtime import ManagedComponentRuntime
from .managed_integration_process import (
    ManagedIntegrationProcessHost,
    ManagedIntegrationProcessState,
)
from .sandbox_policy import SandboxPolicy
from .discovery import discover_installed_plugins
from .python_provider_environment import PythonProviderEnvironmentManager


class IntegrationCredentialStoreState:
    """Lazily shared credential-store holder used by API and runtime adapters."""

    def __init__(self, registry: Any, value: PluginCredentialStore | None = None) -> None:
        self.registry = registry
        self.value = value

    def get_or_create(self) -> PluginCredentialStore:
        if self.value is None:
            self.value = PluginCredentialStore(registry=self.registry)
        return self.value


class IntegrationComponentCatalog:
    """Build the installed Integration component view without an API dependency."""

    def __init__(
        self,
        *,
        registry: Any,
        plugin_root: Path,
        state_store: Any,
        managed_component_runtime: ManagedComponentRuntime,
    ) -> None:
        self.registry = registry
        self.plugin_root = Path(plugin_root)
        self.state_store = state_store
        self.managed_component_runtime = managed_component_runtime

    def build(self):
        discovery = discover_installed_plugins(self.registry, self.plugin_root)
        enabled_components: list[ComponentRef] = []
        service_provider_components: dict[str, ComponentRef] = {}
        for installed in discovery.plugins:
            if installed.status != "installed" or not isinstance(installed.manifest, dict):
                continue
            plugin_id = installed.entry.plugin_id
            for component in installed.manifest.get("components", []):
                if not isinstance(component, dict) or not isinstance(component.get("id"), str):
                    continue
                ref = ComponentRef(plugin_id, component["id"])
                enabled_components.append(ref)
                if component.get("type") == "service":
                    for provided in component.get("provides", []):
                        if isinstance(provided, dict) and provided.get("kind") == "service":
                            provider_id = provided.get("id")
                            if isinstance(provider_id, str) and provider_id:
                                service_provider_components[provider_id] = ref

        ready_services: set[ComponentRef] = set()
        runtime = self.managed_component_runtime.service_runtime
        if runtime is not None and service_provider_components:
            state = self.state_store.read_state()
            for provider in state.get("providers", []):
                if not isinstance(provider, dict) or provider.get("kind") != "service":
                    continue
                component_ref = service_provider_components.get(provider.get("provider_id"))
                installation_id = provider.get("installation_id")
                if (
                    component_ref is not None
                    and isinstance(installation_id, str)
                    and runtime.endpoint(installation_id)
                ):
                    ready_services.add(component_ref)

        return resolve_components(
            discovery,
            enabled_components=enabled_components,
            ready_services=ready_services,
        )


class IntegrationProcessRuntime:
    """Own managed Integration child processes and their Service dependency leases."""

    def __init__(
        self,
        *,
        process_state: IntegrationProcessState,
        managed_component_runtime: ManagedComponentRuntime,
        config_store: IntegrationConfigStore,
        registry: Any,
        plugin_root: Path,
        state_store: Any,
        catalog: IntegrationComponentCatalog,
        credential_store_state: IntegrationCredentialStoreState,
        python_executable: str = sys.executable,
    ) -> None:
        self.process_state = process_state
        self.managed_component_runtime = managed_component_runtime
        self.config_store = config_store
        self.registry = registry
        self.plugin_root = Path(plugin_root)
        self.state_store = state_store
        self.catalog = catalog
        self.credential_store_state = credential_store_state
        self.python_executable = python_executable
        self.connection_manager: IntegrationConnectionManager | None = None

    def create_connection_manager(self) -> IntegrationConnectionManager:
        """Create and retain the MCP connection manager with runtime-owned callbacks."""
        if self.connection_manager is None:
            self.connection_manager = IntegrationConnectionManager(
                start_process=self.start,
                stop_process=self.stop,
                usage_tracker=self.config_store.usage_tracker,
                force_quit_process=self.force_quit,
            )
        return self.connection_manager

    @staticmethod
    def consumer_id(
        plugin_id: str,
        component_id: str,
        instance_ref: IntegrationInstanceRef | None = None,
        config_fingerprint: str | None = None,
    ) -> str:
        if instance_ref is not None and (
            not isinstance(instance_ref, IntegrationInstanceRef)
            or instance_ref.component != ComponentRef(plugin_id, component_id)
        ):
            raise ValueError("Integration instance does not match the process component.")
        if instance_ref is None and config_fingerprint is None:
            return f"{plugin_id}/{component_id}"
        instance_id = instance_ref.instance_id if instance_ref is not None else "__unbound__"
        if not isinstance(config_fingerprint, str) or not re.fullmatch(r"[a-f0-9]{64}", config_fingerprint):
            raise ValueError("Integration configuration fingerprint is invalid.")
        return f"{plugin_id}/{component_id}/{instance_id}/{config_fingerprint}"

    def start(
        self,
        plugin_id: str,
        component_id: str,
        instance_ref: IntegrationInstanceRef | None = None,
        effective_config: dict[str, Any] | None = None,
        config_fingerprint: str | None = None,
    ):
        """Start one immutable Integration instance/configuration process."""
        self.managed_component_runtime.ensure()
        launcher = self.managed_component_runtime.launcher
        if launcher is None:
            raise RuntimeError("Managed Integration sandbox launcher is unavailable.")
        if not isinstance(plugin_id, str) or not plugin_id or not isinstance(component_id, str) or not component_id:
            raise ValueError("Integration component identity is invalid.")
        if effective_config is not None and not isinstance(effective_config, dict):
            raise ValueError("Effective Integration configuration must be an object.")
        effective_config = {} if effective_config is None else dict(effective_config)
        computed_fingerprint = self.config_store.effective_config_fingerprint(effective_config)
        if config_fingerprint is not None and config_fingerprint != computed_fingerprint:
            raise ValueError("Integration configuration fingerprint does not match its values.")
        config_fingerprint = computed_fingerprint
        consumer_id = self.consumer_id(plugin_id, component_id, instance_ref, config_fingerprint)
        with self.process_state.lock:
            if plugin_id in self.process_state.mutating_plugins:
                raise RuntimeError("Integration package is being updated or removed.")
            existing = self.process_state.processes.get(consumer_id)
            if existing is not None:
                existing_state = existing.state
                process = existing.process
                if process is not None and process.poll() is None:
                    if existing_state == ManagedIntegrationProcessState.RUNNING:
                        return process
                    raise RuntimeError(
                        "The previous Integration process is still active and could not be stopped."
                    )
                self.process_state.processes.pop(consumer_id, None)

            discovery = discover_installed_plugins(self.registry, self.plugin_root)
            installed = next(
                (item for item in discovery.plugins
                 if item.status == "installed" and item.entry.plugin_id == plugin_id),
                None,
            )
            if installed is None or not isinstance(installed.manifest, dict):
                raise RuntimeError("Installed Integration package is unavailable.")
            components = [
                item for item in installed.manifest.get("components", [])
                if isinstance(item, dict)
                and item.get("id") == component_id
                and item.get("type") == "integration"
            ]
            if len(components) != 1:
                raise RuntimeError("Installed Integration component is missing or ambiguous.")
            component = components[0]
            runtime_declaration = component.get("runtime")
            if not isinstance(runtime_declaration, dict):
                raise RuntimeError("Integration component has no validated Python runtime declaration.")

            service_endpoints = self.managed_component_runtime.start_service_dependencies(
                plugin_id, component_id, instance_ref, config_fingerprint
            )
            dependency_release_lock = threading.Lock()
            dependencies_released = False

            def release_dependencies_once() -> None:
                nonlocal dependencies_released
                with dependency_release_lock:
                    if dependencies_released:
                        return
                    dependencies_released = True
                self.managed_component_runtime.stop_service_dependencies(
                    plugin_id, component_id, instance_ref, config_fingerprint
                )

            credentials = None
            try:
                if not isinstance(instance_ref, IntegrationInstanceRef):
                    raise RuntimeError("An instance-bound Integration is required for managed startup.")
                credential_catalog = self.catalog.build()
                instance_records = self.config_store.list_instances_for_component(
                    credential_catalog, instance_ref.component
                )
                selected_record = next(
                    (item for item in instance_records if item.instance.ref == instance_ref),
                    None,
                )
                if selected_record is None:
                    raise RuntimeError("Selected Integration instance is unavailable.")
                credential_store = self.credential_store_state.value
                if selected_record.credential_bindings and credential_store is None:
                    credential_store = self.credential_store_state.get_or_create()
                credentials = self.config_store.resolve_credentials(
                    credential_catalog, instance_ref, credential_store
                )
                state = self.state_store.read_state()
                providers_by_installation = {
                    item["installation_id"]: item
                    for item in state["providers"]
                    if item.get("kind") == "service"
                }
                endpoint_map: dict[str, str] = {}
                service_requirements = [
                    item for item in component.get("requires", [])
                    if isinstance(item, dict) and item.get("kind") == "service"
                ]
                for requirement in service_requirements:
                    matches = [
                        providers_by_installation[installation_id]
                        for installation_id in service_endpoints
                        if installation_id in providers_by_installation
                        and providers_by_installation[installation_id].get("provider_id") == requirement.get("provider")
                        and providers_by_installation[installation_id].get("lifecycle_state") == "installed"
                        and providers_by_installation[installation_id].get("verification_status") == "verified"
                    ]
                    if not matches and requirement.get("optional") is True:
                        continue
                    if len(matches) != 1:
                        raise RuntimeError(
                            f"Required Service provider {requirement.get('provider')!r} is missing or ambiguous."
                        )
                    installation_id = matches[0]["installation_id"]
                    endpoint = service_endpoints.get(installation_id)
                    if not isinstance(endpoint, str) or not endpoint:
                        raise RuntimeError(
                            f"Required Service provider {requirement.get('provider')!r} did not publish an endpoint."
                        )
                    endpoint_map[requirement["provider"]] = endpoint

                package_root = self.plugin_root / installed.entry.install_dir
                python_requirements = [
                    item for item in component.get("requires", [])
                    if isinstance(item, dict) and item.get("kind") == "python-runtime"
                ]
                if python_requirements:
                    if len(python_requirements) != 1:
                        raise RuntimeError(
                            "Integration component must declare exactly one Python runtime provider."
                        )
                    resolved = resolve_integration_python_provider(
                        plugin_id=plugin_id,
                        component=component,
                        state_snapshot=state,
                        environment_manager=PythonProviderEnvironmentManager(interpreter=self.python_executable),
                    )
                    launch_spec = resolve_provider_backed_integration_launch_spec(
                        provider_environment=resolved.environment,
                        package_root=package_root,
                        runtime=runtime_declaration,
                    )
                else:
                    launch_spec = resolve_integration_launch_spec(
                        executable=self.python_executable,
                        package_root=package_root,
                        runtime=runtime_declaration,
                    )

                environment = {
                    "BETTER_VRAMD_INTEGRATION_CONFIG": json.dumps(
                        effective_config, ensure_ascii=False, sort_keys=True,
                        separators=(",", ":"), allow_nan=False,
                    )
                }
                policy_environment = ["BETTER_VRAMD_INTEGRATION_CONFIG"]
                if endpoint_map:
                    environment["BETTER_VRAMD_SERVICE_ENDPOINTS"] = json.dumps(
                        endpoint_map, sort_keys=True, separators=(",", ":")
                    )
                    policy_environment.append("BETTER_VRAMD_SERVICE_ENDPOINTS")
                policy = SandboxPolicy(
                    network_access=bool(endpoint_map),
                    process_execution=False,
                    environment_variables=tuple(policy_environment),
                )
                host = ManagedIntegrationProcessHost(
                    launcher=launcher,
                    launch_spec=launch_spec,
                    policy=policy,
                    environment=environment,
                    credentials=credentials,
                    release_dependencies=release_dependencies_once,
                )
                process = host.start()
                credentials = None
                self.process_state.processes[consumer_id] = host
                return process
            except Exception:
                if credentials is not None:
                    try:
                        credentials.close()
                    except Exception:
                        pass
                release_dependencies_once()
                raise

    def force_quit(
        self, plugin_id: str, component_id: str,
        instance_ref: IntegrationInstanceRef | None = None,
        config_fingerprint: str | None = None,
    ) -> None:
        consumer_id = self.consumer_id(plugin_id, component_id, instance_ref, config_fingerprint)
        with self.process_state.lock:
            host = self.process_state.processes.get(consumer_id)
            if host is None:
                raise RuntimeError("The active Integration process host was not found.")
            host.force_quit()
            if host.process is not None:
                raise RuntimeError("Integration process cleanup remains uncertain.")
            self.process_state.processes.pop(consumer_id, None)

    def stop(
        self, plugin_id: str, component_id: str,
        instance_ref: IntegrationInstanceRef | None = None,
        config_fingerprint: str | None = None,
    ) -> None:
        consumer_id = self.consumer_id(plugin_id, component_id, instance_ref, config_fingerprint)
        with self.process_state.lock:
            host = self.process_state.processes.get(consumer_id)
            if host is not None:
                host.stop()
                self.process_state.processes.pop(consumer_id, None)
            else:
                self.managed_component_runtime.stop_service_dependencies(
                    plugin_id, component_id, instance_ref, config_fingerprint
                )

    def begin_package_mutation(self, plugin_id: str) -> None:
        """Block activation and stop all current connections/children before mutation."""
        self.process_state.begin_mutation(plugin_id)
        try:
            self.stop_plugin(plugin_id)
        except Exception:
            self.process_state.end_mutation(plugin_id)
            raise

    def end_package_mutation(self, plugin_id: str) -> None:
        """Release a previously acquired package-mutation barrier."""
        self.process_state.end_mutation(plugin_id)

    @contextmanager
    def mutation_guard(self, plugin_id: str):
        self.begin_package_mutation(plugin_id)
        try:
            yield
        finally:
            self.end_package_mutation(plugin_id)

    def stop_plugin(self, plugin_id: str) -> None:
        """Stop protocol sessions and all remaining child processes for a package."""
        if self.connection_manager is not None:
            self.connection_manager.stop_plugin(plugin_id)
        self.stop_plugin_processes(plugin_id)

    def has_active_process(self, plugin_id: str, component_id: str) -> bool:
        """Return whether any immutable instance of this Integration is alive."""
        prefix = f"{plugin_id}/{component_id}/"
        with self.process_state.lock:
            for consumer_id, host in self.process_state.processes.items():
                if not consumer_id.startswith(prefix):
                    continue
                process = getattr(host, "process", None)
                if process is not None and process.poll() is None:
                    return True
        return False

    def stop_plugin_processes(self, plugin_id: str) -> None:
        prefix = f"{plugin_id}/"
        with self.process_state.lock:
            consumer_ids = [
                key for key in self.process_state.processes
                if key.startswith(prefix)
            ]
            for consumer_id in consumer_ids:
                host = self.process_state.processes.get(consumer_id)
                if host is not None:
                    host.stop()
                    self.process_state.processes.pop(consumer_id, None)

    def stop_all(self) -> None:
        with self.process_state.lock:
            hosts = list(self.process_state.processes.items())
            errors = []
            for consumer_id, host in hosts:
                try:
                    host.stop()
                    self.process_state.processes.pop(consumer_id, None)
                except Exception as exc:
                    errors.append(f"{consumer_id}: {exc}")
            if errors:
                raise RuntimeError("; ".join(errors))


__all__ = [
    "IntegrationComponentCatalog",
    "IntegrationCredentialStoreState",
    "IntegrationProcessRuntime",
]
