"""Integration instance inventory, deterministic selection, and shared-use tracking.

This module is metadata-only. It does not connect to services, start plugin
processes, persist configuration, or expose credentials to Tools.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import re
import threading
from typing import Callable, Iterable, TypeVar

from .components import ComponentCatalog, ComponentRef


_INSTANCE_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
_T = TypeVar("_T")


@dataclass(frozen=True, order=True, slots=True)
class IntegrationInstanceRef:
    """Stable identity for one configured instance of an Integration component."""

    component: ComponentRef
    instance_id: str


@dataclass(frozen=True, slots=True)
class IntegrationInstance:
    """Non-secret instance metadata; configuration and credentials live elsewhere."""

    ref: IntegrationInstanceRef
    integration_type: str
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class IntegrationSelection:
    """Result of resolving one Tool dependency to a configured instance."""

    tool: ComponentRef
    integration: ComponentRef
    status: str
    selected: IntegrationInstanceRef | None = None
    candidates: tuple[IntegrationInstanceRef, ...] = ()
    source: str | None = None
    error: str | None = None


class IntegrationError(ValueError):
    """Invalid Integration instance inventory or selection."""


class IntegrationInUseError(IntegrationError):
    """An Integration instance cannot be removed while operations hold it."""


def _validate_instance(instance: IntegrationInstance) -> None:
    if not isinstance(instance, IntegrationInstance):
        raise IntegrationError("instances must contain IntegrationInstance values")
    if not isinstance(instance.ref, IntegrationInstanceRef):
        raise IntegrationError("instance reference is invalid")
    if not isinstance(instance.ref.component, ComponentRef):
        raise IntegrationError("instance component reference is invalid")
    if not isinstance(instance.ref.instance_id, str) or not _INSTANCE_ID.fullmatch(instance.ref.instance_id):
        raise IntegrationError("instance id must be 1 to 64 safe identifier characters")
    if not isinstance(instance.integration_type, str) or not instance.integration_type.strip():
        raise IntegrationError("integration_type must be non-empty text")
    if type(instance.enabled) is not bool:
        raise IntegrationError("instance enabled state must be boolean")


def validate_integration_instances(
    catalog: ComponentCatalog,
    instances: Iterable[IntegrationInstance],
    *,
    require_ready: bool = True,
) -> tuple[IntegrationInstance, ...]:
    """Validate a deterministic snapshot of configured Integration instances.

    Execution callers require a graph-ready component. Configuration-management
    callers may validate an enabled component while its dependencies are stopped;
    that does not make the instance eligible for dispatch.
    """
    if not isinstance(catalog, ComponentCatalog):
        raise IntegrationError("catalog must be a ComponentCatalog")
    records: dict[IntegrationInstanceRef, IntegrationInstance] = {}
    for instance in instances:
        _validate_instance(instance)
        if instance.ref in records:
            raise IntegrationError("duplicate Integration instance reference")
        resolution = catalog.get(instance.ref.component)
        if resolution is None or resolution.component.component_type != "integration":
            raise IntegrationError("instance references an unknown Integration component")
        if resolution.component.integration_type != instance.integration_type:
            raise IntegrationError("instance integration_type does not match its component")
        if not resolution.enabled:
            raise IntegrationError("Integration component must be enabled")
        if require_ready and resolution.status != "ready":
            raise IntegrationError("Integration component must be dependency-ready")
        records[instance.ref] = instance
    return tuple(records[ref] for ref in sorted(records))


def resolve_integration_selection(
    catalog: ComponentCatalog,
    instances: Iterable[IntegrationInstance],
    *,
    tool: ComponentRef,
    integration: ComponentRef,
    global_selection: IntegrationInstanceRef | None = None,
    chat_override: IntegrationInstanceRef | None = None,
) -> IntegrationSelection:
    """Resolve a Tool's Integration dependency without guessing among instances.

    A chat override takes precedence over the global default. With no explicit
    selection, exactly one enabled instance is selected automatically. Zero
    candidates is unavailable; multiple candidates require an explicit choice.
    Invalid explicit selections fail closed rather than falling back.
    """
    if not isinstance(tool, ComponentRef) or not isinstance(integration, ComponentRef):
        raise IntegrationError("tool and integration must be ComponentRef values")
    if global_selection is not None and not isinstance(global_selection, IntegrationInstanceRef):
        raise IntegrationError("global selection must be an IntegrationInstanceRef")
    if chat_override is not None and not isinstance(chat_override, IntegrationInstanceRef):
        raise IntegrationError("chat override must be an IntegrationInstanceRef")

    tool_resolution = catalog.get(tool)
    integration_resolution = catalog.get(integration)
    if tool_resolution is None or tool_resolution.component.component_type != "tool":
        raise IntegrationError("unknown Tool component")
    if integration_resolution is None or integration_resolution.component.component_type != "integration":
        raise IntegrationError("unknown Integration component")
    if integration not in tool_resolution.component.dependencies:
        raise IntegrationError("Integration is not a declared dependency of this Tool")
    requested = chat_override if chat_override is not None else global_selection
    source = "chat" if chat_override is not None else ("global" if global_selection is not None else None)
    if not tool_resolution.enabled:
        return IntegrationSelection(tool, integration, "blocked", error="tool_disabled")
    if not integration_resolution.enabled:
        return IntegrationSelection(tool, integration, "blocked", error="integration_disabled")

    snapshot = validate_integration_instances(catalog, instances, require_ready=False)
    candidates = tuple(
        item.ref for item in snapshot
        if item.ref.component == integration and item.enabled
    )
    # A running Service cannot make an Integration usable when there is
    # no enabled connection instance to call. Check candidates before
    # dependency readiness so a stopped Service only produces an activatable
    # blocker when a real enabled connection exists.
    if not candidates:
        return IntegrationSelection(
            tool, integration, "unavailable", candidates=candidates,
            source=source, error="no_enabled_instance",
        )

    if tool_resolution.status != "ready" or integration_resolution.status != "ready":
        selected = requested if requested in candidates else None
        error = "tool_not_ready" if tool_resolution.status != "ready" else "integration_not_ready"
        return IntegrationSelection(
            tool, integration, "blocked", selected, candidates, source, error
        )

    if requested is not None:
        if requested.component != integration or requested not in candidates:
            return IntegrationSelection(
                tool, integration, "invalid_selection",
                candidates=candidates, source=source, error="selected_instance_unavailable",
            )
        return IntegrationSelection(
            tool, integration, "selected", requested, candidates, source or "explicit"
        )
    if not candidates:
        return IntegrationSelection(tool, integration, "unavailable", candidates=candidates)
    if len(candidates) == 1:
        return IntegrationSelection(tool, integration, "selected", candidates[0], candidates, "automatic")
    return IntegrationSelection(
        tool, integration, "selection_required", candidates=candidates,
        error="multiple_compatible_instances",
    )


class IntegrationUsageTracker:
    """Track active operation leases so shared instances outlive their users."""

    def __init__(self) -> None:
        self._active: Counter[IntegrationInstanceRef] = Counter()
        self._retired: set[IntegrationInstanceRef] = set()
        self._lock = threading.RLock()

    @staticmethod
    def _validate_ref(instance: IntegrationInstanceRef) -> None:
        if not isinstance(instance, IntegrationInstanceRef):
            raise IntegrationError("instance must be an IntegrationInstanceRef")
        if not isinstance(instance.component, ComponentRef):
            raise IntegrationError("instance component reference is invalid")
        if not isinstance(instance.instance_id, str) or not _INSTANCE_ID.fullmatch(instance.instance_id):
            raise IntegrationError("instance id must be 1 to 64 safe identifier characters")

    def acquire(self, instance: IntegrationInstanceRef) -> None:
        self._validate_ref(instance)
        with self._lock:
            if instance in self._retired:
                raise IntegrationError("Integration instance has been removed")
            self._active[instance] += 1

    def allow_instance(self, instance: IntegrationInstanceRef) -> None:
        """Allow a persisted/re-created instance reference to be acquired."""
        self._validate_ref(instance)
        with self._lock:
            self._retired.discard(instance)

    def release(self, instance: IntegrationInstanceRef) -> None:
        self._validate_ref(instance)
        with self._lock:
            if self._active[instance] <= 0:
                raise IntegrationError("Integration instance has no active usage to release")
            self._active[instance] -= 1
            if self._active[instance] == 0:
                del self._active[instance]

    def usage_count(self, instance: IntegrationInstanceRef) -> int:
        self._validate_ref(instance)
        with self._lock:
            return self._active[instance]

    def ensure_removable(self, instance: IntegrationInstanceRef) -> None:
        count = self.usage_count(instance)
        if count:
            raise IntegrationInUseError(
                f"Integration instance is in use by {count} active operation(s)"
            )

    def run_if_unused(
        self,
        instance: IntegrationInstanceRef,
        operation: Callable[[], _T],
        *,
        retire_on_success: bool = True,
        restore_on_success: bool = False,
    ) -> _T:
        """Run an instance mutation while preventing a concurrent acquire."""
        self._validate_ref(instance)
        if not callable(operation):
            raise IntegrationError("operation must be callable")
        with self._lock:
            count = self._active[instance]
            if count:
                raise IntegrationInUseError(
                    f"Integration instance is in use by {count} active operation(s)"
                )
            result = operation()
            if result is True and retire_on_success:
                self._retired.add(instance)
            elif restore_on_success:
                self._retired.discard(instance)
            return result


__all__ = [
    "IntegrationError",
    "IntegrationInUseError",
    "IntegrationInstance",
    "IntegrationInstanceRef",
    "IntegrationSelection",
    "IntegrationUsageTracker",
    "resolve_integration_selection",
    "validate_integration_instances",
]
