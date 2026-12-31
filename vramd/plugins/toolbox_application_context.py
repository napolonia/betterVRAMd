"""Canonical application-owned Toolbox stores and policy services.

This context is independent of the HTTP API. The host supplies narrow policy
callbacks; the context creates each durable store/service exactly once.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from .action_authorization import (
    ActionApprovalStore,
    ActionAuthorizationService,
)
from .configuration import PluginConfigStore
from .integration_config import IntegrationConfigStore
from .integration_process_runtime import IntegrationCredentialStoreState
from .installation_manager_state import InstallationManagerStateStore
from .registry import PluginRegistry
from .sandbox_policy_store import SandboxPolicyStore
from .tool_availability import ToolAvailabilityService, ToolAvailabilityStore
from .tool_summary_preferences import ToolSummaryPreferenceStore
from .installation import default_plugin_root
from .toolbox_tool_operation_state import ToolboxToolOperationState


class ToolboxApplicationContext:
    """Own canonical Toolbox stores and policy services for one application."""

    def __init__(
        self,
        config: Any,
        *,
        resolve_plugin_manifest: Callable[[str], dict[str, Any]],
        any_chat_authorized: Callable[[str, str], bool],
        dependency_review: Callable[
            [str, str, Mapping[str, Any], str | None], dict[str, Any]
        ],
        runtime_ready: Callable[
            [str, str, Mapping[str, Any], Mapping[str, Any]], bool
        ],
    ) -> None:
        self.config = config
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
            manifest_resolver=resolve_plugin_manifest,
            any_chat_authorized=any_chat_authorized,
        )
        self.tool_availability = ToolAvailabilityService(
            self.tool_availability_store,
            resolve_plugin_manifest,
            dependency_review=dependency_review,
            runtime_ready=runtime_ready,
            installation_identity=lambda plugin_id: (
                self.registry.get_entry(plugin_id).installed_at
                if self.registry.get_entry(plugin_id) is not None
                else "unregistered"
            ),
        )


__all__ = ["ToolboxApplicationContext"]
