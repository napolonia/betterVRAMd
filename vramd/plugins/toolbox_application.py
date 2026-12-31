"""API-independent composition root for the canonical Toolbox application.

The application object is the shared ownership boundary used by API, CLI and
the future Runtime Owner. Constructing it creates stores and runtime objects,
but does not start package, Integration or Managed Service child processes.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any, Callable

from .action_authorization import ActionAuthorizationError, ActionExecutionContext
from .toolbox_application_context import ToolboxApplicationContext
from .toolbox_runtime_graph import ToolboxRuntimeGraph, create_toolbox_runtime_graph


@dataclass(slots=True)
class ToolboxApplication:
    """One canonical Toolbox context and its connected runtime graph."""

    context: ToolboxApplicationContext
    runtime_graph: ToolboxRuntimeGraph

    def shutdown(self) -> None:
        """Stop the canonical runtime graph before releasing its host owner."""
        self.runtime_graph.shutdown()


    @staticmethod
    def _plugin_id(payload: dict[str, Any]) -> str:
        plugin_id = payload.get("plugin_id")
        if not isinstance(plugin_id, str) or not plugin_id.strip() or len(plugin_id) > 128:
            raise ValueError("plugin_id must be a non-empty string of at most 128 characters.")
        return plugin_id

    @staticmethod
    def _validate_payload(
        payload: Any, *, allowed: set[str], required: set[str]
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Toolbox Runtime Owner payload must be an object.")
        if set(payload) - allowed:
            raise ValueError("Toolbox Runtime Owner payload contains unsupported fields.")
        if required - set(payload):
            raise ValueError("Toolbox Runtime Owner payload is missing required fields.")
        return payload

    def dispatch(self, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Dispatch the deliberately small, versioned Toolbox owner operation set."""
        if operation == "toolbox.tool.dispatch":
            data = self._validate_payload(
                payload,
                allowed={
                    "plugin_id", "component_id", "action_id", "arguments",
                    "conversation_id", "operation_id", "request_id",
                    "tool_call_id", "tool_name",
                },
                required={"plugin_id", "component_id", "action_id", "arguments"},
            )
            plugin_id = self._plugin_id(data)
            for field in ("component_id", "action_id"):
                value = data.get(field)
                if not isinstance(value, str) or not value or len(value) > 128:
                    raise ValueError(f"{field} must be non-empty text of at most 128 characters.")
            arguments = data.get("arguments")
            if not isinstance(arguments, dict):
                raise ValueError("arguments must be an object.")
            conversation_id = data.get("conversation_id")
            if conversation_id is not None and (
                not isinstance(conversation_id, str) or not conversation_id
                or len(conversation_id) > 256
            ):
                raise ValueError("conversation_id must be null or non-empty text of at most 256 characters.")
            operation_id = data.get("operation_id")
            if operation_id is not None and (
                not isinstance(operation_id, str) or not operation_id
                or len(operation_id) > 128
            ):
                raise ValueError("operation_id must be null or non-empty text of at most 128 characters.")
            request_id = data.get("request_id")
            if request_id is not None and (
                isinstance(request_id, bool)
                or not isinstance(request_id, (str, int))
                or not str(request_id)
                or len(str(request_id)) > 128
            ):
                raise ValueError("request_id must be null or bounded string/integer identity.")
            for field in ("tool_call_id", "tool_name"):
                value = data.get(field)
                if value is not None and (
                    not isinstance(value, str) or not value or len(value) > 256
                ):
                    raise ValueError(f"{field} must be null or non-empty text of at most 256 characters.")
            service = getattr(self.context, "tool_dispatch_service", None)
            if service is None:
                raise RuntimeError("Tool dispatch service is unavailable.")
            return service.dispatch(
                plugin_id,
                data["component_id"],
                data["action_id"],
                arguments,
                conversation_id=conversation_id,
                operation_id=operation_id,
                request_id=request_id,
                tool_call_id=data.get("tool_call_id"),
                tool_name=data.get("tool_name"),
            )

        if operation == "toolbox.tool.invoke":
            data = self._validate_payload(
                payload,
                allowed={
                    "plugin_id", "component_id", "action_id", "arguments",
                    "conversation_id", "request_id", "tool_call_id", "tool_name",
                },
                required={
                    "plugin_id", "component_id", "action_id", "arguments",
                    "conversation_id",
                },
            )
            plugin_id = self._plugin_id(data)
            for field in ("component_id", "action_id", "conversation_id"):
                value = data.get(field)
                if not isinstance(value, str) or not value.strip() or len(value) > 128:
                    raise ValueError(f"{field} must be non-empty text of at most 128 characters.")
            arguments = data.get("arguments")
            if not isinstance(arguments, dict):
                raise ValueError("arguments must be an object.")
            request_id = data.get("request_id")
            if request_id is not None and (
                isinstance(request_id, bool)
                or not isinstance(request_id, (str, int))
                or not str(request_id)
                or len(str(request_id)) > 128
            ):
                raise ValueError("request_id must be null or bounded string/integer identity.")
            for field in ("tool_call_id", "tool_name"):
                value = data.get(field)
                if value is not None and (
                    not isinstance(value, str) or not value or len(value) > 256
                ):
                    raise ValueError(f"{field} must be null or non-empty text of at most 256 characters.")

            # Authorization flags and approval tokens are deliberately absent
            # from the IPC contract. The owner creates the trusted context and
            # retains all approval capability material locally.
            try:
                execution_context = ActionExecutionContext(
                    "chat", data["conversation_id"], True, True
                )
            except ValueError as exc:
                raise ValueError("conversation_id is not a valid chat identity.") from exc
            service = getattr(self.context, "tool_invocation_service", None)
            if service is None:
                raise RuntimeError("Tool invocation service is unavailable.")
            try:
                result = service.invoke(
                    plugin_id,
                    data["component_id"],
                    data["action_id"],
                    arguments,
                    execution_context,
                    request_id=request_id,
                    tool_call_id=data.get("tool_call_id"),
                    tool_name=data.get("tool_name"),
                )
            except Exception as exc:
                error_code = getattr(exc, "code", "tool_invocation_failed")
                if not isinstance(error_code, str) or not error_code:
                    error_code = "tool_invocation_failed"
                error_message = (
                    str(exc)
                    if isinstance(exc, ActionAuthorizationError)
                    else "Tool action could not be invoked."
                )
                failure = {
                    "ok": False,
                    "error": {
                        "code": error_code[:128],
                        "message": error_message[:512],
                    },
                }
                event_id = getattr(exc, "tool_event_id", None)
                if (
                    isinstance(event_id, str)
                    and len(event_id) == 32
                    and all(char in "0123456789abcdef" for char in event_id)
                ):
                    failure["tool_event_id"] = event_id
                return failure
            if not isinstance(result, dict):
                raise RuntimeError("Tool invocation service returned an invalid result.")
            # asdict(ActionApprovalRequest) contains a tuple for permissions;
            # IPC accepts JSON arrays only, so normalize this public envelope.
            approval = result.get("approval_request")
            if isinstance(approval, dict) and isinstance(approval.get("permissions"), tuple):
                result = dict(result)
                result["approval_request"] = {
                    **approval,
                    "permissions": list(approval["permissions"]),
                }
            return result

        if operation == "toolbox.runtime.snapshot":
            self._validate_payload(payload, allowed=set(), required=set())
            return self.runtime_graph.toolbox_application_runtime.plugin_runtime_snapshot()

        if operation == "toolbox.runtime.auto-start":
            self._validate_payload(payload, allowed=set(), required=set())
            self.runtime_graph.toolbox_application_runtime.start_auto_start_tools()
            return {"started": True}

        if operation == "toolbox.runtime.start":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "tool_component_ids", "conversation_id", "integration_selections"},
                required={"plugin_id"},
            )
            plugin_id = self._plugin_id(data)
            tool_ids = data.get("tool_component_ids")
            if tool_ids is not None and (
                not isinstance(tool_ids, list)
                or any(not isinstance(item, str) or not item or len(item) > 128 for item in tool_ids)
                or len(set(tool_ids)) != len(tool_ids)
            ):
                raise ValueError("tool_component_ids must be a list of unique non-empty component IDs.")
            conversation_id = data.get("conversation_id")
            if conversation_id is not None and (
                not isinstance(conversation_id, str) or not conversation_id or len(conversation_id) > 256
            ):
                raise ValueError("conversation_id must be null or a non-empty string of at most 256 characters.")
            selections = data.get("integration_selections")
            if selections is not None:
                if not isinstance(selections, list):
                    raise ValueError("integration_selections must be a list.")
                for item in selections:
                    if not isinstance(item, dict) or set(item) != {
                        "tool_plugin_id", "tool_component_id", "integration_plugin_id",
                        "integration_component_id", "instance_id",
                    } or any(not isinstance(value, str) or not value or len(value) > 128 for value in item.values()):
                        raise ValueError("integration_selections contains an invalid selection.")
            return self.runtime_graph.toolbox_application_runtime.start_plugin_components(
                plugin_id,
                tool_component_ids=tool_ids,
                conversation_id=conversation_id,
                integration_selections=selections,
            )

        if operation == "toolbox.runtime.stop":
            data = self._validate_payload(
                payload, allowed={"plugin_id"}, required={"plugin_id"}
            )
            return self.runtime_graph.toolbox_application_runtime.stop_plugin_components(
                self._plugin_id(data)
            )

        if operation == "toolbox.runtime.force-shutdown":
            data = self._validate_payload(
                payload, allowed={"plugin_id"}, required={"plugin_id"}
            )
            return self.runtime_graph.toolbox_application_runtime.force_shutdown_plugin_components(
                self._plugin_id(data)
            )

        raise ValueError(f"Unsupported Toolbox Runtime Owner operation: {operation!r}.")


def create_toolbox_application(
    config: Any,
    *,
    conversation_database_provider: Callable[[], Any] | None = None,
    discover_plugins: Callable[[Any, Path], Any] | None = None,
    python_executable: str = sys.executable,
    application_package: str | Path | None = None,
    runtime_roots: tuple[str | Path, ...] | None = None,
    dispatch_tool_action: Callable[..., dict[str, Any]] | None = None,
) -> ToolboxApplication:
    """Create the owner-neutral Toolbox application without starting children.

    The host supplies only external capabilities that genuinely belong outside
    Toolbox (the durable conversation database and package discovery adapter).
    All stores, policy services and process runtimes are created once here.
    """
    context = ToolboxApplicationContext(
        config,
        discover_plugins=discover_plugins,
        conversation_database_provider=conversation_database_provider,
    )
    resolved_application_package = (
        Path(application_package)
        if application_package is not None
        else Path(__file__).resolve().parents[1]
    )
    resolved_runtime_roots = (
        tuple(Path(root) for root in runtime_roots)
        if runtime_roots is not None
        else tuple(dict.fromkeys((Path(sys.prefix), Path(sys.base_prefix))))
    )
    runtime_graph = create_toolbox_runtime_graph(
        config=config,
        registry=context.registry,
        plugin_root=context.plugin_root,
        installation_state_store=context.installation_state_store,
        integration_config_store=context.integration_config_store,
        credential_store_state=context.credential_store_state,
        sandbox_policy_store=context.sandbox_policy_store,
        plugin_runtime_enabled=bool(getattr(config, "plugin_runtime_enabled", False)),
        python_executable=python_executable,
        application_package=resolved_application_package,
        runtime_roots=resolved_runtime_roots,
        start_service_dependencies=context.start_service_dependencies,
        stop_service_dependencies=context.stop_service_dependencies,
        resolve_tool_integration_instance=context.resolve_tool_integration_instance,
        resolve_plugin_manifest=context.resolve_installed_plugin_manifest,
        discover_plugins=context.discover_installed_plugins,
        get_auto_start_enabled=context.get_auto_start_enabled,
        get_plugin_config=context.get_plugin_config,
        review_tool_availability=context.review_tool_availability,
        tool_operations_lock=context.tool_operation_state.lock,
        active_tool_operations=context.tool_operation_state.active_operations,
        force_shutdown_components=context.tool_operation_state.force_shutdown_components,
        tool_operation_control=context.tool_operation_control,
        stop_integration_connection=context.stop_integration_connection,
        stop_package_components=context.stop_package_components,
    )
    context.bind_runtime_graph(runtime_graph)
    context.bind_tool_invocation_service(dispatch=dispatch_tool_action)
    return ToolboxApplication(context=context, runtime_graph=runtime_graph)


__all__ = ["ToolboxApplication", "create_toolbox_application"]
