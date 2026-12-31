"""API-independent lifecycle coordinator for Toolbox component runtimes.

The coordinator owns component activation state and ordering. Chat selection and
manifest resolution remain narrow host callbacks because they are application
catalogue concerns; Integration and package processes remain owned by their
existing runtime services.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping
from typing import Any

from .components import ComponentRef
from .integrations import IntegrationInstanceRef

logger = logging.getLogger(__name__)


class ToolboxApplicationRuntime:
    """Coordinate Tool package activation and its Integration/Service chain."""

    def __init__(
        self,
        *,
        registry: Any,
        plugin_root: Any,
        plugin_runtime: Any,
        integration_process_runtime: Any,
        integration_adapters: Any,
        integration_connections: Any,
        integration_config_store: Any,
        start_service_dependencies: Callable[[str, str], Any],
        stop_service_dependencies: Callable[[str, str], Any],
        resolve_tool_integration_instance: Callable[..., Any],
        resolve_plugin_manifest: Callable[[str], Mapping[str, Any]],
        discover_plugins: Callable[[Any, Any], Any],
    ) -> None:
        self.registry = registry
        self.plugin_root = plugin_root
        self.plugin_runtime = plugin_runtime
        self.integration_process_runtime = integration_process_runtime
        self.integration_adapters = integration_adapters
        self.integration_connections = integration_connections
        self.integration_config_store = integration_config_store
        self.start_service_dependencies = start_service_dependencies
        self.stop_service_dependencies = stop_service_dependencies
        self.resolve_tool_integration_instance = resolve_tool_integration_instance
        self.resolve_plugin_manifest = resolve_plugin_manifest
        self.discover_plugins = discover_plugins
        self.component_plugins_started: set[str] = set()
        self.component_plugin_start_failures: dict[str, str] = {}
        self.component_service_consumers_started: set[tuple[str, str]] = set()

    def plugin_component_integrations(
        self, plugin_id: str, manifest: Mapping[str, Any]
    ) -> list[tuple[str, str]]:
        """Resolve the unique Integrations exposed by a package's Tools."""
        components = manifest.get("components", [])
        if not isinstance(components, list):
            raise RuntimeError("Installed plugin has no valid component list.")
        targets: set[tuple[str, str]] = set()
        for component in components:
            if not isinstance(component, dict) or component.get("type") != "tool":
                continue
            for action in component.get("actions", []):
                if not isinstance(action, dict):
                    continue
                integration = action.get("integration")
                if not isinstance(integration, dict):
                    continue
                target_plugin = integration.get("plugin_id")
                target_component = integration.get("component_id")
                if not isinstance(target_plugin, str) or not isinstance(target_component, str):
                    raise RuntimeError("Tool declares an invalid Integration target.")
                targets.add((target_plugin, target_component))
        return sorted(targets)

    def start_plugin_components(
        self,
        plugin_id: str,
        *,
        tool_component_ids: list[str] | None = None,
        conversation_id: str | None = None,
        integration_selections: list[dict[str, str]] | None = None,
    ) -> dict[str, Any]:
        """Start selected Tool components and their complete dependency chains."""
        discovery = self.discover_plugins(self.registry, self.plugin_root)
        installed = next(
            (item for item in discovery.plugins
             if item.status == "installed" and item.entry.plugin_id == plugin_id),
            None,
        )
        if installed is None or not isinstance(installed.manifest, dict):
            raise RuntimeError("Installed plugin manifest is unavailable.")
        manifest = installed.manifest
        has_package_runtime = isinstance(manifest.get("runtime"), dict)

        components = manifest.get("components", [])
        if not isinstance(components, list):
            raise RuntimeError("Installed plugin has no valid component list.")
        available_tools = {
            item.get("id"): item for item in components
            if isinstance(item, dict) and item.get("type") == "tool"
            and isinstance(item.get("id"), str)
        }
        selected_tool_ids = (
            sorted(available_tools)
            if tool_component_ids is None
            else sorted(set(tool_component_ids))
        )
        if not selected_tool_ids or any(item not in available_tools for item in selected_tool_ids):
            raise RuntimeError("The requested Tool components are not installed.")

        tool_targets: list[tuple[str, str, str, str]] = []
        for tool_id in selected_tool_ids:
            actions = available_tools[tool_id].get("actions", [])
            for action in actions if isinstance(actions, list) else []:
                integration = action.get("integration") if isinstance(action, dict) else None
                if not isinstance(integration, dict):
                    continue
                target_plugin = integration.get("plugin_id")
                target_component = integration.get("component_id")
                if not isinstance(target_plugin, str) or not isinstance(target_component, str):
                    raise RuntimeError("Tool declares an invalid Integration target.")
                tool_targets.append((tool_id, target_plugin, target_component, str(integration.get("tool", ""))))
        if not tool_targets:
            raise RuntimeError("Selected Tool components declare no executable Integration.")

        selection_overrides: dict[tuple[str, str, str, str], str] = {}
        for item in integration_selections or []:
            if not isinstance(item, dict):
                raise RuntimeError("Pending Integration selection is invalid.")
            key = (
                item.get("tool_plugin_id"),
                item.get("tool_component_id"),
                item.get("integration_plugin_id"),
                item.get("integration_component_id"),
            )
            instance_id = item.get("instance_id")
            if (
                key[0] != plugin_id
                or any(not isinstance(value, str) or not value for value in key)
                or not isinstance(instance_id, str) or not instance_id
                or key in selection_overrides
            ):
                raise RuntimeError("Pending Integration selection is invalid.")
            selection_overrides[key] = instance_id

        service_targets = sorted({(target_plugin, target_component)
                                  for _, target_plugin, target_component, _ in tool_targets})
        started_service_consumers: list[tuple[str, str]] = []
        started_connections: list[tuple[str, str, IntegrationInstanceRef, str]] = []
        component_results: dict[tuple[str, str, str], dict[str, Any]] = {}
        try:
            # Provider Services must be started before Integration readiness is resolved.
            for target_plugin, target_component in service_targets:
                consumer = (target_plugin, target_component)
                was_started = consumer in self.component_service_consumers_started
                self.start_service_dependencies(target_plugin, target_component)
                if not was_started:
                    started_service_consumers.append(consumer)

            for tool_id, target_plugin, target_component, operation in tool_targets:
                catalog, instance_ref = self.resolve_tool_integration_instance(
                    tool_plugin_id=plugin_id,
                    tool_component_id=tool_id,
                    integration_plugin_id=target_plugin,
                    integration_component_id=target_component,
                    conversation_id=conversation_id,
                    instance_override_id=selection_overrides.get(
                        (plugin_id, tool_id, target_plugin, target_component)
                    ),
                )
                target_manifest = self.resolve_plugin_manifest(target_plugin)
                target_components = target_manifest.get("components", [])
                target = next(
                    (item for item in target_components if isinstance(item, dict)
                     and item.get("id") == target_component
                     and item.get("type") == "integration"),
                    None,
                )
                if target is None:
                    raise RuntimeError(
                        f"Integration component {target_plugin}/{target_component} is unavailable."
                    )
                adapter_type = target.get("adapter_type", "mcp.stdio")
                registration = self.integration_adapters.resolve(adapter_type)
                if registration.adapter is None:
                    raise RuntimeError(
                        f"Integration adapter {adapter_type!r} has no executable handler."
                    )
                if registration.execution_mode == "managed_process":
                    if adapter_type != "mcp.stdio":
                        raise RuntimeError(
                            f"Managed Integration adapter {adapter_type!r} has no startup contract."
                        )
                    effective_config = self.integration_config_store.resolve_effective_config(
                        catalog, instance_ref, chat_id=conversation_id
                    )
                    fingerprint = self.integration_config_store.effective_config_fingerprint(
                        effective_config
                    )
                    with self.integration_config_store.lease_instance(catalog, instance_ref):
                        connection, created = self.integration_connections.connect_with_status(
                            target_plugin,
                            target_component,
                            instance_ref=instance_ref,
                            config=effective_config,
                            config_fingerprint=fingerprint,
                        )
                    if created:
                        started_connections.append(
                            (target_plugin, target_component, instance_ref, fingerprint)
                        )
                    if operation and not any(
                        item.get("name") == operation for item in connection.tools
                    ):
                        raise RuntimeError(
                            f"Selected Integration {target_plugin}/{target_component} "
                            f"does not provide declared operation {operation!r}."
                        )
                component_results[(target_plugin, target_component, instance_ref.instance_id)] = {
                    "plugin_id": target_plugin,
                    "component_id": target_component,
                    "state": "ready",
                    "activation": "started",
                    "instance_id": instance_ref.instance_id,
                }

            runtime_result = (
                self.plugin_runtime.start(plugin_id) if has_package_runtime else None
            )
        except Exception as exc:
            self.component_plugin_start_failures[plugin_id] = (
                str(exc).strip() or "Tool dependency startup failed."
            )
            for target_plugin, target_component, instance_ref, fingerprint in reversed(started_connections):
                try:
                    self.integration_connections.stop(
                        target_plugin,
                        target_component,
                        instance_ref=instance_ref,
                        config_fingerprint=fingerprint,
                    )
                except Exception:
                    logger.exception(
                        "Could not roll back Integration startup for %s/%s/%s",
                        target_plugin, target_component, instance_ref.instance_id,
                    )
            for target_plugin, target_component in reversed(started_service_consumers):
                try:
                    self.stop_service_dependencies(target_plugin, target_component)
                except Exception:
                    logger.exception(
                        "Could not roll back Service dependencies for %s/%s",
                        target_plugin, target_component,
                    )
                finally:
                    self.component_service_consumers_started.discard(
                        (target_plugin, target_component)
                    )
            if isinstance(exc, RuntimeError):
                raise
            raise RuntimeError(
                f"Tool dependency startup failed: {str(exc).strip() or type(exc).__name__}"
            ) from exc

        self.component_plugins_started.add(plugin_id)
        self.component_service_consumers_started.update(service_targets)
        self.component_plugin_start_failures.pop(plugin_id, None)
        result = {
            "plugin_id": plugin_id,
            "state": "running",
            "components": list(component_results.values()),
        }
        if runtime_result is not None:
            result["runtime"] = runtime_result
        return result

    def stop_plugin_components(self, plugin_id: str) -> dict[str, Any]:
        """Stop the package runtime before Integration children and Service leases."""
        discovery = self.discover_plugins(self.registry, self.plugin_root)
        installed = next(
            (item for item in discovery.plugins
             if item.status == "installed" and item.entry.plugin_id == plugin_id),
            None,
        )
        if installed is None or not isinstance(installed.manifest, dict):
            raise RuntimeError("Installed plugin manifest is unavailable.")
        has_package_runtime = isinstance(installed.manifest.get("runtime"), dict)
        runtime_result = self.plugin_runtime.stop(plugin_id) if has_package_runtime else None
        targets = self.plugin_component_integrations(plugin_id, installed.manifest)
        for target_plugin, target_component in targets:
            self.integration_connections.stop(target_plugin, target_component)
        for target_plugin, target_component in targets:
            self.stop_service_dependencies(target_plugin, target_component)
            self.component_service_consumers_started.discard(
                (target_plugin, target_component)
            )
        self.component_plugins_started.discard(plugin_id)
        self.component_plugin_start_failures.pop(plugin_id, None)
        result = {"plugin_id": plugin_id, "state": "stopped"}
        if runtime_result is not None:
            result["runtime"] = runtime_result
        return result

    def plugin_runtime_snapshot(self) -> dict[str, Any]:
        """Combine package-process state with component Integration activity."""
        snapshot = self.plugin_runtime.snapshot()
        plugins = snapshot.setdefault("plugins", {})
        try:
            discovery = self.discover_plugins(self.registry, self.plugin_root)
        except Exception:
            logger.exception("Could not discover component plugin runtime state")
            return snapshot
        for installed in discovery.plugins:
            if installed.status != "installed" or not isinstance(installed.manifest, dict):
                continue
            plugin_id = installed.entry.plugin_id
            if isinstance(installed.manifest.get("runtime"), dict):
                continue
            try:
                targets = self.plugin_component_integrations(plugin_id, installed.manifest)
            except Exception:
                continue
            active = [
                self.integration_process_runtime.has_active_process(
                    target_plugin, target_component
                )
                for target_plugin, target_component in targets
            ]
            logically_started = plugin_id in self.component_plugins_started
            plugins[plugin_id] = {
                "state": "running" if logically_started or any(active) else "stopped",
                "failure": self.component_plugin_start_failures.get(plugin_id),
                "cleanup_pending": False,
            }
        return snapshot
