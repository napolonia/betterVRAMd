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
) -> ComponentCatalog:
    """Build the installed component catalog and resolve dependency readiness.

    Only plugins with installed discovery status and a validated manifest are
    included. Components are disabled unless explicitly enabled. A component
    is ready only when it is enabled and every dependency is also enabled and
    ready. Missing, broken, disabled, and cyclic dependencies block dependants.

    This is a pure snapshot calculation. It never changes plugin state or
    starts a runtime.
    """
    enabled = set(enabled_components)
    if any(not isinstance(ref, ComponentRef) for ref in enabled):
        raise ComponentCatalogError("enabled_components must contain ComponentRef values")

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
            if not isinstance(component_id, str) or component_type not in ("tool", "integration"):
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
            )

    unknown_enabled = enabled - records.keys()
    if unknown_enabled:
        first = sorted(unknown_enabled)[0]
        raise ComponentCatalogError(
            f"Cannot enable unknown or unavailable component: {first.plugin_id}/{first.component_id}"
        )

    cycle_nodes: set[ComponentRef] = set()
    visiting: list[ComponentRef] = []
    visited: set[ComponentRef] = set()

    def find_cycles(ref: ComponentRef) -> None:
        if ref in visited:
            return
        if ref in visiting:
            cycle_nodes.update(visiting[visiting.index(ref):])
            return
        visiting.append(ref)
        for dependency in records[ref].dependencies:
            if dependency in records:
                find_cycles(dependency)
        visiting.pop()
        visited.add(ref)

    for ref in sorted(records):
        find_cycles(ref)

    memo: dict[ComponentRef, ComponentResolution] = {}

    def resolve(ref: ComponentRef) -> ComponentResolution:
        if ref in memo:
            return memo[ref]
        record = records[ref]
        is_enabled = ref in enabled
        if ref in cycle_nodes:
            result = ComponentResolution(record, is_enabled, "blocked", error="dependency_cycle")
            memo[ref] = result
            return result
        if not is_enabled:
            result = ComponentResolution(record, False, "disabled")
            memo[ref] = result
            return result

        blockers: list[ComponentRef] = []
        for dependency in record.dependencies:
            if dependency not in records:
                blockers.append(dependency)
                continue
            if resolve(dependency).status != "ready":
                blockers.append(dependency)

        if blockers:
            result = ComponentResolution(record, True, "blocked", blockers=tuple(sorted(set(blockers))))
        else:
            result = ComponentResolution(record, True, "ready")
        memo[ref] = result
        return result

    resolutions = tuple(resolve(ref) for ref in sorted(records))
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
