"""Stable host-facing attachment facade for the persistent Toolbox Runtime Owner.

API and CLI hosts should depend on this facade rather than constructing a local
Toolbox runtime graph or speaking raw owner RPC operations.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable, Mapping

from .runtime_owner_process import connect_runtime_owner
from .toolbox_runtime_owner_client import ToolboxRuntimeOwnerClient


class ToolboxRuntimeOwnerFacade:
    """Expose the owner-managed runtime through a host-neutral interface."""

    def __init__(self, client: ToolboxRuntimeOwnerClient) -> None:
        # Keep the facade duck-typed. Narrow test/host adapters may intentionally
        # expose only the operation they use; each public method delegates to
        # its corresponding typed client capability.
        self._client = client

    @classmethod
    def connect(
        cls,
        state_path: str | Path,
        *,
        startup_timeout: float = 15.0,
        request_timeout: float = 2.0,
        ensure_owner: Callable[..., Any] = connect_runtime_owner,
        client_factory: Callable[..., ToolboxRuntimeOwnerClient] = ToolboxRuntimeOwnerClient,
    ) -> "ToolboxRuntimeOwnerFacade":
        """Attach to the manager-started owner using an authenticated readiness ping.

        This client facade never launches or owns the Runtime Owner process.
        Process startup and shutdown belong to the application manager.
        """
        ensure_owner(state_path, timeout=startup_timeout)
        client = client_factory(state_path, timeout=request_timeout)
        return cls(client)

    def ping(self) -> dict[str, Any]:
        return self._client.ping()

    def invoke_tool_action(
        self,
        plugin_id: str,
        component_id: str,
        action_id: str,
        arguments: Mapping[str, Any],
        conversation_id: str,
        *,
        request_id: str | int | None = None,
        tool_call_id: str | None = None,
        tool_name: str | None = None,
        new_tool_event_id: str | None = None,
    ) -> dict[str, Any]:
        invocation_kwargs = {
            "request_id": request_id,
            "tool_call_id": tool_call_id,
            "tool_name": tool_name,
        }
        if new_tool_event_id is not None:
            invocation_kwargs["new_tool_event_id"] = new_tool_event_id
        return self._client.invoke_tool_action(
            plugin_id,
            component_id,
            action_id,
            arguments,
            conversation_id,
            **invocation_kwargs,
        )

    def invoke_cli_tool_action(
        self,
        plugin_id: str,
        component_id: str,
        action_id: str,
        arguments: Mapping[str, Any],
        session_id: str,
        **kwargs: Any,
    ) -> dict[str, Any]:
        return self._client.invoke_cli_tool_action(
            plugin_id, component_id, action_id, arguments, session_id, **kwargs
        )

    def get_cli_tool_event(
        self, session_id: str, tool_event_id: str
    ) -> dict[str, Any]:
        return self._client.get_cli_tool_event(session_id, tool_event_id)

    def resolve_cli_tool_approval(
        self, session_id: str, request_id: str,
        tool_event_id: str, decision: str,
    ) -> dict[str, Any]:
        return self._client.resolve_cli_tool_approval(
            session_id, request_id, tool_event_id, decision
        )

    def close_cli_tool_session(self, session_id: str) -> dict[str, Any]:
        return self._client.close_cli_tool_session(session_id)

    def get_tool_event(self, tool_event_id: str) -> dict[str, Any]:
        return self._client.get_tool_event(tool_event_id)

    def resolve_tool_approval(
        self, request_id: str, tool_event_id: str, decision: str
    ) -> dict[str, Any]:
        return self._client.resolve_tool_approval(
            request_id, tool_event_id, decision
        )

    def cancel_tool_action(
        self, conversation_id: str, tool_event_id: str
    ) -> dict[str, Any]:
        return self._client.cancel_tool_action(conversation_id, tool_event_id)

    def force_quit_tool_action(
        self, conversation_id: str, tool_event_id: str
    ) -> dict[str, Any]:
        return self._client.force_quit_tool_action(conversation_id, tool_event_id)

    def uninstall_package(
        self, plugin_id: str, *, data_policy: str = "retain"
    ) -> dict[str, Any]:
        return self._client.uninstall_package(plugin_id, data_policy=data_policy)

    def install_package(
        self, package_path: str, operation_id: str
    ) -> dict[str, Any]:
        return self._client.install_package(package_path, operation_id)

    def get_package_install_progress(
        self, operation_id: str, *, after_sequence: int = 0
    ) -> dict[str, Any]:
        return self._client.get_package_install_progress(
            operation_id, after_sequence=after_sequence
        )

    def close_package_install_progress(self, operation_id: str) -> dict[str, Any]:
        return self._client.close_package_install_progress(operation_id)

    def update_package(
        self, plugin_id: str, package_path: str
    ) -> dict[str, Any]:
        return self._client.update_package(plugin_id, package_path)

    def list_integration_instances(
        self, plugin_id: str | None = None, component_id: str | None = None
    ) -> dict[str, Any]:
        return self._client.list_integration_instances(plugin_id, component_id)

    def get_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str
    ) -> dict[str, Any]:
        return self._client.get_integration_instance(
            plugin_id, component_id, instance_id
        )

    def create_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str,
        config: Mapping[str, Any], enabled: bool = True,
    ) -> dict[str, Any]:
        return self._client.create_integration_instance(
            plugin_id, component_id, instance_id, config, enabled
        )

    def update_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str,
        config: Mapping[str, Any], enabled: bool,
    ) -> dict[str, Any]:
        return self._client.update_integration_instance(
            plugin_id, component_id, instance_id, config, enabled
        )

    def remove_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str
    ) -> dict[str, Any]:
        return self._client.remove_integration_instance(
            plugin_id, component_id, instance_id
        )

    def list_global_integration_selections(
        self, conversation_id: str | None = None
    ) -> dict[str, Any]:
        if conversation_id is None:
            return self._client.list_global_integration_selections()
        return self._client.list_global_integration_selections(conversation_id)

    def set_chat_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
        instance_id: str, conversation_id: str,
    ) -> dict[str, Any]:
        return self._client.set_chat_integration_selection(
            tool_plugin_id, tool_component_id, integration_plugin_id,
            integration_component_id, instance_id, conversation_id,
        )

    def clear_chat_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        return self._client.clear_chat_integration_selection(
            tool_plugin_id, tool_component_id, integration_plugin_id,
            integration_component_id, conversation_id,
        )

    def get_chat_integration_config_overlay(
        self, plugin_id: str, component_id: str, instance_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        return self._client.get_chat_integration_config_overlay(
            plugin_id, component_id, instance_id, conversation_id
        )

    def put_chat_integration_config_overlay(
        self, plugin_id: str, component_id: str, instance_id: str,
        conversation_id: str, overlay: Mapping[str, Any],
    ) -> dict[str, Any]:
        return self._client.put_chat_integration_config_overlay(
            plugin_id, component_id, instance_id, conversation_id, overlay
        )

    def clear_chat_integration_config_overlays(
        self, conversation_id: str,
    ) -> dict[str, int]:
        return self._client.clear_chat_integration_config_overlays(conversation_id)

    def clear_chat_integration_config_overlay(
        self, plugin_id: str, component_id: str, instance_id: str,
        conversation_id: str, path: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        return self._client.clear_chat_integration_config_overlay(
            plugin_id, component_id, instance_id, conversation_id, path
        )

    def set_global_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
        instance_id: str,
    ) -> dict[str, Any]:
        return self._client.set_global_integration_selection(
            tool_plugin_id, tool_component_id, integration_plugin_id,
            integration_component_id, instance_id,
        )

    def clear_global_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
    ) -> dict[str, Any]:
        return self._client.clear_global_integration_selection(
            tool_plugin_id, tool_component_id,
            integration_plugin_id, integration_component_id,
        )

    def build_model_tool_catalog(self, conversation_id: str) -> dict[str, Any]:
        return self._client.build_model_tool_catalog(conversation_id)

    def list_installed_plugins(self) -> dict[str, Any]:
        return self._client.list_installed_plugins()

    def get_installed_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        return self._client.get_installed_plugin(plugin_id)

    def list_component_catalog(self) -> list[dict[str, Any]]:
        return self._client.list_component_catalog()

    def get_plugin_config(self, plugin_id: str) -> dict[str, Any]:
        return self._client.get_plugin_config(plugin_id)

    def set_plugin_config(
        self, plugin_id: str, config: Mapping[str, Any]
    ) -> dict[str, Any]:
        return self._client.set_plugin_config(plugin_id, config)

    def list_plugin_approvals(
        self, scope_type: str, scope_id: str
    ) -> list[dict[str, Any]]:
        return self._client.list_plugin_approvals(scope_type, scope_id)

    def approve_plugin_action_once(self, request_id: str) -> str:
        return self._client.approve_plugin_action_once(request_id)

    def remember_plugin_action(self, request_id: str) -> dict[str, Any]:
        return self._client.remember_plugin_action(request_id)

    def revoke_plugin_approval(
        self, plugin_id: str, component_id: str, action_id: str,
        scope_type: str, scope_id: str,
    ) -> bool:
        return self._client.revoke_plugin_approval(
            plugin_id, component_id, action_id, scope_type, scope_id
        )

    def get_toolbox_settings(self) -> dict[str, Any]:
        return self._client.get_toolbox_settings()

    def set_auto_start_enabled(self, enabled: bool) -> dict[str, Any]:
        return self._client.set_auto_start_enabled(enabled)

    def list_plugin_tools(
        self, conversation_id: str | None = None
    ) -> list[dict[str, Any]]:
        return self._client.list_plugin_tools(conversation_id)

    def set_tool_global_availability(
        self, plugin_id: str, component_id: str, enabled: bool
    ) -> dict[str, Any]:
        return self._client.set_tool_global_availability(
            plugin_id, component_id, enabled
        )

    def set_tool_chat_availability(
        self,
        plugin_id: str,
        component_id: str,
        conversation_id: str,
        active: bool | None,
    ) -> dict[str, Any]:
        return self._client.set_tool_chat_availability(
            plugin_id, component_id, conversation_id, active
        )

    def set_tool_any_chat_authorization(
        self, plugin_id: str, component_id: str, enabled: bool
    ) -> dict[str, Any]:
        return self._client.set_tool_any_chat_authorization(
            plugin_id, component_id, enabled
        )

    def set_tool_auto_start_preference(
        self, plugin_id: str, component_id: str, enabled: bool
    ) -> dict[str, Any]:
        return self._client.set_tool_auto_start_preference(
            plugin_id, component_id, enabled
        )

    def set_tool_summary_preference(
        self, plugin_id: str, component_id: str, summary_enabled: bool | None
    ) -> dict[str, Any]:
        return self._client.set_tool_summary_preference(
            plugin_id, component_id, summary_enabled
        )

    def get_sandbox_policy(self) -> dict[str, Any]:
        return self._client.get_sandbox_policy()

    def set_global_sandbox_policy_defaults(
        self, global_defaults: Mapping[str, Any]
    ) -> dict[str, Any]:
        return self._client.set_global_sandbox_policy_defaults(global_defaults)

    def set_plugin_sandbox_policy_overrides(
        self, plugin_id: str, overrides: Mapping[str, Any]
    ) -> dict[str, Any]:
        return self._client.set_plugin_sandbox_policy_overrides(plugin_id, overrides)

    def clear_plugin_sandbox_policy_overrides(self, plugin_id: str) -> dict[str, Any]:
        return self._client.clear_plugin_sandbox_policy_overrides(plugin_id)

    def plugin_runtime_status(self, plugin_id: str) -> dict[str, Any]:
        return self._client.plugin_runtime_status(plugin_id)

    def runtime_snapshot(self) -> dict[str, Any]:
        return self._client.runtime_snapshot()

    def plugin_runtime_snapshot(self) -> dict[str, Any]:
        """Compatibility spelling used by Toolbox application runtime callers."""
        return self.runtime_snapshot()

    def start_auto_start_tools(self) -> dict[str, Any]:
        return self._client.start_auto_start_tools()

    def start_plugin_components(
        self,
        plugin_id: str,
        *,
        tool_component_ids: list[str] | None = None,
        conversation_id: str | None = None,
        integration_selections: list[Mapping[str, str]] | None = None,
    ) -> dict[str, Any]:
        return self._client.start_plugin_components(
            plugin_id,
            tool_component_ids=tool_component_ids,
            conversation_id=conversation_id,
            integration_selections=integration_selections,
        )

    def stop_plugin_components(self, plugin_id: str) -> dict[str, Any]:
        return self._client.stop_plugin_components(plugin_id)

    def force_shutdown_plugin_components(self, plugin_id: str) -> dict[str, Any]:
        return self._client.force_shutdown_plugin_components(plugin_id)


__all__ = ["ToolboxRuntimeOwnerFacade"]
