"""API-independent composition root for the canonical Toolbox application.

The application object is the shared ownership boundary used by API, CLI and
the future Runtime Owner. Constructing it creates stores and runtime objects,
but does not start package, Integration or Managed Service child processes.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any, Callable

from .toolbox_application_context import ToolboxApplicationContext
from .toolbox_runtime_graph import ToolboxRuntimeGraph, create_toolbox_runtime_graph


@dataclass(slots=True)
class ToolboxApplication:
    """One canonical Toolbox context and its connected runtime graph."""

    context: ToolboxApplicationContext
    runtime_graph: ToolboxRuntimeGraph

    def shutdown(self) -> None:
        """Stop the canonical runtime graph before releasing its host owner."""
        self.runtime_graph.shutdown()


def create_toolbox_application(
    config: Any,
    *,
    conversation_database_provider: Callable[[], Any] | None = None,
    discover_plugins: Callable[[Any, Path], Any] | None = None,
    python_executable: str = sys.executable,
    application_package: str | Path | None = None,
    runtime_roots: tuple[str | Path, ...] | None = None,
) -> ToolboxApplication:
    """Create the owner-neutral Toolbox application without starting children.

    The host supplies only external capabilities that genuinely belong outside
    Toolbox (the durable conversation database and package discovery adapter).
    All stores, policy services and process runtimes are created once here.
    """
    context = ToolboxApplicationContext(
        config,
        discover_plugins=discover_plugins,
        conversation_database_provider=conversation_database_provider,
    )
    resolved_application_package = (
        Path(application_package)
        if application_package is not None
        else Path(__file__).resolve().parents[1]
    )
    resolved_runtime_roots = (
        tuple(Path(root) for root in runtime_roots)
        if runtime_roots is not None
        else tuple(dict.fromkeys((Path(sys.prefix), Path(sys.base_prefix))))
    )
    runtime_graph = create_toolbox_runtime_graph(
        config=config,
        registry=context.registry,
        plugin_root=context.plugin_root,
        installation_state_store=context.installation_state_store,
        integration_config_store=context.integration_config_store,
        credential_store_state=context.credential_store_state,
        sandbox_policy_store=context.sandbox_policy_store,
        plugin_runtime_enabled=bool(getattr(config, "plugin_runtime_enabled", False)),
        python_executable=python_executable,
        application_package=resolved_application_package,
        runtime_roots=resolved_runtime_roots,
        start_service_dependencies=context.start_service_dependencies,
        stop_service_dependencies=context.stop_service_dependencies,
        resolve_tool_integration_instance=context.resolve_tool_integration_instance,
        resolve_plugin_manifest=context.resolve_installed_plugin_manifest,
        discover_plugins=context.discover_installed_plugins,
        get_auto_start_enabled=context.get_auto_start_enabled,
        get_plugin_config=context.get_plugin_config,
        review_tool_availability=context.review_tool_availability,
        tool_operations_lock=context.tool_operation_state.lock,
        active_tool_operations=context.tool_operation_state.active_operations,
        force_shutdown_components=context.tool_operation_state.force_shutdown_components,
        tool_operation_control=context.tool_operation_control,
        stop_integration_connection=context.stop_integration_connection,
        stop_package_components=context.stop_package_components,
    )
    context.bind_runtime_graph(runtime_graph)
    return ToolboxApplication(context=context, runtime_graph=runtime_graph)


__all__ = ["ToolboxApplication", "create_toolbox_application"]
