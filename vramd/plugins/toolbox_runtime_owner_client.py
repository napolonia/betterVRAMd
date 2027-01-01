"""Typed client adapter for the persistent Toolbox Runtime Owner.

The generic RuntimeOwnerClient owns framing and authentication. This adapter
keeps application-level operation names and payload shapes out of API/CLI
presentation code and provides the narrow runtime contract needed by hosts.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from .runtime_owner import RuntimeOwnerClient


class ToolboxRuntimeOwnerClient:
    """Expose the owner-managed Toolbox runtime through typed local methods."""

    def __init__(
        self,
        state_path: str | Path,
        *,
        timeout: float = 2.0,
        install_timeout: float = 1800.0,
        package_operation_timeout: float | None = None,
        runtime_operation_timeout: float = 900.0,
        tool_invocation_timeout: float = 60.0,
        client: Any | None = None,
    ) -> None:
        self._client = client or RuntimeOwnerClient(state_path, timeout=timeout)
        # Package install/update/uninstall may download, prepare environments,
        # or perform journaled filesystem cleanup. Keep these requests separate
        # from short control/status RPCs. install_timeout remains as a
        # compatibility default for callers that already configure it.
        long_operation_timeout = (
            package_operation_timeout
            if package_operation_timeout is not None
            else install_timeout
        )
        self._package_client = (
            RuntimeOwnerClient(state_path, timeout=long_operation_timeout)
            if client is None else self._client
        )
        # Starting persisted Auto-start policy can launch several components
        # and wait for their readiness checks. It is a synchronous owner
        # operation, so it must not inherit the short control-RPC timeout.
        self._runtime_operation_client = (
            RuntimeOwnerClient(state_path, timeout=runtime_operation_timeout)
            if client is None else self._client
        )
        # Tool invocation runs synchronously inside the owner while the host
        # independently polls the durable event. Authorization/dispatch can
        # outlive the short control-RPC timeout, so give the invocation request
        # its own bounded timeout without slowing event reads or cancellation.
        self._tool_invocation_client = (
            RuntimeOwnerClient(state_path, timeout=tool_invocation_timeout)
            if client is None else self._client
        )

    def ping(self) -> dict[str, Any]:
        return self._client.call("owner.ping")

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
        """Invoke a new chat Tool action while keeping authorization owner-side."""
        payload: dict[str, Any] = {
            "plugin_id": plugin_id,
            "component_id": component_id,
            "action_id": action_id,
            "arguments": dict(arguments),
            "conversation_id": conversation_id,
        }
        if request_id is not None:
            payload["request_id"] = request_id
        if tool_call_id is not None:
            payload["tool_call_id"] = tool_call_id
        if tool_name is not None:
            payload["tool_name"] = tool_name
        if new_tool_event_id is not None:
            payload["new_tool_event_id"] = new_tool_event_id
        result = self._tool_invocation_client.call("toolbox.tool.invoke", payload)
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid Tool invocation result.")
        return result

    def invoke_cli_tool_action(
        self,
        plugin_id: str,
        component_id: str,
        action_id: str,
        arguments: Mapping[str, Any],
        session_id: str,
        *,
        request_id: str | int | None = None,
        tool_call_id: str | None = None,
        tool_name: str | None = None,
        new_tool_event_id: str | None = None,
    ) -> dict[str, Any]:
        """Invoke a Tool in a CLI session without creating database events."""
        payload: dict[str, Any] = {
            "plugin_id": plugin_id,
            "component_id": component_id,
            "action_id": action_id,
            "arguments": dict(arguments),
            "session_id": session_id,
        }
        if request_id is not None:
            payload["request_id"] = request_id
        if tool_call_id is not None:
            payload["tool_call_id"] = tool_call_id
        if tool_name is not None:
            payload["tool_name"] = tool_name
        if new_tool_event_id is not None:
            payload["new_tool_event_id"] = new_tool_event_id
        result = self._tool_invocation_client.call(
            "toolbox.cli.tool.invoke", payload
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid CLI Tool invocation result.")
        return result

    def get_cli_tool_event(self, session_id: str, tool_event_id: str) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.cli.tool.event.get",
            {"session_id": session_id, "tool_event_id": tool_event_id},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid CLI Tool event.")
        return result

    def resolve_cli_tool_approval(
        self, session_id: str, request_id: str,
        tool_event_id: str, decision: str,
    ) -> dict[str, Any]:
        result = self._tool_invocation_client.call(
            "toolbox.cli.tool.approval.resolve",
            {
                "session_id": session_id,
                "request_id": request_id,
                "tool_event_id": tool_event_id,
                "decision": decision,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid CLI approval result.")
        return result

    def close_cli_tool_session(self, session_id: str) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.cli.tool.session.close", {"session_id": session_id}
        )
        if not isinstance(result, dict) or result.get("closed") is not True:
            raise RuntimeError("Runtime Owner returned an invalid CLI session-close result.")
        return result

    def get_tool_event(self, tool_event_id: str) -> dict[str, Any]:
        """Read the bounded durable status projection for one exact Tool event."""
        result = self._client.call(
            "toolbox.tool.event.get", {"tool_event_id": tool_event_id}
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid Tool event snapshot.")
        return result

    def resolve_tool_approval(
        self, request_id: str, tool_event_id: str, decision: str
    ) -> dict[str, Any]:
        """Resolve a pending Tool approval inside the Runtime Owner."""
        result = self._client.call(
            "toolbox.tool.approval.resolve",
            {
                "request_id": request_id,
                "tool_event_id": tool_event_id,
                "decision": decision,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid approval result.")
        return result

    def cancel_tool_action(
        self, conversation_id: str, tool_event_id: str
    ) -> dict[str, Any]:
        """Request cooperative cancellation for one exact running Tool event."""
        result = self._client.call(
            "toolbox.tool.cancel",
            {"conversation_id": conversation_id, "tool_event_id": tool_event_id},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid Tool cancellation result.")
        return result

    def force_quit_tool_action(
        self, conversation_id: str, tool_event_id: str
    ) -> dict[str, Any]:
        """Force-quit the exact process executing one running Tool event."""
        result = self._client.call(
            "toolbox.tool.force-quit",
            {"conversation_id": conversation_id, "tool_event_id": tool_event_id},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid Tool Force Quit result.")
        return result

    def uninstall_package(
        self, plugin_id: str, *, data_policy: str = "retain"
    ) -> dict[str, Any]:
        """Run the journaled package uninstall under owner-held runtime guards."""
        result = self._package_client.call(
            "toolbox.package.uninstall",
            {"plugin_id": plugin_id, "data_policy": data_policy},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid package uninstall result.")
        return result

    def install_package(
        self, package_path: str, operation_id: str
    ) -> dict[str, Any]:
        """Install a staged package inside the owner and retain progress for polling."""
        result = self._package_client.call(
            "toolbox.package.install",
            {"package_path": package_path, "operation_id": operation_id},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid package install result.")
        return result

    def get_package_install_progress(
        self, operation_id: str, *, after_sequence: int = 0
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.package.install.progress",
            {"operation_id": operation_id, "after_sequence": after_sequence},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid package install progress.")
        return result

    def close_package_install_progress(self, operation_id: str) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.package.install.progress.close", {"operation_id": operation_id}
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid progress cleanup result.")
        return result

    def update_package(
        self, plugin_id: str, package_path: str
    ) -> dict[str, Any]:
        """Run the journaled package update under owner-held runtime guards."""
        result = self._package_client.call(
            "toolbox.package.update",
            {"plugin_id": plugin_id, "package_path": package_path},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid package update result.")
        return result

    def list_integration_instances(
        self, plugin_id: str | None = None, component_id: str | None = None
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {}
        if plugin_id is not None:
            payload["plugin_id"] = plugin_id
        if component_id is not None:
            payload["component_id"] = component_id
        result = self._client.call("toolbox.integration-instances.list", payload)
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Integration instances.")
        return result

    def get_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-instances.get",
            {
                "plugin_id": plugin_id, "component_id": component_id,
                "instance_id": instance_id,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Integration instance.")
        return result

    def create_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str,
        config: Mapping[str, Any], enabled: bool = True,
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-instances.create",
            {
                "plugin_id": plugin_id, "component_id": component_id,
                "instance_id": instance_id, "config": dict(config), "enabled": enabled,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Integration instance.")
        return result

    def update_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str,
        config: Mapping[str, Any], enabled: bool,
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-instances.update",
            {
                "plugin_id": plugin_id, "component_id": component_id,
                "instance_id": instance_id, "config": dict(config), "enabled": enabled,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Integration instance.")
        return result

    def remove_integration_instance(
        self, plugin_id: str, component_id: str, instance_id: str
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-instances.remove",
            {
                "plugin_id": plugin_id, "component_id": component_id,
                "instance_id": instance_id,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Integration removal result.")
        return result

    def list_global_integration_selections(
        self, conversation_id: str | None = None
    ) -> dict[str, Any]:
        payload = (
            {"conversation_id": conversation_id}
            if conversation_id is not None else {}
        )
        result = self._client.call("toolbox.integration-selections.list", payload)
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Integration selections.")
        return result

    def set_chat_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
        instance_id: str, conversation_id: str,
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-selections.chat-set",
            {
                "tool_plugin_id": tool_plugin_id,
                "tool_component_id": tool_component_id,
                "integration_plugin_id": integration_plugin_id,
                "integration_component_id": integration_component_id,
                "instance_id": instance_id,
                "conversation_id": conversation_id,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid chat Integration selection.")
        return result

    def clear_chat_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-selections.chat-clear",
            {
                "tool_plugin_id": tool_plugin_id,
                "tool_component_id": tool_component_id,
                "integration_plugin_id": integration_plugin_id,
                "integration_component_id": integration_component_id,
                "conversation_id": conversation_id,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid chat Integration selection clear result.")
        return result

    def get_chat_integration_config_overlay(
        self, plugin_id: str, component_id: str, instance_id: str,
        conversation_id: str,
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-config-overlay.get",
            {
                "plugin_id": plugin_id, "component_id": component_id,
                "instance_id": instance_id, "conversation_id": conversation_id,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Integration config overlay.")
        return result

    def put_chat_integration_config_overlay(
        self, plugin_id: str, component_id: str, instance_id: str,
        conversation_id: str, overlay: Mapping[str, Any],
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-config-overlay.put",
            {
                "plugin_id": plugin_id, "component_id": component_id,
                "instance_id": instance_id, "conversation_id": conversation_id,
                "overlay": dict(overlay),
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Integration config overlay update.")
        return result

    def clear_chat_integration_config_overlays(
        self, conversation_id: str,
    ) -> dict[str, int]:
        result = self._client.call(
            "toolbox.integration-config-overlay.clear-conversation",
            {"conversation_id": conversation_id},
        )
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("removed"), int)
            or isinstance(result.get("removed"), bool)
            or result["removed"] < 0
        ):
            raise RuntimeError("Runtime Owner returned invalid Integration config overlay cleanup result.")
        return {"removed": result["removed"]}

    def clear_chat_integration_config_overlay(
        self, plugin_id: str, component_id: str, instance_id: str,
        conversation_id: str, path: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        payload = {
            "plugin_id": plugin_id, "component_id": component_id,
            "instance_id": instance_id, "conversation_id": conversation_id,
        }
        if path is not None:
            payload["path"] = list(path)
        result = self._client.call(
            "toolbox.integration-config-overlay.clear", payload
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Integration config overlay clear result.")
        return result

    def set_global_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
        instance_id: str,
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-selections.set",
            {
                "tool_plugin_id": tool_plugin_id,
                "tool_component_id": tool_component_id,
                "integration_plugin_id": integration_plugin_id,
                "integration_component_id": integration_component_id,
                "instance_id": instance_id,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid global Integration selection.")
        return result

    def clear_global_integration_selection(
        self, tool_plugin_id: str, tool_component_id: str,
        integration_plugin_id: str, integration_component_id: str,
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.integration-selections.clear",
            {
                "tool_plugin_id": tool_plugin_id,
                "tool_component_id": tool_component_id,
                "integration_plugin_id": integration_plugin_id,
                "integration_component_id": integration_component_id,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid global Integration selection clear result.")
        return result

    def build_model_tool_catalog(self, conversation_id: str) -> dict[str, Any]:
        """Build a fresh chat-scoped model Tool catalog inside Runtime Owner."""
        result = self._client.call(
            "toolbox.tools.model-catalog", {"conversation_id": conversation_id}
        )
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("definitions"), list)
            or any(not isinstance(item, dict) for item in result["definitions"])
            or not isinstance(result.get("bindings"), dict)
        ):
            raise RuntimeError("Runtime Owner returned an invalid model Tool catalog.")
        for name, binding in result["bindings"].items():
            if (
                not isinstance(name, str) or not name
                or not isinstance(binding, dict)
                or set(binding) != {"plugin_id", "component_id", "action_id"}
                or any(not isinstance(value, str) or not value for value in binding.values())
            ):
                raise RuntimeError("Runtime Owner returned invalid model Tool bindings.")
        return result

    def list_installed_plugins(self) -> dict[str, Any]:
        """Read the canonical registered-package and orphan inventory."""
        result = self._client.call("toolbox.plugins.list", {})
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("plugins"), list)
            or not isinstance(result.get("orphans"), list)
        ):
            raise RuntimeError("Runtime Owner returned an invalid installed plugin inventory.")
        return result

    def get_installed_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        """Read one canonical registered-package projection."""
        result = self._client.call(
            "toolbox.plugins.get", {"plugin_id": plugin_id}
        )
        if result is not None and not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid installed plugin.")
        return result

    def list_component_catalog(self) -> list[dict[str, Any]]:
        result = self._client.call("toolbox.components.catalog", {})
        items = result.get("items") if isinstance(result, dict) else None
        if not isinstance(items, list) or any(not isinstance(item, dict) for item in items):
            raise RuntimeError("Runtime Owner returned an invalid component readiness catalogue.")
        return items

    def get_plugin_config(self, plugin_id: str) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.plugin-config.get", {"plugin_id": plugin_id}
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid plugin configuration.")
        return result

    def set_plugin_config(
        self, plugin_id: str, config: Mapping[str, Any]
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.plugin-config.set",
            {"plugin_id": plugin_id, "config": dict(config)},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid plugin configuration.")
        return result

    def list_plugin_approvals(
        self, scope_type: str, scope_id: str
    ) -> list[dict[str, Any]]:
        result = self._client.call(
            "toolbox.approvals.list",
            {"scope_type": scope_type, "scope_id": scope_id},
        )
        if (
            not isinstance(result, dict)
            or not isinstance(result.get("approvals"), list)
            or any(not isinstance(item, dict) for item in result["approvals"])
        ):
            raise RuntimeError("Runtime Owner returned invalid approval records.")
        return result["approvals"]

    def approve_plugin_action_once(self, request_id: str) -> str:
        result = self._client.call(
            "toolbox.approvals.approve-once", {"request_id": request_id}
        )
        token = result.get("approval_token") if isinstance(result, dict) else None
        if not isinstance(token, str) or not token:
            raise RuntimeError("Runtime Owner returned an invalid approval token.")
        return token

    def remember_plugin_action(self, request_id: str) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.approvals.remember", {"request_id": request_id}
        )
        if not isinstance(result, dict) or result.get("remembered") is not True:
            raise RuntimeError("Runtime Owner returned an invalid approval result.")
        return result

    def revoke_plugin_approval(
        self, plugin_id: str, component_id: str, action_id: str,
        scope_type: str, scope_id: str,
    ) -> bool:
        result = self._client.call(
            "toolbox.approvals.revoke",
            {
                "plugin_id": plugin_id, "component_id": component_id,
                "action_id": action_id, "scope_type": scope_type,
                "scope_id": scope_id,
            },
        )
        if not isinstance(result, dict) or type(result.get("revoked")) is not bool:
            raise RuntimeError("Runtime Owner returned an invalid approval revocation result.")
        return result["revoked"]

    def get_toolbox_settings(self) -> dict[str, Any]:
        result = self._client.call("toolbox.settings.get")
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Toolbox settings.")
        return result

    def set_auto_start_enabled(self, enabled: bool) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.settings.set", {"auto_start_enabled": enabled}
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Toolbox settings.")
        return result

    def list_plugin_tools(
        self, conversation_id: str | None = None
    ) -> list[dict[str, Any]]:
        payload = (
            {"conversation_id": conversation_id}
            if conversation_id is not None else {}
        )
        result = self._client.call("toolbox.tools.list", payload)
        items = result.get("items") if isinstance(result, dict) else None
        if not isinstance(items, list) or any(
            not isinstance(item, dict) for item in items
        ):
            raise RuntimeError("Runtime Owner returned an invalid Tool inventory.")
        return items

    def set_tool_global_availability(
        self, plugin_id: str, component_id: str, enabled: bool
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.tools.availability.set",
            {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "enabled": enabled,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Tool availability.")
        return result

    def set_tool_chat_availability(
        self,
        plugin_id: str,
        component_id: str,
        conversation_id: str,
        active: bool | None,
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.tools.availability.chat.set",
            {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "conversation_id": conversation_id,
                "active": active,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid chat Tool availability.")
        return result

    def set_tool_any_chat_authorization(
        self, plugin_id: str, component_id: str, enabled: bool
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.tools.any-chat-authorization.set",
            {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "enabled": enabled,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Tool any-chat authorization.")
        return result

    def set_tool_auto_start_preference(
        self, plugin_id: str, component_id: str, enabled: bool
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.tools.auto-start.set",
            {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "enabled": enabled,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Tool Auto-start preference.")
        return result

    def set_tool_summary_preference(
        self, plugin_id: str, component_id: str, summary_enabled: bool | None
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.tools.summary-preference.set",
            {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "summary_enabled": summary_enabled,
            },
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned invalid Tool summary preference.")
        return result

    def plugin_runtime_status(self, plugin_id: str) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.runtime.plugin-status", {"plugin_id": plugin_id}
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid plugin runtime status.")
        return result

    def runtime_snapshot(self) -> dict[str, Any]:
        result = self._client.call("toolbox.runtime.snapshot")
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid runtime snapshot.")
        return result

    def start_auto_start_tools(self) -> dict[str, Any]:
        return self._runtime_operation_client.call("toolbox.runtime.auto-start")

    def start_plugin_components(
        self,
        plugin_id: str,
        *,
        tool_component_ids: list[str] | None = None,
        conversation_id: str | None = None,
        integration_selections: list[Mapping[str, str]] | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {"plugin_id": plugin_id}
        if tool_component_ids is not None:
            payload["tool_component_ids"] = list(tool_component_ids)
        if conversation_id is not None:
            payload["conversation_id"] = conversation_id
        if integration_selections is not None:
            payload["integration_selections"] = [
                dict(selection) for selection in integration_selections
            ]
        return self._client.call("toolbox.runtime.start", payload)

    def stop_plugin_components(self, plugin_id: str) -> dict[str, Any]:
        return self._client.call(
            "toolbox.runtime.stop", {"plugin_id": plugin_id}
        )

    def force_shutdown_plugin_components(self, plugin_id: str) -> dict[str, Any]:
        return self._client.call(
            "toolbox.runtime.force-shutdown", {"plugin_id": plugin_id}
        )


    def get_sandbox_policy(self) -> dict[str, Any]:
        result = self._client.call("toolbox.sandbox-policy.get")
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid sandbox policy snapshot.")
        return result

    def set_global_sandbox_policy_defaults(
        self, global_defaults: Mapping[str, Any]
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.sandbox-policy.global.set",
            {"global_defaults": dict(global_defaults)},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid global sandbox policy result.")
        return result

    def set_plugin_sandbox_policy_overrides(
        self, plugin_id: str, overrides: Mapping[str, Any]
    ) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.sandbox-policy.plugin.set",
            {"plugin_id": plugin_id, "overrides": dict(overrides)},
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid plugin sandbox policy result.")
        return result

    def clear_plugin_sandbox_policy_overrides(self, plugin_id: str) -> dict[str, Any]:
        result = self._client.call(
            "toolbox.sandbox-policy.plugin.clear", {"plugin_id": plugin_id}
        )
        if not isinstance(result, dict):
            raise RuntimeError("Runtime Owner returned an invalid sandbox policy clear result.")
        return result


__all__ = ["ToolboxRuntimeOwnerClient"]
