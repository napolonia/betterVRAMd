"""API-independent composition root for the canonical Toolbox application.

The application object is the shared ownership boundary used by API, CLI and
the future Runtime Owner. Constructing it creates stores and runtime objects,
but does not start package, Integration or Managed Service child processes.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
import threading
import time
import sys
from typing import Any, Callable

from .action_authorization import ActionAuthorizationError, ActionExecutionContext
from .package import PackageInspectionError
from .package_management import PackageManagementService, PackageManagementServiceError
from .python_artifact_cache import PythonArtifactCache
from .toolbox_application_context import ToolboxApplicationContext
from .toolbox_runtime_graph import ToolboxRuntimeGraph, create_toolbox_runtime_graph


@dataclass(slots=True)
class ToolboxApplication:
    """One canonical Toolbox context and its connected runtime graph."""

    context: ToolboxApplicationContext
    runtime_graph: ToolboxRuntimeGraph
    _package_install_progress_lock: threading.RLock = field(
        default_factory=threading.RLock, init=False, repr=False
    )
    _package_install_progress: dict[str, dict[str, Any]] = field(
        default_factory=dict, init=False, repr=False
    )

    _MAX_PACKAGE_INSTALL_PROGRESS_OPERATIONS = 16
    _MAX_PACKAGE_INSTALL_PROGRESS_EVENTS = 512

    def _begin_package_install_progress(self, operation_id: str) -> None:
        now = time.monotonic()
        with self._package_install_progress_lock:
            completed = sorted(
                (
                    (key, value.get("finished_at", 0.0))
                    for key, value in self._package_install_progress.items()
                    if value.get("finished")
                ),
                key=lambda item: item[1],
            )
            while len(self._package_install_progress) >= self._MAX_PACKAGE_INSTALL_PROGRESS_OPERATIONS and completed:
                key, _ = completed.pop(0)
                self._package_install_progress.pop(key, None)
            if operation_id in self._package_install_progress:
                raise ValueError("package install operation_id is already in use.")
            if len(self._package_install_progress) >= self._MAX_PACKAGE_INSTALL_PROGRESS_OPERATIONS:
                raise RuntimeError("Too many package installations are already being tracked.")
            self._package_install_progress[operation_id] = {
                "started": True,
                "finished": False,
                "next_sequence": 1,
                "events": [],
                "started_at": now,
            }

    def _record_package_install_progress(self, operation_id: str, message: str) -> None:
        safe_message = str(message).strip()[:512]
        if not safe_message:
            return
        with self._package_install_progress_lock:
            state = self._package_install_progress.get(operation_id)
            if state is None or state.get("finished"):
                return
            sequence = state["next_sequence"]
            state["next_sequence"] = sequence + 1
            state["events"].append({"sequence": sequence, "message": safe_message})
            if len(state["events"]) > self._MAX_PACKAGE_INSTALL_PROGRESS_EVENTS:
                del state["events"][:-self._MAX_PACKAGE_INSTALL_PROGRESS_EVENTS]

    def _finish_package_install_progress(self, operation_id: str) -> None:
        with self._package_install_progress_lock:
            state = self._package_install_progress.get(operation_id)
            if state is not None:
                state["finished"] = True
                state["finished_at"] = time.monotonic()

    def _get_package_install_progress(
        self, operation_id: str, after_sequence: int
    ) -> dict[str, Any]:
        with self._package_install_progress_lock:
            state = self._package_install_progress.get(operation_id)
            if state is None:
                return {
                    "started": False, "finished": False,
                    "events": [], "last_sequence": 0,
                }
            events = [
                dict(event) for event in state["events"]
                if event["sequence"] > after_sequence
            ]
            return {
                "started": True,
                "finished": bool(state["finished"]),
                "events": events,
                "last_sequence": state["next_sequence"] - 1,
            }

    def _close_package_install_progress(self, operation_id: str) -> dict[str, Any]:
        with self._package_install_progress_lock:
            state = self._package_install_progress.get(operation_id)
            if state is None:
                return {"closed": False}
            if not state.get("finished"):
                raise RuntimeError("Package installation progress is still active.")
            self._package_install_progress.pop(operation_id, None)
            return {"closed": True}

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
            new_tool_event_id = data.get("new_tool_event_id")
            if new_tool_event_id is not None and (
                not isinstance(new_tool_event_id, str)
                or len(new_tool_event_id) != 32
                or any(char not in "0123456789abcdef" for char in new_tool_event_id)
            ):
                raise ValueError(
                    "new_tool_event_id must be a 32-character lowercase hexadecimal identity."
                )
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
                    "new_tool_event_id",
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
            new_tool_event_id = data.get("new_tool_event_id")
            if new_tool_event_id is not None and (
                not isinstance(new_tool_event_id, str)
                or len(new_tool_event_id) != 32
                or any(char not in "0123456789abcdef" for char in new_tool_event_id)
            ):
                raise ValueError(
                    "new_tool_event_id must be a 32-character lowercase hexadecimal identity."
                )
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
            invocation_kwargs = {
                "request_id": request_id,
                "tool_call_id": data.get("tool_call_id"),
                "tool_name": data.get("tool_name"),
            }
            if new_tool_event_id is not None:
                invocation_kwargs["new_tool_event_id"] = new_tool_event_id
            try:
                result = service.invoke(
                    plugin_id,
                    data["component_id"],
                    data["action_id"],
                    arguments,
                    execution_context,
                    **invocation_kwargs,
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

        if operation == "toolbox.cli.tool.invoke":
            data = self._validate_payload(
                payload,
                allowed={
                    "plugin_id", "component_id", "action_id", "arguments",
                    "session_id", "request_id", "tool_call_id", "tool_name",
                    "new_tool_event_id",
                },
                required={
                    "plugin_id", "component_id", "action_id", "arguments",
                    "session_id",
                },
            )
            plugin_id = self._plugin_id(data)
            for field in ("component_id", "action_id"):
                value = data.get(field)
                if not isinstance(value, str) or not value.strip() or len(value) > 128:
                    raise ValueError(f"{field} must be non-empty text of at most 128 characters.")
            session_id = data["session_id"]
            if (
                not isinstance(session_id, str) or not session_id.startswith("cli-")
                or len(session_id) > 128
            ):
                raise ValueError("session_id must be a valid CLI session identity.")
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
            new_event_id = data.get("new_tool_event_id")
            if new_event_id is not None and (
                not isinstance(new_event_id, str) or len(new_event_id) != 32
                or any(char not in "0123456789abcdef" for char in new_event_id)
            ):
                raise ValueError("new_tool_event_id must be a 32-character lowercase hexadecimal identity.")
            service = getattr(self.context, "tool_invocation_service", None)
            if service is None:
                raise RuntimeError("Tool invocation service is unavailable.")
            try:
                result = service.invoke(
                    plugin_id, data["component_id"], data["action_id"], arguments,
                    ActionExecutionContext("cli", session_id, True, True),
                    request_id=request_id,
                    tool_call_id=data.get("tool_call_id"),
                    tool_name=data.get("tool_name"),
                    new_tool_event_id=new_event_id,
                )
            except Exception as exc:
                code = getattr(exc, "code", "tool_invocation_failed")
                if not isinstance(code, str) or not code:
                    code = "tool_invocation_failed"
                failure = {
                    "ok": False,
                    "error": {
                        "code": code[:128],
                        "message": (
                            str(exc)[:512]
                            if isinstance(exc, ActionAuthorizationError)
                            else "Tool action could not be invoked."
                        ),
                    },
                }
                event_id = getattr(exc, "tool_event_id", None)
                if isinstance(event_id, str) and len(event_id) == 32:
                    failure["tool_event_id"] = event_id
                return failure
            if not isinstance(result, dict):
                raise RuntimeError("Tool invocation service returned an invalid result.")
            approval = result.get("approval_request")
            if isinstance(approval, dict) and isinstance(approval.get("permissions"), tuple):
                result = {
                    **result,
                    "approval_request": {
                        **approval,
                        "permissions": list(approval["permissions"]),
                    },
                }
            return result

        if operation == "toolbox.cli.tool.event.get":
            data = self._validate_payload(
                payload,
                allowed={"session_id", "tool_event_id"},
                required={"session_id", "tool_event_id"},
            )
            service = getattr(self.context, "tool_invocation_service", None)
            if service is None:
                raise RuntimeError("Tool invocation service is unavailable.")
            return service.get_cli_tool_event(
                data["session_id"], data["tool_event_id"]
            )

        if operation == "toolbox.cli.tool.approval.resolve":
            data = self._validate_payload(
                payload,
                allowed={"session_id", "request_id", "tool_event_id", "decision"},
                required={"session_id", "request_id", "tool_event_id", "decision"},
            )
            service = getattr(self.context, "tool_invocation_service", None)
            if service is None:
                raise RuntimeError("Tool invocation service is unavailable.")
            try:
                return service.resolve_cli_approval(
                    data["session_id"], data["request_id"],
                    data["tool_event_id"], data["decision"],
                )
            except Exception as exc:
                code = getattr(exc, "code", "tool_invocation_failed")
                if not isinstance(code, str) or not code:
                    code = "tool_invocation_failed"
                failure = {
                    "ok": False,
                    "error": {
                        "code": code[:128],
                        "message": (
                            str(exc)[:512]
                            if isinstance(exc, ActionAuthorizationError)
                            else "Approved CLI Tool action could not be continued."
                        ),
                    },
                    "tool_event_id": data["tool_event_id"],
                }
                return failure

        if operation == "toolbox.cli.tool.session.close":
            data = self._validate_payload(
                payload, allowed={"session_id"}, required={"session_id"}
            )
            service = getattr(self.context, "tool_invocation_service", None)
            if service is None:
                raise RuntimeError("Tool invocation service is unavailable.")
            return {
                "closed": True,
                "discarded_events": service.clear_cli_scope(data["session_id"]),
            }

        if operation == "toolbox.tool.event.get":
            data = self._validate_payload(
                payload, allowed={"tool_event_id"}, required={"tool_event_id"}
            )
            tool_event_id = data["tool_event_id"]
            if (
                not isinstance(tool_event_id, str)
                or len(tool_event_id) != 32
                or any(char not in "0123456789abcdef" for char in tool_event_id)
            ):
                raise ValueError(
                    "tool_event_id must be a 32-character lowercase hexadecimal identity."
                )
            service = getattr(self.context, "tool_invocation_service", None)
            try:
                if service is not None:
                    event = service.get_tool_event(tool_event_id)
                else:
                    # Compatibility for minimal embedded contexts. Production
                    # Runtime Owner contexts always bind the invocation service,
                    # which can read both durable chat and ephemeral CLI events.
                    database_provider = getattr(
                        self.context, "conversation_database_provider", None
                    )
                    database = database_provider() if callable(database_provider) else None
                    if database is None:
                        raise ActionAuthorizationError(
                            "Tool event storage is unavailable.",
                            code="tool_event_storage_unavailable",
                        )
                    event = database.get_tool_event(tool_event_id)
            except Exception as exc:
                if getattr(exc, "code", None) == "tool_event_not_found":
                    raise
                from ..db import ConversationNotFoundError
                if isinstance(exc, ConversationNotFoundError):
                    raise ActionAuthorizationError(
                        "Tool event was not found.", code="tool_event_not_found"
                    ) from exc
                raise
            # Event delivery deliberately excludes arguments and result payloads.
            # The invocation response carries the result; this projection is a
            # bounded status/correlation envelope for live activity and recovery.
            return {
                key: event.get(key)
                for key in (
                    "id", "conversation_id", "plugin_id", "component_id",
                    "action_id", "request_id", "tool_call_id", "tool_name",
                    "status", "error", "created_at", "updated_at",
                )
            }

        if operation == "toolbox.tool.approval.resolve":
            data = self._validate_payload(
                payload,
                allowed={"request_id", "tool_event_id", "decision"},
                required={"request_id", "tool_event_id", "decision"},
            )
            request_id = data["request_id"]
            tool_event_id = data["tool_event_id"]
            decision = data["decision"]
            if not isinstance(request_id, str) or not request_id or len(request_id) > 128:
                raise ValueError("request_id must be non-empty text of at most 128 characters.")
            if (
                not isinstance(tool_event_id, str)
                or len(tool_event_id) != 32
                or any(char not in "0123456789abcdef" for char in tool_event_id)
            ):
                raise ValueError("tool_event_id must be a 32-character lowercase hexadecimal identity.")
            if not isinstance(decision, str) or decision not in {"allow_once", "remember", "deny"}:
                raise ValueError("decision must be allow_once, remember, or deny.")

            context = self.context
            database = context.conversation_database_provider()
            if database is None:
                raise ActionAuthorizationError(
                    "Persistent conversation history is required.",
                    code="tool_event_storage_unavailable",
                )
            try:
                event = database.get_tool_event(tool_event_id)
            except Exception as exc:
                from ..db import ConversationNotFoundError
                if isinstance(exc, ConversationNotFoundError):
                    event = None
                else:
                    raise
            if not isinstance(event, dict):
                raise ActionAuthorizationError(
                    "Pending Tool event was not found.", code="tool_event_not_found"
                )
            conversation_id = event.get("conversation_id")
            plugin_id = event.get("plugin_id")
            component_id = event.get("component_id")
            action_id = event.get("action_id")
            arguments = event.get("arguments")
            if (
                not isinstance(conversation_id, str) or not conversation_id
                or event.get("status") != "awaiting_approval"
                or not all(isinstance(value, str) and value for value in (
                    plugin_id, component_id, action_id
                ))
                or not isinstance(arguments, dict)
            ):
                raise ActionAuthorizationError(
                    "Pending Tool event is invalid or no longer awaiting approval.",
                    code="tool_event_not_pending",
                )

            execution_context = ActionExecutionContext(
                "chat", conversation_id, True, True, tool_event_id
            )
            authorization = context.action_authorization
            if decision == "deny":
                authorization.deny_for_context(
                    request_id, plugin_id, component_id, action_id, execution_context
                )
                updated = database.update_tool_event(
                    conversation_id, tool_event_id, "cancelled",
                    error={
                        "code": "user_denied",
                        "message": "The user denied this Tool action.",
                    },
                )
                return {
                    "status": "cancelled",
                    "outcome": {
                        "ok": False,
                        "status": "cancelled",
                        "tool_event_id": tool_event_id,
                        "error": {
                            "code": "user_denied",
                            "message": "The user denied this Tool action.",
                        },
                    },
                    "tool_event": updated,
                }

            context.tool_availability.require_available(
                plugin_id, component_id, conversation_id
            )
            try:
                approval_token = None
                if decision == "allow_once":
                    approval_token = authorization.approve_once_for_context(
                        request_id, plugin_id, component_id, action_id, execution_context
                    )
                else:
                    authorization.remember_for_context(
                        request_id, plugin_id, component_id, action_id, execution_context
                    )
                service = getattr(context, "tool_invocation_service", None)
                if service is None:
                    raise RuntimeError("Tool invocation service is unavailable.")
                outcome = service.invoke(
                    plugin_id,
                    component_id,
                    action_id,
                    arguments,
                    execution_context,
                    approval_token=approval_token,
                    tool_event_id=tool_event_id,
                    request_id=event.get("request_id"),
                    tool_call_id=event.get("tool_call_id"),
                    tool_name=event.get("tool_name"),
                )
            except ActionAuthorizationError as exc:
                if exc.code == "approval_request_mismatch":
                    raise
                current = database.get_tool_event(tool_event_id)
                if current.get("status") == "awaiting_approval":
                    database.update_tool_event(
                        conversation_id, tool_event_id, "failed",
                        error={
                            "code": exc.code[:128],
                            "message": "Approved Tool action could not be continued.",
                        },
                    )
                updated = database.get_tool_event(tool_event_id)
                return {
                    "status": "failed",
                    "outcome": {
                        "ok": False,
                        "status": "failed",
                        "tool_event_id": tool_event_id,
                        "error": {
                            "code": exc.code[:128],
                            "message": "Approved Tool action could not be continued.",
                        },
                    },
                    "tool_event": updated,
                }
            except Exception:
                current = database.get_tool_event(tool_event_id)
                if current.get("status") == "awaiting_approval":
                    database.update_tool_event(
                        conversation_id, tool_event_id, "failed",
                        error={
                            "code": "tool_invocation_failed",
                            "message": "Approved Tool action failed during execution.",
                        },
                    )
                updated = database.get_tool_event(tool_event_id)
                return {
                    "status": "failed",
                    "outcome": {
                        "ok": False,
                        "status": "failed",
                        "tool_event_id": tool_event_id,
                        "error": {
                            "code": "tool_invocation_failed",
                            "message": "Approved Tool action failed during execution.",
                        },
                    },
                    "tool_event": updated,
                }

            updated = database.get_tool_event(tool_event_id)
            safe_outcome = {
                "ok": outcome.get("ok") is True,
                "status": "completed" if outcome.get("ok") is True else (
                    "awaiting_approval" if outcome.get("approval_request") else "failed"
                ),
                "tool_event_id": tool_event_id,
            }
            if outcome.get("ok") is True:
                safe_outcome["result"] = outcome.get("result")
            elif outcome.get("approval_request") is not None:
                safe_outcome["approval_request"] = outcome["approval_request"]
            elif isinstance(outcome.get("error"), dict):
                error_code = outcome["error"].get("code")
                if not isinstance(error_code, str) or not error_code:
                    error_code = "tool_action_failed"
                safe_outcome["error"] = {
                    "code": error_code[:128],
                    "message": "Tool action failed.",
                }
            return {
                "status": safe_outcome["status"],
                "outcome": safe_outcome,
                "tool_event": updated,
            }

        if operation in {"toolbox.tool.cancel", "toolbox.tool.force-quit"}:
            data = self._validate_payload(
                payload,
                allowed={"conversation_id", "tool_event_id"},
                required={"conversation_id", "tool_event_id"},
            )
            conversation_id = data["conversation_id"]
            tool_event_id = data["tool_event_id"]
            if (
                not isinstance(conversation_id, str)
                or not conversation_id.strip()
                or len(conversation_id) > 256
            ):
                raise ValueError(
                    "conversation_id must be non-empty text of at most 256 characters."
                )
            if (
                not isinstance(tool_event_id, str)
                or len(tool_event_id) != 32
                or any(char not in "0123456789abcdef" for char in tool_event_id)
            ):
                raise ValueError(
                    "tool_event_id must be a 32-character lowercase hexadecimal identity."
                )
            control = getattr(self.context, "tool_operation_control", None)
            if control is None:
                raise RuntimeError("Tool operation control is unavailable.")
            if operation == "toolbox.tool.cancel":
                return control.cancel_plugin_action(conversation_id, tool_event_id)
            return control.force_quit_plugin_action(conversation_id, tool_event_id)

        if operation == "toolbox.package.install":
            data = self._validate_payload(
                payload,
                allowed={"package_path", "operation_id"},
                required={"package_path", "operation_id"},
            )
            package_path = data["package_path"]
            operation_id = data["operation_id"]
            if (
                not isinstance(package_path, str) or not package_path
                or len(package_path) > 4096 or "\x00" in package_path
                or not Path(package_path).is_absolute()
            ):
                raise ValueError("package_path must be non-empty absolute text of at most 4096 characters.")
            if (
                not isinstance(operation_id, str) or len(operation_id) != 32
                or any(char not in "0123456789abcdef" for char in operation_id)
            ):
                raise ValueError("operation_id must be a 32-character lowercase hexadecimal identity.")

            self._begin_package_install_progress(operation_id)
            try:
                context = self.context
                service = PackageManagementService(
                    registry=context.registry,
                    plugin_root=context.plugin_root,
                    state_store=context.installation_state_store,
                    python_executable=sys.executable,
                    artifact_cache=PythonArtifactCache(),
                    config_store=context.plugin_config_store,
                )
                try:
                    result = service.install_package(
                        package_path,
                        progress_callback=lambda message: self._record_package_install_progress(
                            operation_id, message
                        ),
                    )
                except PackageInspectionError as exc:
                    # Keep inspection failures distinguishable from package
                    # management errors across the owner RPC boundary.
                    raise PackageManagementServiceError(
                        f"inspection_{exc.code}", str(exc)
                    ) from exc
                return result
            finally:
                self._finish_package_install_progress(operation_id)

        if operation == "toolbox.package.install.progress":
            data = self._validate_payload(
                payload,
                allowed={"operation_id", "after_sequence"},
                required={"operation_id"},
            )
            operation_id = data["operation_id"]
            after_sequence = data.get("after_sequence", 0)
            if (
                not isinstance(operation_id, str) or len(operation_id) != 32
                or any(char not in "0123456789abcdef" for char in operation_id)
            ):
                raise ValueError("operation_id must be a 32-character lowercase hexadecimal identity.")
            if (
                isinstance(after_sequence, bool) or not isinstance(after_sequence, int)
                or after_sequence < 0 or after_sequence > 2**31 - 1
            ):
                raise ValueError("after_sequence must be a non-negative bounded integer.")
            return self._get_package_install_progress(operation_id, after_sequence)

        if operation == "toolbox.package.install.progress.close":
            data = self._validate_payload(
                payload, allowed={"operation_id"}, required={"operation_id"}
            )
            operation_id = data["operation_id"]
            if (
                not isinstance(operation_id, str) or len(operation_id) != 32
                or any(char not in "0123456789abcdef" for char in operation_id)
            ):
                raise ValueError("operation_id must be a 32-character lowercase hexadecimal identity.")
            return self._close_package_install_progress(operation_id)

        if operation == "toolbox.package.update":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "package_path"},
                required={"plugin_id", "package_path"},
            )
            plugin_id = self._plugin_id(data)
            package_path = data["package_path"]
            if (
                not isinstance(package_path, str) or not package_path
                or len(package_path) > 4096 or "\x00" in package_path
                or not Path(package_path).is_absolute()
            ):
                raise ValueError("package_path must be non-empty text of at most 4096 characters.")

            context = self.context
            graph = self.runtime_graph
            plugin_runtime = graph.plugin_runtime_service
            integration_runtime = graph.integration_process_runtime
            # Match the API's previous ordering: reserve Plugin lifecycle first,
            # then block Integration mutation while the package graph changes.
            with plugin_runtime.mutation_guard(plugin_id, stop_if_active=True):
                integration_runtime.begin_package_mutation(plugin_id)
                try:
                    service_runtime = graph.managed_component_runtime.service_runtime
                    active_references = (
                        service_runtime.active_references()
                        if service_runtime is not None else []
                    )
                    service = PackageManagementService(
                        registry=context.registry,
                        plugin_root=context.plugin_root,
                        state_store=context.installation_state_store,
                        python_executable=sys.executable,
                        artifact_cache=PythonArtifactCache(),
                        config_store=context.plugin_config_store,
                    )
                    try:
                        result = service.update_package(
                            plugin_id,
                            package_path,
                            active_references=active_references,
                        )
                    except PackageInspectionError as exc:
                        # Keep the existing HTTP package_* error namespace
                        # across the owner RPC boundary.
                        raise PackageManagementServiceError(
                            f"package_{exc.code}", str(exc)
                        ) from exc
                finally:
                    integration_runtime.end_package_mutation(plugin_id)

            return {
                "plugin_id": result.plugin_id,
                "version": result.plugin_version,
                "installed_at": result.installed_at,
                "status": "updated",
                "cleanup_pending": False,
                "cleanup_name": None,
            }

        if operation == "toolbox.package.uninstall":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "data_policy"},
                required={"plugin_id"},
            )
            plugin_id = self._plugin_id(data)
            data_policy = data.get("data_policy", "retain")
            if not isinstance(data_policy, str) or data_policy not in {"retain", "delete"}:
                raise ValueError("data_policy must be 'retain' or 'delete'.")

            context = self.context
            graph = self.runtime_graph
            plugin_runtime = graph.plugin_runtime_service
            integration_runtime = graph.integration_process_runtime
            credential_store = context.credential_store_state.value
            if data_policy == "delete" and credential_store is None:
                try:
                    credential_store = context.credential_store_state.get_or_create()
                except Exception:
                    # Preserve the existing delete-data behavior: unavailable
                    # native credential storage remains a reported cleanup
                    # failure rather than aborting package removal up front.
                    credential_store = None

            # Keep the canonical package-runtime reservation before the
            # Integration mutation barrier and Installation Manager lock.
            with plugin_runtime.mutation_guard(plugin_id):
                integration_runtime.begin_package_mutation(plugin_id)
                try:
                    service_runtime = graph.managed_component_runtime.service_runtime
                    active_references = (
                        service_runtime.active_references()
                        if service_runtime is not None else []
                    )
                    service = PackageManagementService(
                        registry=context.registry,
                        plugin_root=context.plugin_root,
                        state_store=context.installation_state_store,
                        python_executable=sys.executable,
                        artifact_cache=PythonArtifactCache(),
                        config_store=context.plugin_config_store,
                        credential_store=credential_store,
                    )
                    outcome = service.uninstall_package(
                        plugin_id,
                        data_policy=data_policy,
                        active_references=active_references,
                        release_service_dependencies=(
                            graph.managed_component_runtime.stop_service_dependencies
                        ),
                    )
                finally:
                    integration_runtime.end_package_mutation(plugin_id)

            result = outcome["result"]
            return {
                "plugin_id": result.plugin_id,
                "status": result.status,
                "cleanup_pending": bool(outcome["cleanup_pending"]),
                "cleanup_name": (
                    result.cleanup_path.name if result.cleanup_path is not None else None
                ),
                "data_policy": result.data_policy,
                "configuration_cleanup": result.configuration_cleanup,
                "credentials_cleanup": result.credentials_cleanup,
                "service_cleanup_failed": bool(outcome["service_cleanup_failed"]),
                "operation_id": outcome["operation_id"],
            }

        if operation == "toolbox.integration-instances.list":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id"},
                required=set(),
            )
            plugin_id = data.get("plugin_id")
            component_id = data.get("component_id")
            if (plugin_id is None) != (component_id is None):
                raise ValueError("plugin_id and component_id must be supplied together.")
            for field, value in (("plugin_id", plugin_id), ("component_id", component_id)):
                if value is not None and (
                    not isinstance(value, str) or not value.strip()
                ):
                    raise ValueError(f"{field} must be non-empty text.")
            return self.context.list_integration_instances(plugin_id, component_id)

        if operation == "toolbox.integration-instances.get":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "instance_id"},
                required={"plugin_id", "component_id", "instance_id"},
            )
            for field in ("plugin_id", "component_id", "instance_id"):
                if not isinstance(data[field], str) or not data[field].strip():
                    raise ValueError(f"{field} must be non-empty text.")
            return self.context.get_integration_instance(
                data["plugin_id"], data["component_id"], data["instance_id"]
            )

        if operation == "toolbox.integration-instances.create":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "instance_id", "config", "enabled"},
                required={"plugin_id", "component_id", "instance_id", "config", "enabled"},
            )
            for field in ("plugin_id", "component_id", "instance_id"):
                if not isinstance(data[field], str) or not data[field].strip():
                    raise ValueError(f"{field} must be non-empty text.")
            if not isinstance(data["config"], dict):
                raise ValueError("config must be an object.")
            if type(data["enabled"]) is not bool:
                raise ValueError("enabled must be a boolean.")
            return self.context.create_integration_instance(
                data["plugin_id"], data["component_id"], data["instance_id"],
                data["config"], data["enabled"],
            )

        if operation == "toolbox.integration-instances.update":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "instance_id", "config", "enabled"},
                required={"plugin_id", "component_id", "instance_id", "config", "enabled"},
            )
            for field in ("plugin_id", "component_id", "instance_id"):
                if not isinstance(data[field], str) or not data[field].strip():
                    raise ValueError(f"{field} must be non-empty text.")
            if not isinstance(data["config"], dict):
                raise ValueError("config must be an object.")
            if type(data["enabled"]) is not bool:
                raise ValueError("enabled must be a boolean.")
            return self.context.update_integration_instance(
                data["plugin_id"], data["component_id"], data["instance_id"],
                data["config"], data["enabled"],
            )

        if operation == "toolbox.integration-instances.remove":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "instance_id"},
                required={"plugin_id", "component_id", "instance_id"},
            )
            for field in ("plugin_id", "component_id", "instance_id"):
                if not isinstance(data[field], str) or not data[field].strip():
                    raise ValueError(f"{field} must be non-empty text.")
            return self.context.remove_integration_instance(
                data["plugin_id"], data["component_id"], data["instance_id"]
            )

        if operation == "toolbox.integration-selections.list":
            data = self._validate_payload(
                payload, allowed={"conversation_id"}, required=set()
            )
            conversation_id = data.get("conversation_id")
            if conversation_id is not None and (
                not isinstance(conversation_id, str) or not conversation_id.strip()
            ):
                raise ValueError("conversation_id must be non-empty text.")
            return self.context.list_global_integration_selections(conversation_id)

        if operation == "toolbox.integration-selections.set":
            data = self._validate_payload(
                payload,
                allowed={
                    "tool_plugin_id", "tool_component_id",
                    "integration_plugin_id", "integration_component_id", "instance_id",
                },
                required={
                    "tool_plugin_id", "tool_component_id",
                    "integration_plugin_id", "integration_component_id", "instance_id",
                },
            )
            for field, value in data.items():
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{field} must be non-empty text.")
            return self.context.set_global_integration_selection(
                data["tool_plugin_id"], data["tool_component_id"],
                data["integration_plugin_id"], data["integration_component_id"],
                data["instance_id"],
            )

        if operation == "toolbox.integration-selections.clear":
            data = self._validate_payload(
                payload,
                allowed={
                    "tool_plugin_id", "tool_component_id",
                    "integration_plugin_id", "integration_component_id",
                },
                required={
                    "tool_plugin_id", "tool_component_id",
                    "integration_plugin_id", "integration_component_id",
                },
            )
            for field, value in data.items():
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{field} must be non-empty text.")
            return self.context.clear_global_integration_selection(
                data["tool_plugin_id"], data["tool_component_id"],
                data["integration_plugin_id"], data["integration_component_id"],
            )

        if operation == "toolbox.integration-selections.chat-set":
            data = self._validate_payload(
                payload,
                allowed={
                    "tool_plugin_id", "tool_component_id",
                    "integration_plugin_id", "integration_component_id",
                    "instance_id", "conversation_id",
                },
                required={
                    "tool_plugin_id", "tool_component_id",
                    "integration_plugin_id", "integration_component_id",
                    "instance_id", "conversation_id",
                },
            )
            for field, value in data.items():
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{field} must be non-empty text.")
            return self.context.set_chat_integration_selection(
                data["tool_plugin_id"], data["tool_component_id"],
                data["integration_plugin_id"], data["integration_component_id"],
                data["instance_id"], data["conversation_id"],
            )

        if operation == "toolbox.integration-selections.chat-clear":
            data = self._validate_payload(
                payload,
                allowed={
                    "tool_plugin_id", "tool_component_id",
                    "integration_plugin_id", "integration_component_id",
                    "conversation_id",
                },
                required={
                    "tool_plugin_id", "tool_component_id",
                    "integration_plugin_id", "integration_component_id",
                    "conversation_id",
                },
            )
            for field, value in data.items():
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{field} must be non-empty text.")
            return self.context.clear_chat_integration_selection(
                data["tool_plugin_id"], data["tool_component_id"],
                data["integration_plugin_id"], data["integration_component_id"],
                data["conversation_id"],
            )

        if operation == "toolbox.integration-config-overlay.get":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "instance_id", "conversation_id"},
                required={"plugin_id", "component_id", "instance_id", "conversation_id"},
            )
            for field, value in data.items():
                if not isinstance(value, str) or not value.strip():
                    raise ValueError(f"{field} must be non-empty text.")
            return self.context.get_chat_integration_config_overlay(
                data["plugin_id"], data["component_id"], data["instance_id"],
                data["conversation_id"],
            )

        if operation == "toolbox.integration-config-overlay.put":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "instance_id", "conversation_id", "overlay"},
                required={"plugin_id", "component_id", "instance_id", "conversation_id", "overlay"},
            )
            for field in ("plugin_id", "component_id", "instance_id", "conversation_id"):
                if not isinstance(data[field], str) or not data[field].strip():
                    raise ValueError(f"{field} must be non-empty text.")
            if not isinstance(data["overlay"], dict):
                raise ValueError("overlay must be an object.")
            return self.context.put_chat_integration_config_overlay(
                data["plugin_id"], data["component_id"], data["instance_id"],
                data["conversation_id"], data["overlay"],
            )

        if operation == "toolbox.integration-config-overlay.clear-conversation":
            data = self._validate_payload(
                payload, allowed={"conversation_id"}, required={"conversation_id"}
            )
            conversation_id = data["conversation_id"]
            if not isinstance(conversation_id, str) or not conversation_id.strip():
                raise ValueError("conversation_id must be non-empty text.")
            return self.context.clear_chat_integration_config_overlays(conversation_id)

        if operation == "toolbox.integration-config-overlay.clear":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "instance_id", "conversation_id", "path"},
                required={"plugin_id", "component_id", "instance_id", "conversation_id"},
            )
            for field in ("plugin_id", "component_id", "instance_id", "conversation_id"):
                if not isinstance(data[field], str) or not data[field].strip():
                    raise ValueError(f"{field} must be non-empty text.")
            override_path = data.get("path")
            if override_path is not None and (
                not isinstance(override_path, list) or not override_path
                or any(not isinstance(part, str) or not part for part in override_path)
            ):
                raise ValueError("path must be a non-empty array of configuration object keys.")
            return self.context.clear_chat_integration_config_overlay(
                data["plugin_id"], data["component_id"], data["instance_id"],
                data["conversation_id"],
                path=tuple(override_path) if override_path is not None else None,
            )

        if operation == "toolbox.components.catalog":
            self._validate_payload(payload, allowed=set(), required=set())
            return {"items": self.context.component_catalog_snapshot()}

        if operation == "toolbox.plugin-config.get":
            data = self._validate_payload(
                payload, allowed={"plugin_id"}, required={"plugin_id"}
            )
            plugin_id = data["plugin_id"]
            if not isinstance(plugin_id, str) or not plugin_id.strip():
                raise ValueError("plugin_id must be non-empty text.")
            return dict(self.context.get_plugin_config(plugin_id))

        if operation == "toolbox.plugin-config.set":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "config"},
                required={"plugin_id", "config"},
            )
            plugin_id = data["plugin_id"]
            if not isinstance(plugin_id, str) or not plugin_id.strip():
                raise ValueError("plugin_id must be non-empty text.")
            if not isinstance(data["config"], dict):
                raise ValueError("config must be a JSON object.")
            return self.context.set_plugin_config(plugin_id, data["config"])

        if operation == "toolbox.approvals.list":
            data = self._validate_payload(
                payload,
                allowed={"scope_type", "scope_id"},
                required={"scope_type", "scope_id"},
            )
            scope_type = data["scope_type"]
            scope_id = data["scope_id"]
            if not isinstance(scope_type, str) or not scope_type:
                raise ValueError("scope_type must be non-empty text.")
            if not isinstance(scope_id, str) or not scope_id:
                raise ValueError("scope_id must be non-empty text.")
            return {
                "approvals": self.context.action_authorization.list_approvals(
                    scope_type, scope_id
                )
            }

        if operation == "toolbox.approvals.approve-once":
            data = self._validate_payload(
                payload, allowed={"request_id"}, required={"request_id"}
            )
            request_id = data["request_id"]
            if not isinstance(request_id, str) or not request_id:
                raise ValueError("request_id must be non-empty text.")
            return {
                "approval_token": self.context.action_authorization.approve_once(
                    request_id
                )
            }

        if operation == "toolbox.approvals.remember":
            data = self._validate_payload(
                payload, allowed={"request_id"}, required={"request_id"}
            )
            request_id = data["request_id"]
            if not isinstance(request_id, str) or not request_id:
                raise ValueError("request_id must be non-empty text.")
            self.context.action_authorization.remember(request_id)
            return {"remembered": True}

        if operation == "toolbox.approvals.revoke":
            allowed = {
                "plugin_id", "component_id", "action_id", "scope_type", "scope_id"
            }
            data = self._validate_payload(payload, allowed=allowed, required=allowed)
            return {"revoked": self.context.action_authorization.revoke(
                data["plugin_id"], data["component_id"], data["action_id"],
                data["scope_type"], data["scope_id"],
            )}

        if operation == "toolbox.settings.get":
            self._validate_payload(payload, allowed=set(), required=set())
            store = self.context.tool_availability_store
            return {"auto_start_enabled": store.get_auto_start_enabled()}

        if operation == "toolbox.settings.set":
            data = self._validate_payload(
                payload, allowed={"auto_start_enabled"}, required={"auto_start_enabled"}
            )
            enabled = data["auto_start_enabled"]
            if type(enabled) is not bool:
                raise ValueError("auto_start_enabled must be a boolean.")
            store = self.context.tool_availability_store
            return {"auto_start_enabled": store.set_auto_start_enabled(enabled)}

        if operation == "toolbox.tools.availability.set":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "enabled"},
                required={"plugin_id", "component_id", "enabled"},
            )
            plugin_id = data["plugin_id"]
            component_id = data["component_id"]
            enabled = data["enabled"]
            if not isinstance(plugin_id, str) or not plugin_id.strip():
                raise ValueError("plugin_id must be non-empty text.")
            if not isinstance(component_id, str) or not component_id.strip():
                raise ValueError("component_id must be non-empty text.")
            if type(enabled) is not bool:
                raise ValueError("enabled must be a boolean.")
            service = self.context.tool_availability
            return service.set_global(plugin_id, component_id, enabled)

        if operation == "toolbox.tools.availability.chat.set":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "conversation_id", "active"},
                required={"plugin_id", "component_id", "conversation_id", "active"},
            )
            plugin_id = data["plugin_id"]
            component_id = data["component_id"]
            conversation_id = data["conversation_id"]
            active = data["active"]
            if not isinstance(plugin_id, str) or not plugin_id.strip():
                raise ValueError("plugin_id must be non-empty text.")
            if not isinstance(component_id, str) or not component_id.strip():
                raise ValueError("component_id must be non-empty text.")
            if not isinstance(conversation_id, str) or not conversation_id.strip():
                raise ValueError("conversation_id must be non-empty text.")
            if active is not None and type(active) is not bool:
                raise ValueError("active must be a boolean or null.")
            return self.context.set_tool_chat_availability(
                plugin_id, component_id, conversation_id, active
            )

        if operation == "toolbox.tools.any-chat-authorization.set":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "enabled"},
                required={"plugin_id", "component_id", "enabled"},
            )
            plugin_id = data["plugin_id"]
            component_id = data["component_id"]
            enabled = data["enabled"]
            if not isinstance(plugin_id, str) or not plugin_id.strip():
                raise ValueError("plugin_id must be non-empty text.")
            if not isinstance(component_id, str) or not component_id.strip():
                raise ValueError("component_id must be non-empty text.")
            if type(enabled) is not bool:
                raise ValueError("enabled must be a boolean.")
            return self.context.tool_availability.set_any_chat_authorized(
                plugin_id, component_id, enabled
            )

        if operation == "toolbox.tools.auto-start.set":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "enabled"},
                required={"plugin_id", "component_id", "enabled"},
            )
            plugin_id = data["plugin_id"]
            component_id = data["component_id"]
            enabled = data["enabled"]
            if not isinstance(plugin_id, str) or not plugin_id.strip():
                raise ValueError("plugin_id must be non-empty text.")
            if not isinstance(component_id, str) or not component_id.strip():
                raise ValueError("component_id must be non-empty text.")
            if type(enabled) is not bool:
                raise ValueError("enabled must be a boolean.")
            return self.context.set_tool_auto_start_preference(
                plugin_id, component_id, enabled
            )

        if operation == "toolbox.tools.summary-preference.set":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "component_id", "summary_enabled"},
                required={"plugin_id", "component_id", "summary_enabled"},
            )
            plugin_id = data["plugin_id"]
            component_id = data["component_id"]
            summary_enabled = data["summary_enabled"]
            if not isinstance(plugin_id, str) or not plugin_id.strip():
                raise ValueError("plugin_id must be non-empty text.")
            if not isinstance(component_id, str) or not component_id.strip():
                raise ValueError("component_id must be non-empty text.")
            if summary_enabled is not None and type(summary_enabled) is not bool:
                raise ValueError("summary_enabled must be a boolean or null.")
            return self.context.set_tool_summary_preference(
                plugin_id, component_id, summary_enabled
            )

        if operation == "toolbox.sandbox-policy.get":
            self._validate_payload(payload, allowed=set(), required=set())
            return self.context.sandbox_policy_snapshot()

        if operation == "toolbox.sandbox-policy.global.set":
            data = self._validate_payload(
                payload, allowed={"global_defaults"}, required={"global_defaults"}
            )
            if not isinstance(data["global_defaults"], dict):
                raise ValueError("global_defaults must be an object.")
            return self.context.set_global_sandbox_policy_defaults(data["global_defaults"])

        if operation == "toolbox.sandbox-policy.plugin.set":
            data = self._validate_payload(
                payload,
                allowed={"plugin_id", "overrides"},
                required={"plugin_id", "overrides"},
            )
            plugin_id = data["plugin_id"]
            if not isinstance(plugin_id, str) or not plugin_id.strip():
                raise ValueError("plugin_id must be non-empty text.")
            if not isinstance(data["overrides"], dict):
                raise ValueError("overrides must be an object.")
            return self.context.set_plugin_sandbox_policy_overrides(
                plugin_id, data["overrides"]
            )

        if operation == "toolbox.sandbox-policy.plugin.clear":
            data = self._validate_payload(
                payload, allowed={"plugin_id"}, required={"plugin_id"}
            )
            plugin_id = data["plugin_id"]
            if not isinstance(plugin_id, str) or not plugin_id.strip():
                raise ValueError("plugin_id must be non-empty text.")
            return self.context.clear_plugin_sandbox_policy_overrides(plugin_id)

        if operation == "toolbox.tools.model-catalog":
            data = self._validate_payload(
                payload, allowed={"conversation_id"}, required={"conversation_id"}
            )
            conversation_id = data.get("conversation_id")
            if (
                not isinstance(conversation_id, str)
                or not conversation_id.strip()
                or len(conversation_id) > 256
            ):
                raise ValueError("conversation_id must be non-empty text of at most 256 characters.")
            return self.context.model_tool_catalog_snapshot(conversation_id)

        if operation == "toolbox.tools.list":
            data = self._validate_payload(
                payload, allowed={"conversation_id"}, required=set()
            )
            conversation_id = data.get("conversation_id")
            if conversation_id is not None and (
                not isinstance(conversation_id, str) or not conversation_id.strip()
            ):
                raise ValueError("conversation_id must be non-empty text or null.")
            return {"items": self.context.tool_inventory_snapshot(conversation_id)}

        if operation == "toolbox.plugins.list":
            self._validate_payload(payload, allowed=set(), required=set())
            return self.context.plugin_inventory_snapshot()

        if operation == "toolbox.plugins.get":
            data = self._validate_payload(
                payload, allowed={"plugin_id"}, required={"plugin_id"}
            )
            return self.context.get_installed_plugin(self._plugin_id(data))

        if operation == "toolbox.runtime.plugin-status":
            data = self._validate_payload(
                payload, allowed={"plugin_id"}, required={"plugin_id"}
            )
            plugin_id = self._plugin_id(data)
            runtime = self.runtime_graph.toolbox_application_runtime.plugin_runtime
            return runtime.status(plugin_id)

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
