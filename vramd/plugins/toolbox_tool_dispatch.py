"""Application-owned dispatch for declared Toolbox Tool actions.

The dispatcher operates only on the canonical Toolbox context and runtime graph.
The API host may provide a narrow activity publisher, but it does not own
Integration selection, leases, process registration, or action dispatch.
"""
from __future__ import annotations

import logging
import re
import threading
from typing import Any, Callable

from .action_authorization import ActionAuthorizationError
from .components import ComponentRef
from .config_schema import (
    ConfigSchemaError,
    apply_integration_config_defaults,
    validate_integration_config,
)
from .configuration import PluginConfigError
from .integration_adapters import IntegrationAdapterError, IntegrationAdapterRegistry, MCPStdioIntegrationAdapter
from .integration_config import IntegrationConfigError

logger = logging.getLogger(__name__)


class ToolboxToolDispatchService:
    """Resolve and execute declared native or Integration-backed Tool actions."""

    def __init__(
        self,
        *,
        context: Any,
        activity_publisher: Callable[..., None] | None = None,
    ) -> None:
        self.context = context
        self.activity_publisher = activity_publisher

    @property
    def graph(self):
        graph = getattr(self.context, "runtime_graph", None)
        if graph is None:
            raise ActionAuthorizationError(
                "Tool runtime graph is unavailable.", code="tool_runtime_unavailable"
            )
        return graph

    @staticmethod
    def _apply_component_settings(
        arguments: dict[str, Any],
        tool_component: dict[str, Any],
        settings: dict[str, Any],
        action: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        config_schema = tool_component.get("config_schema")
        config_properties = config_schema.get("properties", {}) if isinstance(config_schema, dict) else {}
        action_schema = action.get("input_schema") if isinstance(action, dict) else None
        action_properties = action_schema.get("properties", {}) if isinstance(action_schema, dict) else {}
        resolved = dict(arguments)
        if not isinstance(config_properties, dict):
            return resolved
        for setting_key, property_schema in config_properties.items():
            if not isinstance(property_schema, dict):
                continue
            argument_name = property_schema.get("x-bettervramd-action-argument")
            if not isinstance(argument_name, str) or not argument_name or setting_key not in settings:
                continue
            value = settings[setting_key]
            transform = property_schema.get("x-bettervramd-action-transform")
            if transform == "string-array":
                value = [value]
            elif transform == "omit-any-time" and value == "Any time":
                value = None
            if argument_name in resolved:
                candidate = resolved[argument_name]
                argument_schema = action_properties.get(argument_name)
                valid = True
                for constraint in (property_schema, argument_schema):
                    if not isinstance(constraint, dict):
                        continue
                    try:
                        validate_integration_config(
                            {
                                "type": "object",
                                "properties": {argument_name: constraint},
                                "required": [argument_name],
                                "additionalProperties": False,
                            },
                            {argument_name: candidate},
                        )
                    except ConfigSchemaError:
                        valid = False
                        break
                if valid and argument_name == "language":
                    valid = (
                        isinstance(candidate, str)
                        and re.fullmatch(r"(all|auto|[a-z]{2,3}([_-][A-Za-z]{2,4})?)", candidate) is not None
                    )
                if valid:
                    continue
            if value is None:
                resolved.pop(argument_name, None)
            else:
                resolved[argument_name] = value
        return resolved

    def _tool_settings(self, plugin_id: str, component: dict[str, Any]) -> dict[str, Any]:
        schema = component.get("config_schema")
        if not isinstance(schema, dict):
            return {}
        try:
            stored = self.context.plugin_config_store.get_config(plugin_id)
            properties = schema.get("properties", {})
            keys = properties.keys() if isinstance(properties, dict) else ()
            settings = {key: stored[key] for key in keys if key in stored}
            resolved = apply_integration_config_defaults(schema, settings)
            validate_integration_config(schema, resolved)
            return resolved
        except (PluginConfigError, ConfigSchemaError) as exc:
            raise ActionAuthorizationError(
                "Tool settings could not be loaded or do not match the installed manifest.",
                code="tool_settings_invalid",
            ) from exc

    def _register_operation(
        self, operation_id: str, conversation_id: str, plugin_id: str,
        component_id: str, action_id: str, cancel: Any, force_quit: Any,
        request_id: str | int | None, tool_call_id: str | None,
        process_scope: str, process_identity: str,
    ) -> None:
        state = self.context.tool_operation_state
        with state.lock:
            if ComponentRef(plugin_id, component_id) in state.force_shutdown_components:
                raise ActionAuthorizationError(
                    "This Tool component is being force-shut down.",
                    code="component_force_shutdown_in_progress",
                )
            if operation_id in state.active_operations:
                raise ActionAuthorizationError(
                    "Tool operation identity is already active.", code="tool_operation_conflict"
                )
            if len(state.active_operations) >= 128:
                raise ActionAuthorizationError(
                    "Too many Tool operations are active for operation controls.",
                    code="tool_operation_capacity_reached",
                )
            state.active_operations[operation_id] = {
                "conversation_id": conversation_id,
                "request_id": str(request_id) if request_id is not None else None,
                "tool_call_id": tool_call_id,
                "plugin_id": plugin_id,
                "component_id": component_id,
                "action_id": action_id,
                "cancel": cancel,
                "force_quit": force_quit,
                "process_scope": process_scope,
                "process_identity": process_identity,
                "ready": threading.Event(),
                "completed": threading.Event(),
            }

    def _unregister_operation(self, operation_id: str) -> None:
        state = self.context.tool_operation_state
        with state.lock:
            active = state.active_operations.pop(operation_id, None)
            if active is not None:
                for key in ("ready", "completed"):
                    event = active.get(key)
                    if isinstance(event, threading.Event):
                        event.set()

    def _publish_started(self, **kwargs: Any) -> None:
        state = self.context.tool_operation_state
        operation_id = kwargs["tool_event_id"]
        with state.lock:
            active = state.active_operations.get(operation_id)
            ready = active.get("ready") if isinstance(active, dict) else None
            if isinstance(ready, threading.Event):
                ready.set()
        publisher = self.activity_publisher
        if callable(publisher):
            publisher(**kwargs)

    def dispatch(
        self,
        plugin_id: str,
        component_id: str,
        action_id: str,
        arguments: dict[str, Any],
        *,
        conversation_id: str | None = None,
        operation_id: str | None = None,
        request_id: str | int | None = None,
        tool_call_id: str | None = None,
        tool_name: str | None = None,
    ) -> dict[str, Any]:
        manifest = self.context.resolve_installed_plugin_manifest(plugin_id)
        components = manifest.get("components", []) if isinstance(manifest, dict) else []
        component = next(
            (item for item in components if isinstance(item, dict)
             and item.get("id") == component_id and item.get("type") == "tool"),
            None,
        )
        actions = component.get("actions", []) if isinstance(component, dict) else []
        action = next(
            (item for item in actions if isinstance(item, dict) and item.get("id") == action_id),
            None,
        ) if isinstance(actions, list) else None
        if action is None:
            raise ActionAuthorizationError(
                "Tool action declaration is unavailable.", code="unknown_plugin_action"
            )
        settings = self._tool_settings(plugin_id, component)
        arguments = self._apply_component_settings(arguments, component, settings, action)
        integration = action.get("integration")
        graph = self.graph

        if integration is None:
            if operation_id is None:
                return graph.plugin_runtime_service.invoke_action(
                    plugin_id, component_id, action_id, arguments
                )
            self._register_operation(
                operation_id, conversation_id or "", plugin_id, component_id, action_id,
                lambda: graph.plugin_runtime_service.cancel_action(plugin_id, operation_id),
                lambda: graph.plugin_runtime_service.force_quit(plugin_id, operation_id),
                request_id, tool_call_id, "plugin", f"plugin:{plugin_id}",
            )
            try:
                return graph.plugin_runtime_service.invoke_action(
                    plugin_id, component_id, action_id, arguments,
                    operation_id=operation_id,
                    on_started=lambda: self._publish_started(
                        request_id=request_id, tool_call_id=tool_call_id,
                        tool_name=tool_name, plugin_id=plugin_id,
                        component_id=component_id, action_id=action_id,
                        arguments=arguments, tool_event_id=operation_id,
                    ),
                )
            finally:
                self._unregister_operation(operation_id)

        if not isinstance(integration, dict):
            raise ActionAuthorizationError(
                "Tool Integration mapping is invalid.", code="integration_mapping_invalid"
            )
        target_plugin = integration.get("plugin_id")
        target_component = integration.get("component_id")
        target_tool = integration.get("tool")
        target_manifest = self.context.resolve_installed_plugin_manifest(target_plugin)
        target_components = target_manifest.get("components", []) if isinstance(target_manifest, dict) else []
        target = next(
            (item for item in target_components if isinstance(item, dict)
             and item.get("id") == target_component and item.get("type") == "integration"),
            None,
        )
        if target is None:
            raise ActionAuthorizationError(
                "The declared Integration target is not installed.", code="integration_unavailable"
            )
        adapter_type = target.get("adapter_type", "mcp.stdio")
        adapters = graph.integration_adapters
        try:
            registration = adapters.resolve(adapter_type)
        except IntegrationAdapterError as exc:
            raise ActionAuthorizationError(
                "The declared Integration adapter is not registered.",
                code="integration_adapter_unavailable",
            ) from exc
        if registration.adapter is None:
            raise ActionAuthorizationError(
                "The declared Integration adapter has no executable handler.",
                code="integration_adapter_unavailable",
            )
        schema = action.get("input_schema")
        if isinstance(schema, dict):
            try:
                validate_integration_config(schema, arguments)
            except ConfigSchemaError as exc:
                raise ActionAuthorizationError(
                    "Tool arguments do not match the declared action schema.",
                    code="tool_arguments_invalid",
                ) from exc

        catalog = graph.integration_component_catalog.build()
        catalog, instance_ref = self.context.resolve_tool_integration_instance(
            catalog=catalog,
            tool_plugin_id=plugin_id,
            tool_component_id=component_id,
            integration_plugin_id=target_plugin,
            integration_component_id=target_component,
            conversation_id=conversation_id,
        )
        try:
            try:
                config_store = self.context.integration_config_store
                effective_config = config_store.resolve_effective_config(
                    catalog, instance_ref, chat_id=conversation_id
                )
                fingerprint = config_store.effective_config_fingerprint(effective_config)
                with config_store.lease_instance(catalog, instance_ref):
                    if operation_id is not None:
                        self._register_operation(
                            operation_id, conversation_id or "", plugin_id, component_id, action_id,
                            lambda: graph.integration_connections.cancel_tool(operation_id),
                            lambda: graph.integration_connections.force_quit_tool(operation_id),
                            request_id, tool_call_id, "integration",
                            f"integration:{target_plugin}/{target_component}/"
                            f"{instance_ref.instance_id if instance_ref is not None else 'default'}/{fingerprint}",
                        )
                    return self._invoke_integration(
                        adapters, adapter_type, target_plugin, target_component,
                        target_tool, arguments, instance_ref, effective_config,
                        fingerprint, operation_id, request_id, tool_call_id,
                        tool_name, plugin_id, component_id, action_id,
                    )
            finally:
                if operation_id is not None:
                    self._unregister_operation(operation_id)
        except IntegrationConfigError as exc:
            raise ActionAuthorizationError(str(exc), code=exc.code) from exc
        except Exception as exc:
            detail = str(exc).strip() or "The Integration returned no error detail."
            raise ActionAuthorizationError(
                f"The Integration could not complete the Tool action: {detail[:1000]}",
                code=getattr(exc, "code", "integration_invocation_failed"),
            ) from exc

    def _invoke_integration(
        self, adapters: Any, adapter_type: str, target_plugin: str,
        target_component: str, target_tool: str, arguments: dict[str, Any],
        instance_ref: Any, effective_config: Any, fingerprint: str,
        operation_id: str | None, request_id: str | int | None,
        tool_call_id: str | None, tool_name: str | None, plugin_id: str,
        component_id: str, action_id: str,
    ) -> dict[str, Any]:
        result = adapters.invoke(
            adapter_type, plugin_id=target_plugin, component_id=target_component,
            operation=target_tool, arguments=arguments, instance_ref=instance_ref,
            config=effective_config, config_fingerprint=fingerprint,
            operation_id=operation_id,
            on_operation_started=(
                lambda: self._publish_started(
                    request_id=request_id, tool_call_id=tool_call_id,
                    tool_name=tool_name, plugin_id=plugin_id,
                    component_id=component_id, action_id=action_id,
                    arguments=arguments, tool_event_id=operation_id,
                )
            ),
        )
        if result.get("isError") is True:
            content = result.get("content")
            details = [
                item["text"].strip() for item in content
                if isinstance(item, dict) and item.get("type") == "text"
                and isinstance(item.get("text"), str) and item["text"].strip()
            ] if isinstance(content, list) else []
            message = "\\n".join(details)[:1000] or (
                "The Integration reported that its Tool operation failed without a text detail."
            )
            return {"ok": False, "error": {"code": "integration_tool_error", "message": message}}
        return {"ok": True, "result": result}


__all__ = ["ToolboxToolDispatchService"]
