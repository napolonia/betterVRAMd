"""Canonical application-owned Toolbox stores and policy services.

This context is independent of the HTTP API. The host supplies narrow policy
callbacks; the context creates each durable store/service exactly once.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from .action_authorization import (
    ActionApprovalStore,
    ActionAuthorizationError,
    ActionAuthorizationService,
)
from .configuration import PluginConfigStore
from .integration_config import IntegrationConfigError, IntegrationConfigStore
from .integration_process_runtime import IntegrationCredentialStoreState
from .installation_manager_state import InstallationManagerStateStore
from .registry import PluginRegistry, PluginRegistryError
from .sandbox_policy_store import SandboxPolicyStore
from .tool_availability import ToolAvailabilityService, ToolAvailabilityStore
from .tool_summary_preferences import ToolSummaryPreferenceStore
from .installation import default_plugin_root
from .discovery import PluginDiscoveryError, discover_installed_plugins
from .toolbox_tool_operation_state import ToolboxToolOperationState
from .components import ComponentRef
from .integrations import IntegrationInstanceRef


class ToolboxApplicationContext:
    """Own canonical Toolbox stores and policy services for one application."""

    def resolve_installed_plugin_manifest(self, plugin_id: str) -> dict[str, Any]:
        """Resolve a manifest only from a validated registered installation."""
        try:
            discovery = self.discover_plugins or discover_installed_plugins
            discovered = discovery(self.registry, self.plugin_root)
        except (PluginRegistryError, PluginDiscoveryError) as exc:
            raise ActionAuthorizationError(
                "Installed plugin manifest is unavailable.",
                code="plugin_manifest_unavailable",
            ) from exc
        installed = next(
            (item for item in discovered.plugins if item.entry.plugin_id == plugin_id),
            None,
        )
        if installed is None or not isinstance(installed.manifest, dict):
            raise ActionAuthorizationError(
                "Installed plugin manifest is unavailable.",
                code="plugin_manifest_unavailable",
            )
        return installed.manifest

    @staticmethod
    def _integration_instance_cardinality(component: Mapping[str, Any]) -> str | None:
        for provided in component.get("provides", []):
            if not isinstance(provided, Mapping) or provided.get("kind") != "integration":
                continue
            instances = provided.get("instances")
            if isinstance(instances, Mapping):
                cardinality = instances.get("cardinality")
                if cardinality in {"single", "multiple"}:
                    return cardinality
        return None

    def resolve_tool_integration_instance(
        self,
        *,
        catalog: Any,
        tool_plugin_id: str,
        tool_component_id: str,
        integration_plugin_id: str,
        integration_component_id: str,
        conversation_id: str | None,
        instance_override_id: str | None = None,
    ):
        """Resolve the selected configured instance for a declared Tool dependency."""
        tool_ref = ComponentRef(tool_plugin_id, tool_component_id)
        integration_ref = ComponentRef(integration_plugin_id, integration_component_id)
        integration_resolution = catalog.get(integration_ref)
        if integration_resolution is None:
            raise ActionAuthorizationError(
                "The declared Integration component is not installed.",
                code="integration_unavailable",
            )
        component = next(
            (item for item in catalog.components if item.ref == integration_ref),
            None,
        )
        if component is None:
            raise ActionAuthorizationError(
                "The declared Integration component is unavailable.",
                code="integration_unavailable",
            )

        try:
            target_manifest = self.resolve_installed_plugin_manifest(integration_plugin_id)
            raw_components = target_manifest.get("components", [])
            raw_component = next(
                (
                    item for item in raw_components
                    if isinstance(item, Mapping)
                    and item.get("id") == integration_component_id
                    and item.get("type") == "integration"
                ),
                None,
            )
            if raw_component is None:
                raise ActionAuthorizationError(
                    "The declared Integration component is unavailable.",
                    code="integration_unavailable",
                )
            cardinality = self._integration_instance_cardinality(raw_component)
            records = self.integration_config_store.list_instances_for_component(
                catalog, integration_ref
            )
            if cardinality not in {"single", "multiple"}:
                raise ActionAuthorizationError(
                    "The Integration must declare single or multiple instance cardinality.",
                    code="integration_instance_cardinality_invalid",
                )
            if cardinality == "single":
                if len(records) > 1:
                    raise ActionAuthorizationError(
                        "A single-cardinality Integration has multiple configured instances.",
                        code="integration_instance_cardinality_invalid",
                    )
                if not records:
                    default_ref = IntegrationInstanceRef(integration_ref, "default")
                    self.integration_config_store.put_instance(
                        catalog,
                        default_ref,
                        component.integration_type or "",
                    )
            chat_override = (
                IntegrationInstanceRef(integration_ref, instance_override_id)
                if isinstance(instance_override_id, str) and instance_override_id
                else None
            )
            selection = self.integration_config_store.resolve_selection(
                catalog,
                tool=tool_ref,
                integration=integration_ref,
                chat_id=conversation_id,
                chat_override=chat_override,
            )
        except (IntegrationConfigError, StopIteration, KeyError, TypeError) as exc:
            code = getattr(exc, "code", "integration_selection_failed")
            raise ActionAuthorizationError(
                "The configured Integration instance could not be resolved.",
                code=code,
            ) from exc

        if selection.status != "selected" or selection.selected is None:
            code = {
                "selection_required": "integration_selection_required",
                "invalid_selection": "integration_selection_invalid",
                "unavailable": "integration_instance_unavailable",
                "blocked": "integration_unavailable",
            }.get(selection.status, "integration_selection_failed")
            raise ActionAuthorizationError(
                "The Tool's Integration dependency has no usable selected instance.",
                code=code,
            )
        return catalog, selection.selected

    def __init__(
        self,
        config: Any,
        *,
        any_chat_authorized: Callable[[str, str], bool],
        dependency_review: Callable[
            [str, str, Mapping[str, Any], str | None], dict[str, Any]
        ],
        runtime_ready: Callable[
            [str, str, Mapping[str, Any], Mapping[str, Any]], bool
        ],
        discover_plugins: Callable[[Any, Path], Any] | None = None,
    ) -> None:
        self.config = config
        self.discover_plugins = discover_plugins
        self.registry = PluginRegistry()
        self.plugin_root = default_plugin_root()
        self.installation_state_store = InstallationManagerStateStore()
        self.plugin_config_store = PluginConfigStore(registry=self.registry)
        self.sandbox_policy_store = SandboxPolicyStore()
        self.credential_store_state = IntegrationCredentialStoreState(self.registry)
        self.integration_config_store = IntegrationConfigStore()
        self.tool_operation_state = ToolboxToolOperationState()

        approval_root = Path(
            getattr(
                config,
                "plugin_data_directory",
                Path.home() / ".local/share/vramd/plugin-data",
            )
        ).expanduser()
        self.action_approval_store = ActionApprovalStore(
            approval_root / "action-approvals.sqlite3"
        )
        self.tool_availability_store = ToolAvailabilityStore(
            approval_root / "tool-availability.sqlite3"
        )
        self.tool_summary_preferences = ToolSummaryPreferenceStore(
            approval_root / "tool-summary-preferences.sqlite3"
        )
        self.action_authorization = ActionAuthorizationService(
            approval_store=self.action_approval_store,
            manifest_resolver=self.resolve_installed_plugin_manifest,
            any_chat_authorized=any_chat_authorized,
        )
        self.tool_availability = ToolAvailabilityService(
            self.tool_availability_store,
            self.resolve_installed_plugin_manifest,
            dependency_review=dependency_review,
            runtime_ready=runtime_ready,
            installation_identity=lambda plugin_id: (
                self.registry.get_entry(plugin_id).installed_at
                if self.registry.get_entry(plugin_id) is not None
                else "unregistered"
            ),
        )


__all__ = ["ToolboxApplicationContext"]
