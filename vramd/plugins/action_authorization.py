"""Application-owned authorization and scoped approval storage."""
from __future__ import annotations

from contextlib import closing
from dataclasses import dataclass
import hashlib
import json
import os
import re
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Mapping

_IDENTIFIER = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_SCOPE_IDENTIFIER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_SCOPE_TYPES = frozenset({"chat", "agent", "cli"})
MAX_PENDING_APPROVALS = 256
PENDING_TTL_SECONDS = 300.0


class ActionAuthorizationError(RuntimeError):
    def __init__(
        self,
        message: str,
        *,
        code: str = "action_authorization_error",
        approval_request: "ActionApprovalRequest | None" = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.approval_request = approval_request


@dataclass(frozen=True, slots=True)
class ActionExecutionContext:
    """Trusted application context. Never construct this from model/plugin input."""
    scope_type: str
    scope_id: str
    tools_enabled: bool
    tool_active: bool
    tool_event_id: str | None = None

    def __post_init__(self) -> None:
        if self.scope_type not in _SCOPE_TYPES:
            raise ValueError("scope_type must be chat, agent, or cli.")
        if not isinstance(self.scope_id, str) or not _SCOPE_IDENTIFIER.fullmatch(self.scope_id):
            raise ValueError("Invalid execution scope identifier.")
        if type(self.tools_enabled) is not bool or type(self.tool_active) is not bool:
            raise ValueError("Tool availability flags must be booleans.")
        if self.tool_event_id is not None and (
            not isinstance(self.tool_event_id, str)
            or len(self.tool_event_id) != 32
            or any(char not in "0123456789abcdef" for char in self.tool_event_id)
        ):
            raise ValueError("Invalid Tool event identity.")


@dataclass(frozen=True, slots=True)
class ActionApprovalRequest:
    request_id: str
    plugin_id: str
    component_id: str
    action_id: str
    scope_type: str
    scope_id: str
    permissions: tuple[str, ...]
    expires_in_seconds: int


@dataclass(frozen=True, slots=True)
class ActionAuthorizationDecision:
    allowed: bool
    reason: str
    approval_request: ActionApprovalRequest | None = None


@dataclass(frozen=True, slots=True)
class _Pending:
    plugin_id: str
    component_id: str
    action_id: str
    scope_type: str
    scope_id: str
    fingerprint: str
    expires_at: float
    tool_event_id: str | None = None


class ActionApprovalStore:
    """Persistent remembered approvals, separate from conversation records."""
    def __init__(self, database_file: str | Path) -> None:
        self.database_file = Path(database_file).expanduser()
        self.database_file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with closing(self._connect()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS plugin_action_approvals (
                    plugin_id TEXT NOT NULL, component_id TEXT NOT NULL,
                    action_id TEXT NOT NULL,
                    scope_type TEXT NOT NULL CHECK(scope_type IN ('chat','agent')),
                    scope_id TEXT NOT NULL, permission_fingerprint TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY(plugin_id, component_id, action_id, scope_type, scope_id)
                )
            """)
        if os.name == "posix":
            os.chmod(self.database_file, 0o600)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_file, timeout=10.0, isolation_level=None)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA busy_timeout=10000")
        return db

    def has(self, plugin_id: str, component_id: str, action_id: str,
            scope_type: str, scope_id: str, fingerprint: str) -> bool:
        with self._lock, closing(self._connect()) as db:
            row = db.execute("""
                SELECT permission_fingerprint FROM plugin_action_approvals
                WHERE plugin_id=? AND component_id=? AND action_id=?
                  AND scope_type=? AND scope_id=?
            """, (plugin_id, component_id, action_id, scope_type, scope_id)).fetchone()
            return row is not None and row["permission_fingerprint"] == fingerprint

    def remember(self, pending: _Pending) -> None:
        with self._lock, closing(self._connect()) as db:
            db.execute("""
                INSERT INTO plugin_action_approvals VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(plugin_id, component_id, action_id, scope_type, scope_id)
                DO UPDATE SET permission_fingerprint=excluded.permission_fingerprint,
                              created_at=excluded.created_at
            """, (pending.plugin_id, pending.component_id, pending.action_id,
                  pending.scope_type, pending.scope_id, pending.fingerprint, time.time()))

    def revoke(self, plugin_id: str, component_id: str, action_id: str,
               scope_type: str, scope_id: str) -> bool:
        with self._lock, closing(self._connect()) as db:
            cur = db.execute("""
                DELETE FROM plugin_action_approvals
                WHERE plugin_id=? AND component_id=? AND action_id=?
                  AND scope_type=? AND scope_id=?
            """, (plugin_id, component_id, action_id, scope_type, scope_id))
            return cur.rowcount > 0

    def list_for_scope(self, scope_type: str, scope_id: str) -> list[dict[str, Any]]:
        if scope_type not in _SCOPE_TYPES or not isinstance(scope_id, str) or not _SCOPE_IDENTIFIER.fullmatch(scope_id):
            raise ValueError("Invalid approval scope.")
        with self._lock, closing(self._connect()) as db:
            rows = db.execute("""
                SELECT plugin_id, component_id, action_id, created_at
                FROM plugin_action_approvals WHERE scope_type=? AND scope_id=?
                ORDER BY created_at, plugin_id, component_id, action_id
            """, (scope_type, scope_id)).fetchall()
        return [dict(row) for row in rows]


class ActionAuthorizationService:
    """Authorization gate; auto-approved actions are supplied only by trusted app policy."""
    def __init__(self, *, approval_store: ActionApprovalStore,
                 manifest_resolver: Callable[[str], Mapping[str, Any]],
                 automatic_action: Callable[[str, str, str], bool] | None = None,
                 any_chat_authorized: Callable[[str, str], bool] | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:
        if not isinstance(approval_store, ActionApprovalStore) or not callable(manifest_resolver):
            raise TypeError("Approval store and manifest resolver are required.")
        if automatic_action is not None and not callable(automatic_action):
            raise TypeError("automatic_action must be callable.")
        if any_chat_authorized is not None and not callable(any_chat_authorized):
            raise TypeError("any_chat_authorized must be callable.")
        self._store = approval_store
        self._manifest_resolver = manifest_resolver
        self._automatic_action = automatic_action or (lambda _p, _c, _a: False)
        self._any_chat_authorized = any_chat_authorized or (lambda _p, _c: False)
        self._clock = clock
        self._lock = threading.RLock()
        self._pending: dict[str, _Pending] = {}
        self._once: dict[str, _Pending] = {}
        self._ephemeral_remembered: dict[tuple[str, str, str, str, str], str] = {}

    @staticmethod
    def _identity(*values: str) -> None:
        if any(not isinstance(value, str) or not _IDENTIFIER.fullmatch(value) for value in values):
            raise ActionAuthorizationError("Invalid plugin action identity.", code="invalid_action_identity")

    def _action(self, plugin_id: str, component_id: str, action_id: str) -> tuple[tuple[str, ...], str]:
        manifest = self._manifest_resolver(plugin_id)
        plugin = manifest.get("plugin") if isinstance(manifest, Mapping) else None
        components = manifest.get("components") if isinstance(manifest, Mapping) else None
        if not isinstance(plugin, Mapping) or plugin.get("id") != plugin_id or not isinstance(components, list):
            raise ActionAuthorizationError("Installed plugin manifest is unavailable or mismatched.", code="plugin_manifest_unavailable")
        component = next((x for x in components if isinstance(x, dict)
                          and x.get("id") == component_id and x.get("type") == "tool"), None)
        if component is None:
            raise ActionAuthorizationError("Tool component is not declared.", code="unknown_plugin_component")
        actions = component.get("actions")
        action = next((x for x in actions if isinstance(x, dict) and x.get("id") == action_id), None) if isinstance(actions, list) else None
        if action is None:
            raise ActionAuthorizationError("Action is not declared.", code="unknown_plugin_action")
        permissions = action.get("permissions")
        if not isinstance(permissions, list) or len(permissions) > 32 or any(
            not isinstance(p, str) or not p or len(p) > 128 for p in permissions
        ) or len(set(permissions)) != len(permissions):
            raise ActionAuthorizationError("Action permission declaration is invalid.", code="plugin_permissions_invalid")
        normalized = tuple(sorted(permissions))
        fingerprint = hashlib.sha256(json.dumps(normalized, separators=(",", ":"), ensure_ascii=False).encode()).hexdigest()
        return normalized, fingerprint

    def _expire(self, now: float) -> None:
        for collection in (self._pending, self._once):
            for key, item in list(collection.items()):
                if item.expires_at <= now:
                    collection.pop(key, None)

    def request(self, plugin_id: str, component_id: str, action_id: str,
                context: ActionExecutionContext) -> ActionAuthorizationDecision:
        self._identity(plugin_id, component_id, action_id)
        if not isinstance(context, ActionExecutionContext):
            raise ActionAuthorizationError("Trusted execution context required.", code="action_context_required")
        if not context.tools_enabled or not context.tool_active:
            raise ActionAuthorizationError("Tool is not enabled and active in this scope.", code="tool_not_available")
        permissions, fingerprint = self._action(plugin_id, component_id, action_id)
        if self._automatic_action(plugin_id, component_id, action_id):
            return ActionAuthorizationDecision(True, "application_auto_approved")
        if context.scope_type in {"chat", "cli"} and self._any_chat_authorized(
            plugin_id, component_id
        ):
            return ActionAuthorizationDecision(True, "tool_authorized_in_any_chat")
        now = self._clock()
        with self._lock:
            self._expire(now)
            if context.scope_type == "cli":
                key = (
                    context.scope_type, context.scope_id,
                    plugin_id, component_id, action_id,
                )
                if self._ephemeral_remembered.get(key) == fingerprint:
                    return ActionAuthorizationDecision(True, "session_remembered_approval")
            elif self._store.has(
                plugin_id, component_id, action_id,
                context.scope_type, context.scope_id, fingerprint,
            ):
                return ActionAuthorizationDecision(True, "remembered_approval")
            if len(self._pending) >= MAX_PENDING_APPROVALS:
                raise ActionAuthorizationError("Too many pending approvals.", code="approval_queue_full")
            request_id = secrets.token_urlsafe(24)
            self._pending[request_id] = _Pending(
                plugin_id, component_id, action_id, context.scope_type,
                context.scope_id, fingerprint, now + PENDING_TTL_SECONDS,
                context.tool_event_id)
        return ActionAuthorizationDecision(False, "approval_required", ActionApprovalRequest(
            request_id, plugin_id, component_id, action_id, context.scope_type,
            context.scope_id, permissions, int(PENDING_TTL_SECONDS)))

    def _take_request(self, request_id: str) -> _Pending:
        now = self._clock()
        with self._lock:
            self._expire(now)
            pending = self._pending.pop(request_id, None)
        if pending is None:
            raise ActionAuthorizationError("Approval request expired or already used.", code="approval_request_expired")
        return pending

    def _take_request_for_context(
        self,
        request_id: str,
        plugin_id: str,
        component_id: str,
        action_id: str,
        context: ActionExecutionContext,
    ) -> _Pending:
        self._identity(plugin_id, component_id, action_id)
        if not isinstance(context, ActionExecutionContext):
            raise ActionAuthorizationError(
                "Trusted execution context required.", code="action_context_required"
            )
        _permissions, fingerprint = self._action(plugin_id, component_id, action_id)
        now = self._clock()
        with self._lock:
            self._expire(now)
            pending = self._pending.get(request_id)
            if pending is None:
                raise ActionAuthorizationError(
                    "Approval request expired or already used.",
                    code="approval_request_expired",
                )
            if (
                pending.plugin_id != plugin_id
                or pending.component_id != component_id
                or pending.action_id != action_id
                or pending.scope_type != context.scope_type
                or pending.scope_id != context.scope_id
                or pending.fingerprint != fingerprint
                or pending.tool_event_id != context.tool_event_id
            ):
                raise ActionAuthorizationError(
                    "Approval request does not match this Tool event.",
                    code="approval_request_mismatch",
                )
            return self._pending.pop(request_id)

    def approve_once_for_context(
        self, request_id: str, plugin_id: str, component_id: str,
        action_id: str, context: ActionExecutionContext,
    ) -> str:
        pending = self._take_request_for_context(
            request_id, plugin_id, component_id, action_id, context
        )
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._once[token] = pending
        return token

    def remember_for_context(
        self, request_id: str, plugin_id: str, component_id: str,
        action_id: str, context: ActionExecutionContext,
    ) -> None:
        pending = self._take_request_for_context(
            request_id, plugin_id, component_id, action_id, context
        )
        if pending.scope_type == "cli":
            key = (
                pending.scope_type, pending.scope_id,
                pending.plugin_id, pending.component_id, pending.action_id,
            )
            with self._lock:
                self._ephemeral_remembered[key] = pending.fingerprint
        else:
            self._store.remember(pending)

    def deny_for_context(
        self, request_id: str, plugin_id: str, component_id: str,
        action_id: str, context: ActionExecutionContext,
    ) -> None:
        self._take_request_for_context(
            request_id, plugin_id, component_id, action_id, context
        )

    def approve_once(self, request_id: str) -> str:
        pending = self._take_request(request_id)
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._once[token] = pending
        return token

    def remember(self, request_id: str) -> None:
        pending = self._take_request(request_id)
        if pending.scope_type == "cli":
            key = (
                pending.scope_type, pending.scope_id,
                pending.plugin_id, pending.component_id, pending.action_id,
            )
            with self._lock:
                self._ephemeral_remembered[key] = pending.fingerprint
        else:
            self._store.remember(pending)

    def consume_once(self, token: str, plugin_id: str, component_id: str,
                     action_id: str, context: ActionExecutionContext) -> bool:
        self._identity(plugin_id, component_id, action_id)
        if not isinstance(context, ActionExecutionContext) or not isinstance(token, str):
            return False
        with self._lock:
            self._expire(self._clock())
            pending = self._once.pop(token, None)
        if pending is None:
            return False
        _permissions, fingerprint = self._action(plugin_id, component_id, action_id)
        return (pending.plugin_id == plugin_id and pending.component_id == component_id
                and pending.action_id == action_id and pending.scope_type == context.scope_type
                and pending.scope_id == context.scope_id and pending.fingerprint == fingerprint
                and pending.tool_event_id == context.tool_event_id
                and context.tools_enabled and context.tool_active)

    def revoke(self, plugin_id: str, component_id: str, action_id: str,
               scope_type: str, scope_id: str) -> bool:
        self._identity(plugin_id, component_id, action_id)
        if scope_type not in _SCOPE_TYPES or not isinstance(scope_id, str) or not _SCOPE_IDENTIFIER.fullmatch(scope_id):
            raise ActionAuthorizationError("Invalid approval scope.", code="approval_scope_invalid")
        if scope_type == "cli":
            key = (scope_type, scope_id, plugin_id, component_id, action_id)
            with self._lock:
                return self._ephemeral_remembered.pop(key, None) is not None
        return self._store.revoke(plugin_id, component_id, action_id, scope_type, scope_id)

    def list_approvals(self, scope_type: str, scope_id: str) -> list[dict[str, Any]]:
        if scope_type == "cli":
            with self._lock:
                return [
                    {
                        "plugin_id": plugin_id,
                        "component_id": component_id,
                        "action_id": action_id,
                    }
                    for (kind, identity, plugin_id, component_id, action_id)
                    in self._ephemeral_remembered
                    if kind == scope_type and identity == scope_id
                ]
        return self._store.list_for_scope(scope_type, scope_id)

    def clear_scope(self, scope_type: str, scope_id: str) -> None:
        if scope_type not in _SCOPE_TYPES or not isinstance(scope_id, str) or not _SCOPE_IDENTIFIER.fullmatch(scope_id):
            raise ActionAuthorizationError("Invalid approval scope.", code="approval_scope_invalid")
        with self._lock:
            for collection in (self._pending, self._once):
                for key, pending in list(collection.items()):
                    if pending.scope_type == scope_type and pending.scope_id == scope_id:
                        collection.pop(key, None)
            for key in list(self._ephemeral_remembered):
                if key[0] == scope_type and key[1] == scope_id:
                    self._ephemeral_remembered.pop(key, None)

    def invoke(self, runtime_service: Any, plugin_id: str, component_id: str,
               action_id: str, arguments: dict[str, Any], context: ActionExecutionContext,
               *, approval_token: str | None = None, timeout: float = 30.0) -> dict[str, Any]:
        self._identity(plugin_id, component_id, action_id)
        approval_request = None
        if approval_token is not None:
            allowed = self.consume_once(
                approval_token, plugin_id, component_id, action_id, context
            )
        else:
            decision = self.request(
                plugin_id, component_id, action_id, context
            )
            allowed = decision.allowed
            approval_request = decision.approval_request
        if not allowed:
            raise ActionAuthorizationError(
                "Action requires approval in this execution scope.",
                code="action_approval_required",
                approval_request=approval_request,
            )
        return runtime_service.invoke_action(
            plugin_id, component_id, action_id, arguments, timeout=timeout
        )


__all__ = [
    "ActionApprovalRequest", "ActionApprovalStore", "ActionAuthorizationDecision",
    "ActionAuthorizationError", "ActionAuthorizationService", "ActionExecutionContext",
]
