"""Canonical Toolbox runtime graph construction.

This module assembles the long-lived plugin, Integration, Managed Service and
Toolbox component runtimes from one set of application stores. It is deliberately
independent of the HTTP API: API and future Runtime Owner hosts supply their
application callbacks and consume the same graph object.
"""
from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Mapping

from .integration_adapters import IntegrationAdapterRegistry, MCPStdioIntegrationAdapter
from .integration_process_runtime import (
    IntegrationComponentCatalog,
    IntegrationCredentialStoreState,
    IntegrationProcessRuntime,
)
from .integration_process_state import IntegrationProcessState
from .managed_component_runtime import ManagedComponentRuntime
from .runtime_service import PluginRuntimeService
from .toolbox_application_runtime import ToolboxApplicationRuntime


@dataclass(slots=True)
class ToolboxRuntimeGraph:
    """One coherent set of process runtimes and their shared canonical state."""

    process_state: IntegrationProcessState
    managed_component_runtime: ManagedComponentRuntime
    integration_config_store: Any
    integration_component_catalog: IntegrationComponentCatalog
    integration_process_runtime: IntegrationProcessRuntime
    integration_connections: Any
    integration_adapters: IntegrationAdapterRegistry
    plugin_runtime_service: PluginRuntimeService
    toolbox_application_runtime: ToolboxApplicationRuntime

    def shutdown(self) -> None:
        """Stop all owned child processes in dependency-safe order.

        Tool operations must have drained before shutdown. Package runtimes are
        stopped first so their Service leases are released, then Integration
        sessions/processes, and finally the shared Managed Services. Any
        uncertain child keeps shutdown incomplete so Runtime Owner retains its
        singleton lock and endpoint.
        """
        application_runtime = self.toolbox_application_runtime
        with application_runtime.tool_operations_lock:
            active = dict(application_runtime.active_tool_operations)
            barriers = set(application_runtime.force_shutdown_components)
        if active:
            raise RuntimeError(
                "Cannot shut down Toolbox while Tool operations are active."
            )
        if barriers:
            raise RuntimeError(
                "Cannot shut down Toolbox while Force Shutdown is in progress."
            )

        self.plugin_runtime_service.stop_all()
        snapshot = self.plugin_runtime_service.snapshot()
        for plugin_id in snapshot.get("plugins", {}):
            if self.plugin_runtime_service.is_active(plugin_id):
                raise RuntimeError(
                    f"Plugin runtime process {plugin_id} may still be alive."
                )

        integration_errors: list[str] = []
        try:
            self.integration_connections.stop_all()
        except Exception as exc:
            integration_errors.append(f"Integration sessions: {exc}")
        try:
            self.integration_process_runtime.stop_all()
        except Exception as exc:
            integration_errors.append(f"Integration processes: {exc}")
        with self.process_state.lock:
            remaining_processes = tuple(self.process_state.processes)
        if remaining_processes:
            integration_errors.append(
                "Integration process registry still contains owned child processes: "
                + ", ".join(sorted(remaining_processes))
            )
        if integration_errors:
            raise RuntimeError("; ".join(integration_errors))

        service_runtime = self.managed_component_runtime.service_runtime
        if service_runtime is not None:
            service_runtime.stop_all()


def create_toolbox_runtime_graph(
    *,
    config: Any,
    registry: Any,
    plugin_root: str | Path,
    installation_state_store: Any,
    integration_config_store: Any,
    credential_store_state: IntegrationCredentialStoreState,
    sandbox_policy_store: Any,
    plugin_runtime_enabled: bool,
    python_executable: str = sys.executable,
    application_package: str | Path,
    runtime_roots: tuple[str | Path, ...],
    start_service_dependencies: Callable[[str, str], Any],
    stop_service_dependencies: Callable[[str, str], Any],
    resolve_tool_integration_instance: Callable[..., Any],
    resolve_plugin_manifest: Callable[[str], Mapping[str, Any]],
    discover_plugins: Callable[[Any, Any], Any],
    get_auto_start_enabled: Callable[[], bool],
    get_plugin_config: Callable[[str], Mapping[str, Any]],
    review_tool_availability: Callable[[str, str], Mapping[str, Any]],
    tool_operations_lock: Any,
    active_tool_operations: dict[str, dict[str, Any]],
    force_shutdown_components: set[Any],
    tool_operation_control: Any,
    stop_integration_connection: Callable[[str, str], Any],
    stop_package_components: Callable[[str], dict[str, Any]],
) -> ToolboxRuntimeGraph:
    """Build the complete runtime graph without starting child processes."""
    if type(plugin_runtime_enabled) is not bool:
        raise ValueError("plugin_runtime_enabled must be a boolean.")
    if not callable(getattr(credential_store_state, "get_or_create", None)):
        raise TypeError("credential_store_state must provide get_or_create().")

    canonical_plugin_root = Path(plugin_root)
    canonical_application_package = Path(application_package)
    canonical_runtime_roots = tuple(Path(root) for root in runtime_roots)

    process_state = IntegrationProcessState()
    managed_component_runtime = ManagedComponentRuntime(
        config=config,
        state_store=installation_state_store,
        registry=registry,
        plugin_root=canonical_plugin_root,
        process_lock=process_state.lock,
        consumer_id_factory=IntegrationProcessRuntime.consumer_id,
        python_executable=python_executable,
        application_package=canonical_application_package,
        runtime_roots=canonical_runtime_roots,
    )
    integration_component_catalog = IntegrationComponentCatalog(
        registry=registry,
        plugin_root=canonical_plugin_root,
        state_store=installation_state_store,
        managed_component_runtime=managed_component_runtime,
    )
    integration_process_runtime = IntegrationProcessRuntime(
        process_state=process_state,
        managed_component_runtime=managed_component_runtime,
        config_store=integration_config_store,
        registry=registry,
        plugin_root=canonical_plugin_root,
        state_store=installation_state_store,
        catalog=integration_component_catalog,
        credential_store_state=credential_store_state,
        python_executable=python_executable,
    )
    integration_connections = integration_process_runtime.create_connection_manager()
    integration_adapters = IntegrationAdapterRegistry(
        mcp_adapter=MCPStdioIntegrationAdapter(integration_connections)
    )
    plugin_runtime_service = PluginRuntimeService.from_application(
        enabled=plugin_runtime_enabled,
        registry=registry,
        plugin_root=canonical_plugin_root,
        python_executable=python_executable,
        application_package=canonical_application_package,
        runtime_roots=canonical_runtime_roots,
        data_root=getattr(
            config, "plugin_data_directory",
            Path.home() / ".local/share/vramd/plugin-data",
        ),
        workspace_root=getattr(
            config, "plugin_workspace_directory",
            Path.home() / ".local/share/vramd/plugin-workspaces",
        ),
        cgroup_root=getattr(config, "plugin_cgroup_root", None),
        policy_store=sandbox_policy_store,
    )
    toolbox_application_runtime = ToolboxApplicationRuntime(
        registry=registry,
        plugin_root=canonical_plugin_root,
        plugin_runtime=plugin_runtime_service,
        integration_process_runtime=integration_process_runtime,
        integration_adapters=integration_adapters,
        integration_connections=integration_connections,
        integration_config_store=integration_config_store,
        start_service_dependencies=start_service_dependencies,
        stop_service_dependencies=stop_service_dependencies,
        resolve_tool_integration_instance=lambda **kwargs: (
            resolve_tool_integration_instance(
                catalog=integration_component_catalog.build(),
                **kwargs,
            )
        ),
        resolve_plugin_manifest=resolve_plugin_manifest,
        discover_plugins=discover_plugins,
        build_component_catalog=integration_component_catalog.build,
        get_auto_start_enabled=get_auto_start_enabled,
        get_plugin_config=get_plugin_config,
        review_tool_availability=review_tool_availability,
        tool_operations_lock=tool_operations_lock,
        active_tool_operations=active_tool_operations,
        force_shutdown_components=force_shutdown_components,
        force_quit_tool_operation=tool_operation_control.force_quit_plugin_action,
        read_tool_event=tool_operation_control.read_tool_event,
        stop_integration_connection=stop_integration_connection,
        stop_package_components=stop_package_components,
    )
    return ToolboxRuntimeGraph(
        process_state=process_state,
        managed_component_runtime=managed_component_runtime,
        integration_config_store=integration_config_store,
        integration_component_catalog=integration_component_catalog,
        integration_process_runtime=integration_process_runtime,
        integration_connections=integration_connections,
        integration_adapters=integration_adapters,
        plugin_runtime_service=plugin_runtime_service,
        toolbox_application_runtime=toolbox_application_runtime,
    )
