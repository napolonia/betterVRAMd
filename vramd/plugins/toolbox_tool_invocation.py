"""Application-owned authorization and durable lifecycle for Tool actions."""
from __future__ import annotations

from dataclasses import asdict
import logging
from typing import Any, Callable

from .action_authorization import ActionAuthorizationError, ActionExecutionContext
from ..db import ConversationNotFoundError

logger = logging.getLogger(__name__)


class ToolboxToolInvocationService:
    """Owns the durable Tool-event transaction around authorized dispatch.

    The host supplies the canonical database, authorization/availability
    services, and the trusted dispatch capability. The service never creates
    a second runtime or conversation database.
    """

    def __init__(
        self,
        *,
        database_provider: Callable[[], Any],
        availability: Any,
        authorization: Any,
        dispatch: Callable[..., dict[str, Any]],
        consume_cancel_request: Callable[[str], bool],
        consume_force_quit_request: Callable[[str], bool],
    ) -> None:
        self._database_provider = database_provider
        self.availability = availability
        self.authorization = authorization
        self.dispatch = dispatch
        self.consume_cancel_request = consume_cancel_request
        self.consume_force_quit_request = consume_force_quit_request

    def invoke(
        self,
        plugin_id: str,
        component_id: str,
        action_id: str,
        arguments: dict[str, Any],
        context: ActionExecutionContext,
        *,
        approval_token: str | None = None,
        tool_event_id: str | None = None,
        new_tool_event_id: str | None = None,
        request_id: str | int | None = None,
        tool_call_id: str | None = None,
        tool_name: str | None = None,
        timeout: float = 30.0,
    ) -> dict[str, Any]:
        """Authorize, dispatch, and persist the complete Tool event lifecycle."""
        if not isinstance(context, ActionExecutionContext) or context.scope_type != "chat":
            raise ActionAuthorizationError(
                "A trusted chat execution context is required for Tool invocation.",
                code="action_context_required",
            )

        self.availability.require_available(plugin_id, component_id, context.scope_id)
        database = self._database_provider()
        if database is None:
            raise ActionAuthorizationError(
                "Persistent conversation history is required for Tool invocation.",
                code="tool_event_storage_unavailable",
            )
        try:
            conversation = database.get_conversation(context.scope_id)
        except ConversationNotFoundError as exc:
            raise ActionAuthorizationError(
                "Conversation not found.", code="action_context_not_found"
            ) from exc

        if tool_event_id is None:
            if new_tool_event_id is not None and (
                not isinstance(new_tool_event_id, str)
                or len(new_tool_event_id) != 32
                or any(char not in "0123456789abcdef" for char in new_tool_event_id)
            ):
                raise ActionAuthorizationError(
                    "New Tool event identity is invalid.",
                    code="tool_event_identity_invalid",
                )
            event = database.create_tool_event(
                context.scope_id, plugin_id, component_id, action_id,
                request_id=request_id, arguments=arguments, status="pending",
                event_id=new_tool_event_id,
                tool_call_id=tool_call_id, tool_name=tool_name,
            )
            event_id = event["id"]
            event_status = "pending"
        else:
            if new_tool_event_id is not None:
                raise ActionAuthorizationError(
                    "A continued Tool event cannot supply a new event identity.",
                    code="tool_event_identity_invalid",
                )
            if (
                not isinstance(tool_event_id, str)
                or len(tool_event_id) != 32
                or any(char not in "0123456789abcdef" for char in tool_event_id)
            ):
                raise ActionAuthorizationError(
                    "Tool event identity is invalid.", code="tool_event_identity_invalid"
                )
            event = next(
                (item for item in conversation.get("tool_events", [])
                 if item.get("id") == tool_event_id),
                None,
            )
            if (
                event is None
                or event.get("plugin_id") != plugin_id
                or event.get("component_id") != component_id
                or event.get("action_id") != action_id
                or event.get("arguments") != arguments
                or event.get("status") != "awaiting_approval"
            ):
                raise ActionAuthorizationError(
                    "Tool event cannot be continued with this action, arguments, or conversation.",
                    code="tool_event_continuation_invalid",
                )
            event_id = tool_event_id
            event_status = "awaiting_approval"

        event_context = ActionExecutionContext(
            context.scope_type, context.scope_id, context.tools_enabled,
            context.tool_active, event_id,
        )
        dispatch_started = False
        service = self

        class _EventRecordingRuntime:
            def invoke_action(_self, *_args, **_kwargs):
                nonlocal dispatch_started
                database.update_tool_event(context.scope_id, event_id, "running")
                dispatch_started = True
                try:
                    response = service.dispatch(
                        plugin_id, component_id, action_id, arguments,
                        conversation_id=context.scope_id,
                        operation_id=event_id,
                        request_id=request_id,
                        tool_call_id=tool_call_id,
                        tool_name=tool_name,
                    )
                except Exception as exc:
                    code = getattr(exc, "code", None)
                    force_quit_requested = service.consume_force_quit_request(event_id)
                    cancel_requested = service.consume_cancel_request(event_id)
                    if force_quit_requested:
                        database.update_tool_event(
                            context.scope_id, event_id, "interrupted",
                            error={
                                "code": "user_force_quit",
                                "message": "The user force-quit this Tool operation.",
                            },
                        )
                        raise
                    if code == "tool_operation_cancelled" or cancel_requested:
                        database.update_tool_event(
                            context.scope_id, event_id, "cancelled",
                            error={
                                "code": "user_cancelled",
                                "message": "The user cancelled this Tool operation.",
                            },
                        )
                        raise
                    if not isinstance(code, str) or not code:
                        code = "tool_invocation_failed"
                    try:
                        database.update_tool_event(
                            context.scope_id, event_id, "failed",
                            error={
                                "code": code[:128],
                                "message": "Tool action failed during execution.",
                            },
                        )
                    except Exception:
                        logger.exception("Could not persist failed Tool event %s", event_id)
                    raise

                # A normal result wins if completion races a cancellation request.
                service.consume_cancel_request(event_id)
                service.consume_force_quit_request(event_id)
                if response.get("ok") is True:
                    database.update_tool_event(
                        context.scope_id, event_id, "completed",
                        result=response.get("result"),
                    )
                else:
                    plugin_error = response.get("error")
                    code = plugin_error.get("code") if isinstance(plugin_error, dict) else None
                    if not isinstance(code, str) or not code:
                        code = "tool_action_failed"
                    safe_error = {
                        "code": code[:128],
                        "message": "Tool action reported failure.",
                    }
                    database.update_tool_event(
                        context.scope_id, event_id, "failed", error=safe_error,
                    )
                    # Plugin-declared error text is untrusted and is not persisted.
                    return {"ok": False, "error": safe_error}
                return response

        try:
            response = self.authorization.invoke(
                _EventRecordingRuntime(), plugin_id, component_id, action_id,
                arguments, event_context, approval_token=approval_token,
                timeout=timeout,
            )
        except ActionAuthorizationError as exc:
            try:
                exc.tool_event_id = event_id
            except Exception:
                pass
            if exc.approval_request is not None:
                if event_status == "pending":
                    database.update_tool_event(context.scope_id, event_id, "awaiting_approval")
                return {
                    "ok": False,
                    "error": {"code": exc.code, "message": str(exc)},
                    "approval_request": asdict(exc.approval_request),
                    "tool_event_id": event_id,
                }
            if event_status in {"pending", "awaiting_approval"} and not dispatch_started:
                database.update_tool_event(
                    context.scope_id, event_id, "failed",
                    error={
                        "code": exc.code[:128],
                        "message": "Tool action was not authorized.",
                    },
                )
            raise
        except Exception as exc:
            try:
                exc.tool_event_id = event_id
            except Exception:
                pass
            if event_status in {"pending", "awaiting_approval"} and not dispatch_started:
                try:
                    database.update_tool_event(
                        context.scope_id, event_id, "failed",
                        error={
                            "code": "tool_invocation_failed",
                            "message": "Tool action could not be invoked.",
                        },
                    )
                except Exception:
                    logger.exception("Could not persist rejected Tool event %s", event_id)
            raise

        return {**response, "tool_event_id": event_id}


__all__ = ["ToolboxToolInvocationService"]
