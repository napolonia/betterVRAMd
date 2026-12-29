"""Deterministic component catalog and dependency readiness resolution.

Consumes validated, read-only plugin discovery snapshots. It never activates
components, starts processes, connects Integrations, or executes code.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .discovery import PluginDiscoveryResult


@dataclass(frozen=True, order=True, slots=True)
class ComponentRef:
    plugin_id: str
    component_id: str


@dataclass(frozen=True, slots=True)
class ComponentRecord:
    ref: ComponentRef
    plugin_name: str
    component_name: str
    component_type: str
    description: str
    integration_type: str | None
    dependencies: tuple[ComponentRef, ...]
    config_schema: dict[str, object] | None = None
    runtime: dict[str, object] | None = None
    adapter_type: str | None = None


@dataclass(frozen=True, slots=True)
class ComponentResolution:
    component: ComponentRecord
    enabled: bool
    status: str
    blockers: tuple[ComponentRef, ...] = ()
    error: str | None = None


@dataclass(frozen=True, slots=True)
class ComponentCatalog:
    """Immutable component inventory and effective global enablement view."""

    components: tuple[ComponentRecord, ...]
    resolutions: tuple[ComponentResolution, ...]

    def get(self, ref: ComponentRef) -> ComponentResolution | None:
        return next((item for item in self.resolutions if item.component.ref == ref), None)


class ComponentCatalogError(ValueError):
    """The discovery snapshot or component enablement input is inconsistent."""


def resolve_components(
    discovery: PluginDiscoveryResult,
    *,
    enabled_components: Iterable[ComponentRef] = (),
    ready_services: Iterable[ComponentRef] = (),
) -> ComponentCatalog:
    """Build the installed component catalog and resolve dependency readiness.

    Only plugins with installed discovery status and a validated manifest are
    included. Components are disabled unless explicitly enabled. A component
    is ready only when it is enabled and every dependency is also ready. A
    Service additionally requires its reference in ready_services, supplied
    from the application-owned runtime health snapshot. Missing, broken,
    disabled, unready, and cyclic dependencies block dependants.

    This is a pure snapshot calculation. It never changes plugin state or
    starts a runtime.
    """
    enabled = set(enabled_components)
    if any(not isinstance(ref, ComponentRef) for ref in enabled):
        raise ComponentCatalogError("enabled_components must contain ComponentRef values")
    ready = set(ready_services)
    if any(not isinstance(ref, ComponentRef) for ref in ready):
        raise ComponentCatalogError("ready_services must contain ComponentRef values")

    records: dict[ComponentRef, ComponentRecord] = {}
    for plugin in discovery.plugins:
        if plugin.status != "installed" or not isinstance(plugin.manifest, dict):
            continue
        plugin_id = plugin.entry.plugin_id
        plugin_meta = plugin.manifest.get("plugin", {})
        plugin_name = plugin_meta.get("name", plugin_id) if isinstance(plugin_meta, dict) else plugin_id
        raw_components = plugin.manifest.get("components", [])
        if not isinstance(raw_components, list):
            raise ComponentCatalogError(f"Validated manifest for {plugin_id} has invalid components")
        for raw in raw_components:
            if not isinstance(raw, dict):
                raise ComponentCatalogError(f"Validated manifest for {plugin_id} has an invalid component")
            component_id = raw.get("id")
            component_type = raw.get("type")
            if not isinstance(component_id, str) or component_type not in ("tool", "integration", "service"):
                raise ComponentCatalogError(f"Validated manifest for {plugin_id} has an invalid component identity")
            ref = ComponentRef(plugin_id, component_id)
            if ref in records:
                raise ComponentCatalogError(f"Duplicate component reference: {plugin_id}/{component_id}")
            raw_dependencies = raw.get("dependencies", [])
            if not isinstance(raw_dependencies, list):
                raise ComponentCatalogError(f"Validated manifest for {plugin_id} has invalid dependencies")
            dependencies: list[ComponentRef] = []
            for dependency in raw_dependencies:
                if not isinstance(dependency, dict):
                    raise ComponentCatalogError(f"Validated manifest for {plugin_id} has an invalid dependency")
                dep_plugin = dependency.get("plugin_id")
                dep_component = dependency.get("component_id")
                if not isinstance(dep_plugin, str) or not isinstance(dep_component, str):
                    raise ComponentCatalogError(f"Validated manifest for {plugin_id} has an invalid dependency reference")
                dependencies.append(ComponentRef(dep_plugin, dep_component))
            records[ref] = ComponentRecord(
                ref=ref,
                plugin_name=plugin_name,
                component_name=raw.get("name", component_id),
                component_type=component_type,
                description=raw.get("description", ""),
                integration_type=raw.get("integration_type") if component_type == "integration" else None,
                dependencies=tuple(sorted(dependencies)),
                config_schema=raw.get("config_schema") if component_type == "integration" else None,
                runtime=raw.get("runtime") if component_type in ("integration", "service") else None,
                adapter_type=raw.get("adapter_type", "mcp.stdio") if component_type == "integration" else None,
            )

    unknown_enabled = enabled - records.keys()
    if unknown_enabled:
        first = sorted(unknown_enabled)[0]
        raise ComponentCatalogError(
            f"Cannot enable unknown or unavailable component: {first.plugin_id}/{first.component_id}"
        )

    unknown_ready = ready - records.keys()
    if unknown_ready:
        first = sorted(unknown_ready)[0]
        raise ComponentCatalogError(
            f"Cannot mark unknown or unavailable Service ready: {first.plugin_id}/{first.component_id}"
        )
    non_service_ready = {
        ref for ref in ready if records[ref].component_type != "service"
    }
    if non_service_ready:
        first = sorted(non_service_ready)[0]
        raise ComponentCatalogError(
            f"Only Service components can be marked runtime-ready: {first.plugin_id}/{first.component_id}"
        )

    disabled_ready = ready - enabled
    if disabled_ready:
        first = sorted(disabled_ready)[0]
        raise ComponentCatalogError(
            f"Disabled Service cannot be marked runtime-ready: {first.plugin_id}/{first.component_id}"
        )

    # Iterative graph traversal avoids Python recursion limits for valid
    # manifests spread across the maximum number of installed plugins.
    cycle_nodes: set[ComponentRef] = set()
    visited: set[ComponentRef] = set()
    for root in sorted(records):
        if root in visited:
            continue
        path: list[ComponentRef] = [root]
        positions: dict[ComponentRef, int] = {root: 0}
        visited.add(root)
        stack: list[tuple[ComponentRef, object]] = [
            (root, iter(dep for dep in records[root].dependencies if dep in records))
        ]
        while stack:
            current, dependencies = stack[-1]
            try:
                dependency = next(dependencies)
            except StopIteration:
                stack.pop()
                path.pop()
                positions.pop(current, None)
                continue
            if dependency in positions:
                cycle_nodes.update(path[positions[dependency]:])
            elif dependency not in visited:
                visited.add(dependency)
                positions[dependency] = len(path)
                path.append(dependency)
                stack.append((
                    dependency,
                    iter(dep for dep in records[dependency].dependencies if dep in records),
                ))

    memo: dict[ComponentRef, ComponentResolution] = {}
    for ref in cycle_nodes:
        memo[ref] = ComponentResolution(
            records[ref], ref in enabled, "blocked", error="dependency_cycle"
        )

    # Iterative dependency-first resolution. Cycle members are terminal blocked
    # nodes; their dependants are then blocked through the ordinary path.
    for root in sorted(records):
        if root in memo:
            continue
        stack: list[tuple[ComponentRef, bool]] = [(root, False)]
        scheduled: set[ComponentRef] = set()
        while stack:
            ref, expanded = stack.pop()
            if ref in memo:
                continue
            record = records[ref]
            if not expanded:
                if ref in scheduled:
                    continue
                scheduled.add(ref)
                stack.append((ref, True))
                for dependency in reversed(record.dependencies):
                    if dependency in records and dependency not in memo:
                        stack.append((dependency, False))
                continue

            is_enabled = ref in enabled
            if not is_enabled:
                memo[ref] = ComponentResolution(record, False, "disabled")
                continue
            blockers = [
                dependency
                for dependency in record.dependencies
                if dependency not in records
                or memo[dependency].status != "ready"
            ]
            if blockers:
                memo[ref] = ComponentResolution(
                    record, True, "blocked", blockers=tuple(sorted(set(blockers)))
                )
            elif record.component_type == "service" and ref not in ready:
                memo[ref] = ComponentResolution(
                    record, True, "blocked", error="service_not_running"
                )
            else:
                memo[ref] = ComponentResolution(record, True, "ready")

    resolutions = tuple(memo[ref] for ref in sorted(records))
    return ComponentCatalog(
        components=tuple(records[ref] for ref in sorted(records)),
        resolutions=resolutions,
    )


__all__ = [
    "ComponentCatalog",
    "ComponentCatalogError",
    "ComponentRecord",
    "ComponentRef",
    "ComponentResolution",
    "resolve_components",
]
