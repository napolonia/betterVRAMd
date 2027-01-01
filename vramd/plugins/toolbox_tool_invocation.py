"""Application-owned authorization and Tool lifecycle for chat and CLI scopes."""
from __future__ import annotations

from dataclasses import asdict
import logging
import threading
import time
import uuid
from typing import Any, Callable

from .action_authorization import ActionAuthorizationError, ActionExecutionContext
from ..db import ConversationNotFoundError

logger = logging.getLogger(__name__)


class ToolboxToolInvocationService:
    """Owns authorized Tool dispatch and its scope-specific event lifecycle.

    Chat events use the canonical conversation database. CLI events and
    approval state remain in memory until the CLI session closes. Both paths
    use the same authorization, availability and trusted dispatch services.
    """

    MAX_EPHEMERAL_EVENTS = 512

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
        self._ephemeral_lock = threading.RLock()
        self._ephemeral_events: dict[str, dict[str, Any]] = {}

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
        if (
            not isinstance(context, ActionExecutionContext)
            or context.scope_type not in {"chat", "cli"}
        ):
            raise ActionAuthorizationError(
                "A trusted chat or CLI execution context is required for Tool invocation.",
                code="action_context_required",
            )

        self.availability.require_available(plugin_id, component_id, context.scope_id)
        if context.scope_type == "cli":
            return self._invoke_ephemeral(
                plugin_id, component_id, action_id, arguments, context,
                approval_token=approval_token,
                tool_event_id=tool_event_id,
                new_tool_event_id=new_tool_event_id,
                request_id=request_id,
                tool_call_id=tool_call_id,
                tool_name=tool_name,
                timeout=timeout,
            )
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
                if not isinstance(response, dict):
                    safe_error = {
                        "code": "tool_action_response_invalid",
                        "message": "Tool action returned an invalid response.",
                    }
                    service._update_ephemeral_event(
                        context.scope_id, event_id, "failed", error=safe_error
                    )
                    raise ActionAuthorizationError(
                        safe_error["message"], code=safe_error["code"]
                    )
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


    def _update_ephemeral_event(
        self,
        scope_id: str,
        event_id: str,
        status: str,
        *,
        result: Any = None,
        error: dict[str, Any] | None = None,
        approval_request_id: str | None = None,
        approval_request: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        with self._ephemeral_lock:
            event = self._ephemeral_events.get(event_id)
            if event is None or event.get("conversation_id") != scope_id:
                raise ActionAuthorizationError(
                    "CLI Tool event was not found in this session.",
                    code="tool_event_not_found",
                )
            event["status"] = status
            event["updated_at"] = time.time()
            event.pop("approval_request_id", None)
            event.pop("approval_request", None)
            if status == "completed" or result is not None:
                event["result"] = result
            if error is not None:
                event["error"] = dict(error)
            if approval_request_id is not None:
                event["approval_request_id"] = approval_request_id
            if approval_request is not None:
                event["approval_request"] = dict(approval_request)
            return dict(event)

    def get_cli_tool_event(
        self, scope_id: str, tool_event_id: str
    ) -> dict[str, Any]:
        """Read a bounded CLI event status without falling back to conversation storage."""
        if (
            not isinstance(scope_id, str) or not scope_id.startswith("cli-")
            or not isinstance(tool_event_id, str) or len(tool_event_id) != 32
            or any(char not in "0123456789abcdef" for char in tool_event_id)
        ):
            raise ActionAuthorizationError(
                "CLI Tool event identity is invalid.", code="tool_event_not_found"
            )
        with self._ephemeral_lock:
            event = self._ephemeral_events.get(tool_event_id)
            if not isinstance(event, dict) or event.get("conversation_id") != scope_id:
                raise ActionAuthorizationError(
                    "CLI Tool event was not found in this session.",
                    code="tool_event_not_found",
                )
            return {
                "tool_event_id": tool_event_id,
                "session_id": scope_id,
                "status": event.get("status"),
                **({"result": event["result"]} if "result" in event else {}),
                **({"error": dict(event["error"])} if isinstance(event.get("error"), dict) else {}),
                **({"approval_request": dict(event["approval_request"])} if isinstance(event.get("approval_request"), dict) else {}),
            }

    def get_tool_event(self, tool_event_id: str) -> dict[str, Any]:
        """Read an in-memory CLI event, falling back to the canonical chat store."""
        with self._ephemeral_lock:
            event = self._ephemeral_events.get(tool_event_id)
            if event is not None:
                return dict(event)
        database = self._database_provider()
        if database is None:
            raise ActionAuthorizationError(
                "Tool event was not found.", code="tool_event_not_found"
            )
        return database.get_tool_event(tool_event_id)

    def clear_cli_scope(self, scope_id: str) -> int:
        """Discard one CLI session's events and session-only approval state."""
        if not isinstance(scope_id, str) or not scope_id.startswith("cli-"):
            raise ActionAuthorizationError(
                "CLI session identity is invalid.", code="action_context_required"
            )
        with self._ephemeral_lock:
            scoped = {
                event_id: event
                for event_id, event in self._ephemeral_events.items()
                if event.get("conversation_id") == scope_id
            }
            if any(event.get("status") == "running" for event in scoped.values()):
                raise ActionAuthorizationError(
                    "CLI session still has an active Tool operation.",
                    code="tool_session_operations_active",
                )
            for event_id in scoped:
                self._ephemeral_events.pop(event_id, None)
                self.consume_cancel_request(event_id)
                self.consume_force_quit_request(event_id)
        self.authorization.clear_scope("cli", scope_id)
        return len(scoped)

    def resolve_cli_approval(
        self,
        scope_id: str,
        request_id: str,
        tool_event_id: str,
        decision: str,
    ) -> dict[str, Any]:
        """Resolve a CLI approval without reading or writing conversation storage."""
        if (
            not isinstance(scope_id, str) or not scope_id.startswith("cli-")
            or not isinstance(request_id, str) or not request_id
            or not isinstance(tool_event_id, str) or len(tool_event_id) != 32
            or any(char not in "0123456789abcdef" for char in tool_event_id)
            or not isinstance(decision, str)
            or decision not in {"allow_once", "remember", "deny"}
        ):
            raise ActionAuthorizationError(
                "CLI approval decision is invalid.", code="approval_decision_invalid"
            )
        with self._ephemeral_lock:
            event = self._ephemeral_events.get(tool_event_id)
            event = dict(event) if isinstance(event, dict) else None
        if (
            event is None
            or event.get("conversation_id") != scope_id
            or event.get("status") != "awaiting_approval"
            or event.get("approval_request_id") != request_id
            or not isinstance(event.get("arguments"), dict)
        ):
            raise ActionAuthorizationError(
                "Pending CLI Tool approval was not found or no longer matches.",
                code="tool_event_not_pending",
            )
        plugin_id = event.get("plugin_id")
        component_id = event.get("component_id")
        action_id = event.get("action_id")
        if not all(isinstance(value, str) and value for value in (
            plugin_id, component_id, action_id
        )):
            raise ActionAuthorizationError(
                "Pending CLI Tool event is invalid.", code="tool_event_not_pending"
            )
        context = ActionExecutionContext(
            "cli", scope_id, True, True, tool_event_id
        )
        if decision == "deny":
            self.authorization.deny_for_context(
                request_id, plugin_id, component_id, action_id, context
            )
            error = {
                "code": "user_denied",
                "message": "The user denied this Tool action.",
            }
            self._update_ephemeral_event(
                scope_id, tool_event_id, "cancelled", error=error
            )
            return {
                "ok": False, "status": "cancelled",
                "tool_event_id": tool_event_id, "error": error,
            }

        self.availability.require_available(plugin_id, component_id, scope_id)
        approval_token = None
        if decision == "allow_once":
            approval_token = self.authorization.approve_once_for_context(
                request_id, plugin_id, component_id, action_id, context
            )
        else:
            self.authorization.remember_for_context(
                request_id, plugin_id, component_id, action_id, context
            )
        return self.invoke(
            plugin_id, component_id, action_id, event["arguments"], context,
            approval_token=approval_token,
            tool_event_id=tool_event_id,
            request_id=event.get("request_id"),
            tool_call_id=event.get("tool_call_id"),
            tool_name=event.get("tool_name"),
        )

    def _invoke_ephemeral(
        self,
        plugin_id: str,
        component_id: str,
        action_id: str,
        arguments: dict[str, Any],
        context: ActionExecutionContext,
        *,
        approval_token: str | None,
        tool_event_id: str | None,
        new_tool_event_id: str | None,
        request_id: str | int | None,
        tool_call_id: str | None,
        tool_name: str | None,
        timeout: float,
    ) -> dict[str, Any]:
        """Authorize and dispatch a CLI Tool action using only session memory."""
        if tool_event_id is None:
            event_id = new_tool_event_id or uuid.uuid4().hex
            if (
                not isinstance(event_id, str) or len(event_id) != 32
                or any(char not in "0123456789abcdef" for char in event_id)
            ):
                raise ActionAuthorizationError(
                    "New CLI Tool event identity is invalid.",
                    code="tool_event_identity_invalid",
                )
            now = time.time()
            event = {
                "id": event_id,
                "conversation_id": context.scope_id,
                "scope_type": "cli",
                "plugin_id": plugin_id,
                "component_id": component_id,
                "action_id": action_id,
                "request_id": request_id,
                "tool_call_id": tool_call_id,
                "tool_name": tool_name,
                "arguments": dict(arguments),
                "status": "pending",
                "created_at": now,
                "updated_at": now,
            }
            with self._ephemeral_lock:
                if event_id in self._ephemeral_events:
                    raise ActionAuthorizationError(
                        "CLI Tool event identity is already in use.",
                        code="tool_event_identity_invalid",
                    )
                if len(self._ephemeral_events) >= self.MAX_EPHEMERAL_EVENTS:
                    terminal = sorted(
                        (
                            (key, value.get("updated_at", 0.0))
                            for key, value in self._ephemeral_events.items()
                            if value.get("status") in {
                                "completed", "failed", "cancelled", "interrupted"
                            }
                        ),
                        key=lambda item: item[1],
                    )
                    for old_event_id, _updated_at in terminal:
                        if len(self._ephemeral_events) < self.MAX_EPHEMERAL_EVENTS:
                            break
                        self._ephemeral_events.pop(old_event_id, None)
                if len(self._ephemeral_events) >= self.MAX_EPHEMERAL_EVENTS:
                    raise ActionAuthorizationError(
                        "CLI Tool event capacity is full; close the CLI session and retry.",
                        code="tool_event_capacity_exceeded",
                    )
                self._ephemeral_events[event_id] = event
            event_status = "pending"
        else:
            if new_tool_event_id is not None:
                raise ActionAuthorizationError(
                    "A continued CLI Tool event cannot supply a new identity.",
                    code="tool_event_identity_invalid",
                )
            if (
                not isinstance(tool_event_id, str) or len(tool_event_id) != 32
                or any(char not in "0123456789abcdef" for char in tool_event_id)
            ):
                raise ActionAuthorizationError(
                    "CLI Tool event identity is invalid.",
                    code="tool_event_identity_invalid",
                )
            with self._ephemeral_lock:
                event = self._ephemeral_events.get(tool_event_id)
                event = dict(event) if isinstance(event, dict) else None
            if (
                event is None
                or event.get("conversation_id") != context.scope_id
                or event.get("plugin_id") != plugin_id
                or event.get("component_id") != component_id
                or event.get("action_id") != action_id
                or event.get("arguments") != arguments
                or event.get("status") != "awaiting_approval"
            ):
                raise ActionAuthorizationError(
                    "CLI Tool event cannot be continued with this action or session.",
                    code="tool_event_continuation_invalid",
                )
            event_id = tool_event_id
            event_status = "awaiting_approval"

        event_context = ActionExecutionContext(
            "cli", context.scope_id, context.tools_enabled,
            context.tool_active, event_id,
        )
        dispatch_started = False
        service = self

        class _EventRecordingRuntime:
            def invoke_action(_self, *_args, **_kwargs):
                nonlocal dispatch_started
                service._update_ephemeral_event(
                    context.scope_id, event_id, "running"
                )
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
                        service._update_ephemeral_event(
                            context.scope_id, event_id, "interrupted",
                            error={
                                "code": "user_force_quit",
                                "message": "The user force-quit this Tool operation.",
                            },
                        )
                        raise
                    if code == "tool_operation_cancelled" or cancel_requested:
                        service._update_ephemeral_event(
                            context.scope_id, event_id, "cancelled",
                            error={
                                "code": "user_cancelled",
                                "message": "The user cancelled this Tool operation.",
                            },
                        )
                        raise
                    if not isinstance(code, str) or not code:
                        code = "tool_invocation_failed"
                    service._update_ephemeral_event(
                        context.scope_id, event_id, "failed",
                        error={
                            "code": code[:128],
                            "message": "Tool action failed during execution.",
                        },
                    )
                    raise

                service.consume_cancel_request(event_id)
                service.consume_force_quit_request(event_id)
                if response.get("ok") is True:
                    service._update_ephemeral_event(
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
                    service._update_ephemeral_event(
                        context.scope_id, event_id, "failed", error=safe_error
                    )
                    return {"ok": False, "error": safe_error}
                return response

        try:
            response = self.authorization.invoke(
                _EventRecordingRuntime(), plugin_id, component_id, action_id,
                arguments, event_context, approval_token=approval_token,
                timeout=timeout,
            )
        except ActionAuthorizationError as exc:
            if exc.approval_request is not None:
                approval = asdict(exc.approval_request)
                self._update_ephemeral_event(
                    context.scope_id, event_id, "awaiting_approval",
                    approval_request_id=exc.approval_request.request_id,
                    approval_request=approval,
                )
                return {
                    "ok": False,
                    "error": {"code": exc.code, "message": str(exc)},
                    "approval_request": approval,
                    "tool_event_id": event_id,
                }
            if event_status in {"pending", "awaiting_approval"} and not dispatch_started:
                self._update_ephemeral_event(
                    context.scope_id, event_id, "failed",
                    error={
                        "code": exc.code[:128],
                        "message": "Tool action was not authorized.",
                    },
                )
            try:
                exc.tool_event_id = event_id
            except Exception:
                pass
            raise
        except Exception as exc:
            if event_status in {"pending", "awaiting_approval"} and not dispatch_started:
                self._update_ephemeral_event(
                    context.scope_id, event_id, "failed",
                    error={
                        "code": "tool_invocation_failed",
                        "message": "Tool action could not be invoked.",
                    },
                )
            try:
                exc.tool_event_id = event_id
            except Exception:
                pass
            raise

        return {**response, "tool_event_id": event_id}


__all__ = ["ToolboxToolInvocationService"]
