"""API-independent lifecycle coordinator for Toolbox component runtimes.

The coordinator owns component activation state and ordering. Chat selection and
manifest resolution remain narrow host callbacks because they are application
catalogue concerns; Integration and package processes remain owned by their
existing runtime services.
"""
from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from typing import Any

from .components import ComponentRef
from .integrations import IntegrationInstanceRef, IntegrationInUseError
from .integration_config import IntegrationConfigError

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
        build_component_catalog: Callable[[], Any] | None = None,
        get_auto_start_enabled: Callable[[], bool] | None = None,
        get_plugin_config: Callable[[str], Mapping[str, Any]] | None = None,
        review_tool_availability: Callable[[str, str], Mapping[str, Any]] | None = None,
        start_tool_components: Callable[..., Any] | None = None,
        tool_operations_lock: Any | None = None,
        active_tool_operations: dict[str, dict[str, Any]] | None = None,
        force_shutdown_components: set[ComponentRef] | None = None,
        force_quit_tool_operation: Callable[[str, str], Any] | None = None,
        read_tool_event: Callable[[str], Mapping[str, Any] | None] | None = None,
        stop_integration_connection: Callable[[str, str], Any] | None = None,
        stop_package_components: Callable[[str], dict[str, Any]] | None = None,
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
        self.build_component_catalog = build_component_catalog or (
            lambda: (_ for _ in ()).throw(RuntimeError("Component catalog is unavailable."))
        )
        self.get_auto_start_enabled = get_auto_start_enabled or (lambda: False)
        self.get_plugin_config = get_plugin_config or (lambda _plugin_id: {})
        self.review_tool_availability = review_tool_availability or (
            lambda _plugin_id, _component_id: {}
        )
        self.start_tool_components = start_tool_components or self.start_plugin_components
        self.tool_operations_lock = tool_operations_lock or threading.RLock()
        self.active_tool_operations = active_tool_operations if active_tool_operations is not None else {}
        self.force_shutdown_components = force_shutdown_components if force_shutdown_components is not None else set()
        self.force_quit_tool_operation = force_quit_tool_operation or (
            lambda _conversation_id, _operation_id: (_ for _ in ()).throw(
                RuntimeError("Tool operation Force Quit is unavailable.")
            )
        )
        self.read_tool_event = read_tool_event
        self.stop_integration_connection = stop_integration_connection or (
            lambda plugin_id, component_id: self.integration_connections.stop(plugin_id, component_id)
        )
        self.stop_package_components = stop_package_components or self.stop_plugin_components
        self.component_plugins_started: set[str] = set()
        self.component_plugin_start_failures: dict[str, str] = {}
        self.component_service_consumers_started: set[tuple[str, str]] = set()

    def force_shutdown_plugin_components(self, plugin_id: str) -> dict[str, Any]:
        """Interrupt active dependent Tool operations, then stop one package.

        The dependency graph is resolved from installed manifests. Only active
        operations whose Tool component depends (directly or transitively) on a
        component in the target package are eligible for interruption. Shared
        native package processes are treated as one process scope: if stopping
        one affected operation would also terminate an unrelated active Tool
        operation in that package, the request fails closed before any process
        is interrupted.
        """
        discovery = self.discover_plugins(self.registry, self.plugin_root)
        installed = next(
            (item for item in discovery.plugins
             if item.status == "installed" and item.entry.plugin_id == plugin_id),
            None,
        )
        if installed is None or not isinstance(installed.manifest, dict):
            raise RuntimeError("Installed plugin manifest is unavailable.")
        raw_components = installed.manifest.get("components", [])
        targets = {
            ComponentRef(plugin_id, item["id"])
            for item in raw_components
            if isinstance(item, dict) and isinstance(item.get("id"), str)
        }
        if not targets:
            raise RuntimeError("Plugin declares no executable components to shut down.")

        catalog = self.build_component_catalog()
        reverse_dependencies: dict[ComponentRef, set[ComponentRef]] = {}
        for record in catalog.components:
            for dependency in record.dependencies:
                reverse_dependencies.setdefault(dependency, set()).add(record.ref)
        affected = set(targets)
        pending = list(sorted(targets))
        while pending:
            dependency = pending.pop()
            for dependant in sorted(reverse_dependencies.get(dependency, ())):
                if dependant not in affected:
                    affected.add(dependant)
                    pending.append(dependant)

        lock = self.tool_operations_lock
        with lock:
            barriers = self.force_shutdown_components
            overlap = barriers.intersection(affected)
            if overlap:
                raise RuntimeError("A Force Shutdown is already in progress for a dependent component.")
            barriers.update(affected)
            active_snapshot = {
                operation_id: dict(active)
                for operation_id, active in self.active_tool_operations.items()
                if ComponentRef(active.get("plugin_id", ""), active.get("component_id", "")) in affected
            }
            all_active = {
                operation_id: dict(active)
                for operation_id, active in self.active_tool_operations.items()
            }

        try:
            affected_ids = set(active_snapshot)
            process_owners: dict[str, str] = {}
            for operation_id, active in active_snapshot.items():
                process_identity = active.get("process_identity")
                if isinstance(process_identity, str) and process_identity:
                    previous = process_owners.get(process_identity)
                    if previous is not None:
                        raise RuntimeError(
                            "Force Shutdown cannot safely interrupt multiple active Tool operations "
                            f"sharing execution process {process_identity}: {previous}, {operation_id}"
                        )
                    process_owners[process_identity] = operation_id
            for operation_id, active in active_snapshot.items():
                if not callable(active.get("force_quit")):
                    raise RuntimeError(
                        f"Dependent Tool operation {operation_id} cannot be force-quit safely."
                    )
                if active.get("process_scope") == "plugin":
                    unrelated = [
                        other_id for other_id, other in all_active.items()
                        if other.get("plugin_id") == active.get("plugin_id")
                        and other_id not in affected_ids
                        and other.get("process_scope") == "plugin"
                    ]
                    if unrelated:
                        raise RuntimeError(
                            "Force Shutdown would interrupt unrelated active Tool operations "
                            f"in shared package runtime {active.get('plugin_id')}: "
                            + ", ".join(sorted(unrelated))
                        )

            force_quit_requested: list[str] = []
            deadline = time.monotonic() + 30.0
            for operation_id, active in active_snapshot.items():
                ready = active.get("ready")
                completed = active.get("completed")
                if not isinstance(ready, threading.Event) or not isinstance(completed, threading.Event):
                    raise RuntimeError(
                        f"Dependent Tool operation {operation_id} has no lifecycle signals; cleanup is uncertain."
                    )
                remaining = max(0.0, deadline - time.monotonic())
                if not ready.wait(timeout=remaining):
                    raise RuntimeError(
                        f"Dependent Tool operation {operation_id} did not reach dispatch or completion; shutdown was not continued."
                    )
                if completed.is_set():
                    continue
                try:
                    self.force_quit_tool_operation(
                        active.get("conversation_id", ""), operation_id
                    )
                    force_quit_requested.append(operation_id)
                except Exception as exc:
                    if getattr(exc, "code", None) == "tool_operation_force_quit_pending":
                        force_quit_requested.append(operation_id)
                    elif getattr(exc, "code", None) == "tool_operation_not_active":
                        if isinstance(completed, threading.Event) and completed.is_set():
                            continue
                        raise RuntimeError(
                            f"Dependent Tool operation {operation_id} changed during Force Shutdown."
                        ) from exc
                    else:
                        raise RuntimeError(
                            f"Dependent Tool operation {operation_id} could not be interrupted: {exc}"
                        ) from exc

            for operation_id, active in active_snapshot.items():
                completed = active.get("completed")
                if not isinstance(completed, threading.Event):
                    raise RuntimeError(
                        f"Dependent Tool operation {operation_id} has no completion signal; cleanup is uncertain."
                    )
                remaining = max(0.0, deadline - time.monotonic())
                if not completed.wait(timeout=remaining):
                    raise RuntimeError(
                        f"Dependent Tool operation {operation_id} did not finish cleanup; shutdown was not continued."
                    )

            terminal_statuses: dict[str, str] = {}
            if active_snapshot:
                if self.read_tool_event is None:
                    raise RuntimeError(
                        "Persistent conversation history is required to confirm dependent Tool interruption."
                    )
                while True:
                    pending_events: list[str] = []
                    for operation_id in active_snapshot:
                        if operation_id in terminal_statuses:
                            continue
                        try:
                            event = self.read_tool_event(operation_id)
                        except Exception as exc:
                            raise RuntimeError(
                                f"Could not verify terminal state for dependent Tool operation {operation_id}."
                            ) from exc
                        status = event.get("status") if isinstance(event, dict) else None
                        if status in {"completed", "failed", "cancelled", "interrupted"}:
                            terminal_statuses[operation_id] = status
                        elif status == "running":
                            pending_events.append(operation_id)
                        else:
                            raise RuntimeError(
                                f"Dependent Tool operation {operation_id} reached unexpected state {status!r}."
                            )
                    if not pending_events:
                        break
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise RuntimeError(
                            "Dependent Tool operations did not persist terminal outcomes before the shutdown deadline: "
                            + ", ".join(pending_events)
                        )
                    time.sleep(min(0.05, remaining))

            interrupted = [
                operation_id for operation_id, status in terminal_statuses.items()
                if status == "interrupted"
            ]
            completed_operations = [
                operation_id for operation_id, status in terminal_statuses.items()
                if status == "completed"
            ]
            stopped_dependents: list[str] = []
            for ref in sorted(affected - targets):
                resolution = catalog.get(ref)
                if resolution is None or resolution.component.component_type != "integration":
                    continue
                self.stop_integration_connection(ref.plugin_id, ref.component_id)
                self.stop_service_dependencies(ref.plugin_id, ref.component_id)
                self.component_service_consumers_started.discard(
                    (ref.plugin_id, ref.component_id)
                )
                stopped_dependents.append(f"{ref.plugin_id}/{ref.component_id}")

            result = self.stop_package_components(plugin_id)
            result["force_shutdown"] = True
            result["interrupted_operations"] = interrupted
            result["completed_operations"] = completed_operations
            result["force_quit_requested_operations"] = force_quit_requested
            result["stopped_dependent_integrations"] = stopped_dependents
            return result
        finally:
            with lock:
                self.force_shutdown_components.difference_update(affected)


    def tool_dependency_review(
        self,
        plugin_id: str,
        component_id: str,
        tool: Mapping[str, Any],
        conversation_id: str | None,
    ) -> dict[str, Any]:
        """Resolve dependency graph and required Integration selection for one scope."""
        raw_dependencies = tool.get("dependencies", [])
        if not raw_dependencies:
            return {
                "ready": True,
                "selection_ready": True,
                "selection_required": False,
                "details": [],
            }
        try:
            catalog = self.build_component_catalog()
        except Exception:
            logger.warning(
                "Could not resolve live component dependencies for Tool %s/%s",
                plugin_id,
                component_id,
                exc_info=True,
            )
            return {
                "ready": False,
                "activation_ready": False,
                "selection_ready": False,
                "selection_required": False,
                "selection_status": "not_required",
                "details": [{
                    "status": "unavailable",
                    "error": "component_catalog_unavailable",
                    "blockers": [],
                }],
            }

        tool_ref = ComponentRef(plugin_id, component_id)
        tool_resolution = catalog.get(tool_ref)
        if tool_resolution is None:
            return {
                "ready": False,
                "activation_ready": False,
                "selection_ready": False,
                "selection_required": False,
                "selection_status": "not_required",
                "details": [{
                    "plugin_id": plugin_id,
                    "component_id": component_id,
                    "status": "missing",
                    "error": "tool_component_missing",
                    "blockers": [],
                }],
            }

        def describe_component(
            ref: ComponentRef,
            parent_tool: ComponentRef,
            ancestors: frozenset[ComponentRef],
            depth: int = 0,
        ) -> dict[str, Any]:
            resolution = catalog.get(ref)
            if resolution is None:
                return {
                    "plugin_id": ref.plugin_id,
                    "component_id": ref.component_id,
                    "name": ref.component_id,
                    "type": "unknown",
                    "status": "missing",
                    "error": "dependency_missing",
                    "blockers": [],
                }
            record = resolution.component
            item: dict[str, Any] = {
                "plugin_id": ref.plugin_id,
                "component_id": ref.component_id,
                "name": record.component_name,
                "type": record.component_type,
                "status": resolution.status,
                "error": resolution.error,
                "blockers": [],
            }
            if ref in ancestors or depth >= 16:
                item["status"] = "blocked"
                item["error"] = "dependency_cycle" if ref in ancestors else "dependency_depth_exceeded"
                return item

            if record.component_type == "integration":
                try:
                    selection = self.integration_config_store.resolve_selection(
                        catalog,
                        tool=parent_tool,
                        integration=ref,
                        chat_id=conversation_id,
                    )
                    item["selection"] = {
                        "status": selection.status,
                        "source": selection.source,
                        "instance_id": (
                            selection.selected.instance_id
                            if selection.selected is not None else None
                        ),
                        "error": selection.error,
                    }
                except (IntegrationConfigError, IntegrationInUseError) as exc:
                    item["selection"] = {
                        "status": "unavailable",
                        "source": None,
                        "instance_id": None,
                        "error": str(exc),
                    }

            next_parent_tool = ref if record.component_type == "tool" else parent_tool
            next_ancestors = ancestors | {ref}
            item["blockers"] = [
                describe_component(dependency, next_parent_tool, next_ancestors, depth + 1)
                for dependency in record.dependencies
            ]
            return item

        details = [
            describe_component(dependency, tool_ref, frozenset({tool_ref}))
            for dependency in tool_resolution.component.dependencies
        ]

        def component_ready(item: Mapping[str, Any]) -> bool:
            return item.get("status") == "ready" and all(
                component_ready(blocker)
                for blocker in item.get("blockers", [])
                if isinstance(blocker, Mapping)
            )

        def component_activation_ready(item: Mapping[str, Any]) -> bool:
            if item.get("status") == "ready":
                return True
            if item.get("type") == "service" and item.get("error") == "service_not_running":
                return True
            blockers = [
                blocker for blocker in item.get("blockers", [])
                if isinstance(blocker, Mapping)
            ]
            return (
                item.get("status") == "blocked"
                and item.get("error") is None
                and bool(blockers)
                and all(component_activation_ready(blocker) for blocker in blockers)
            )

        activation_ready = (
            tool_resolution.status == "ready"
            or (
                tool_resolution.status == "blocked"
                and tool_resolution.error is None
                and bool(details)
                and all(component_activation_ready(item) for item in details)
            )
        )

        def selection_ready(item: Mapping[str, Any]) -> bool:
            selection = item.get("selection")
            return (
                (
                    not isinstance(selection, Mapping)
                    or selection.get("status") == "selected"
                )
                and all(
                    selection_ready(blocker)
                    for blocker in item.get("blockers", [])
                    if isinstance(blocker, Mapping)
                )
            )

        def selection_required(item: Mapping[str, Any]) -> bool:
            return (
                isinstance(item.get("selection"), Mapping)
                or any(
                    selection_required(blocker)
                    for blocker in item.get("blockers", [])
                    if isinstance(blocker, Mapping)
                )
            )

        def collect_selection_statuses(item: Mapping[str, Any]) -> list[str]:
            selection = item.get("selection")
            statuses = (
                [selection.get("status", "unavailable")]
                if isinstance(selection, Mapping) else []
            )
            for blocker in item.get("blockers", []):
                if isinstance(blocker, Mapping):
                    statuses.extend(collect_selection_statuses(blocker))
            return statuses

        all_selection_statuses = [
            status
            for item in details
            for status in collect_selection_statuses(item)
        ]
        if not all_selection_statuses:
            selection_status = "not_required"
        elif "blocked" in all_selection_statuses:
            selection_status = "blocked"
        elif any(status in {"unavailable", "invalid_selection"} for status in all_selection_statuses):
            selection_status = "unavailable"
        elif "selection_required" in all_selection_statuses:
            selection_status = "selection_required"
        else:
            selection_status = "selected"

        return {
            "ready": tool_resolution.status == "ready" and all(
                component_ready(item) for item in details
            ),
            "activation_ready": activation_ready,
            "selection_ready": all(selection_ready(item) for item in details),
            "selection_required": any(selection_required(item) for item in details),
            "selection_status": selection_status,
            "details": details,
        }

    def start_auto_start_tools(self) -> None:
        """Activate each installed package with an Auto-start Tool preference.

        Each opted-in Tool starts its required Service dependencies and globally
        selected managed Integration instance. A failed dependency chain is
        reported and isolated so other opted-in Tools and packages can still start.
        """
        logger.info("Checking Toolbox automatic startup preferences")
        try:
            auto_start_enabled = self.get_auto_start_enabled()
        except Exception:
            logger.exception("Could not read the global Toolbox Auto-start setting; skipping automatic startup")
            return
        if not auto_start_enabled:
            logger.info("Toolbox automatic startup is disabled by its master switch")
            return
        logger.info("Toolbox automatic startup master switch is enabled")

        try:
            discovery = self.discover_plugins(self.registry, self.plugin_root)
        except Exception:
            logger.exception("Could not discover installed plugins for automatic startup")
            return
        logger.info(
            "Tool Auto-start discovered %d plugin installation(s) from %s",
            len(discovery.plugins), self.plugin_root,
        )

        eligible_count = 0
        started_tool_count = 0
        for plugin in discovery.plugins:
            if plugin.status != "installed" or not isinstance(plugin.manifest, dict):
                logger.info(
                    "Skipping plugin installation %s during Auto-start (discovery status: %s)",
                    getattr(getattr(plugin, "entry", None), "plugin_id", "<unknown>"),
                    getattr(plugin, "status", "<unknown>"),
                )
                continue
            plugin_id = plugin.entry.plugin_id
            components = plugin.manifest.get("components")
            if not isinstance(components, list):
                logger.info("Skipping plugin %s during Auto-start: manifest has no components list", plugin_id)
                continue
            tool_ids = {
                component.get("id")
                for component in components
                if isinstance(component, dict)
                and component.get("type") == "tool"
                and isinstance(component.get("id"), str)
            }
            if not tool_ids:
                logger.info("Skipping plugin %s during Auto-start: no Tool components declared", plugin_id)
                continue
            eligible_count += 1

            try:
                config = self.get_plugin_config(plugin_id)
            except Exception:
                logger.exception(
                    "Could not read Auto-start preferences for plugin %s; skipping it",
                    plugin_id,
                )
                continue
            preferences = config.get("bettervramd_auto_start_tools") if isinstance(config, dict) else None
            enabled_tool_ids: list[str] = []
            for component_id in sorted(tool_ids):
                auto_start_preference = (
                    isinstance(preferences, dict)
                    and preferences.get(component_id) is True
                )
                try:
                    # Tool availability is installation-scoped. The service
                    # resolves the current installation identity; reading the
                    # store directly with its default identity silently treats
                    # every non-default installation as globally disabled.
                    availability = self.review_tool_availability(
                        plugin_id, component_id
                    )
                    globally_enabled = (
                        isinstance(availability, Mapping)
                        and availability.get("global_enabled") is True
                    )
                except Exception:
                    logger.exception(
                        "Could not resolve global Tool availability for Auto-start: %s/%s",
                        plugin_id, component_id,
                    )
                    continue
                logger.info(
                    "Tool Auto-start preference for %s/%s: auto_start=%s global_enabled=%s",
                    plugin_id, component_id, auto_start_preference, globally_enabled,
                )
                if auto_start_preference and globally_enabled:
                    enabled_tool_ids.append(component_id)
            if not enabled_tool_ids:
                logger.info(
                    "Plugin %s has no globally enabled Tool components marked for Auto-start (declared: %s)",
                    plugin_id, sorted(tool_ids),
                )
                continue
            logger.info(
                "Plugin %s has Auto-start enabled for Tool component(s): %s",
                plugin_id, enabled_tool_ids,
            )

            failures: list[str] = []
            for component_id in enabled_tool_ids:
                try:
                    self.start_tool_components(
                        plugin_id, tool_component_ids=[component_id]
                    )
                except Exception as exc:
                    detail = str(exc).strip() or type(exc).__name__
                    failures.append(f"{component_id}: {detail}")
                    logger.exception(
                        "Auto-start failed for Tool %s/%s; continuing with other Tools",
                        plugin_id, component_id,
                    )
                else:
                    started_tool_count += 1
                    logger.info(
                        "Auto-started Tool %s/%s with its selected Integration chain",
                        plugin_id, component_id,
                    )
            failure_store = getattr(self, "component_plugin_start_failures", None)
            if not isinstance(failure_store, dict):
                failure_store = {}
                self.component_plugin_start_failures = failure_store
            if failures:
                failure_store[plugin_id] = "Auto-start failures: " + "; ".join(failures)
            else:
                failure_store.pop(plugin_id, None)

        logger.info(
            "Toolbox automatic startup check complete: %d plugin(s) with Tools, %d Tool component(s) activated",
            eligible_count, started_tool_count,
        )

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
        # Stopping the managed Integration connection already releases
        # its exact Service dependency lease through IntegrationProcessRuntime.
        # Do not release it a second time here; only reconcile the logical
        # component-start bookkeeping after every connection has stopped.
        for target_plugin, target_component in targets:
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
