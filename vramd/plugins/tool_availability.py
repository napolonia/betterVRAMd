"""Persistent Tool availability and user-owned any-chat authorization."""

from __future__ import annotations

from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import threading
from typing import Any, Callable, Mapping

from .action_authorization import ActionAuthorizationError

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_COMPONENT_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_SCOPE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")


class ToolAvailabilityStore:
    """SQLite persistence for global Tool switches and per-chat deactivation."""

    def __init__(self, database_file: str | Path) -> None:
        self.database_file = Path(database_file).expanduser()
        self.database_file.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        with closing(self._connect()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS plugin_tool_global_availability (
                    plugin_id TEXT NOT NULL,
                    component_id TEXT NOT NULL,
                    installation_id TEXT NOT NULL,
                    enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
                    PRIMARY KEY(plugin_id, component_id, installation_id)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS plugin_tool_chat_overrides (
                    plugin_id TEXT NOT NULL,
                    component_id TEXT NOT NULL,
                    installation_id TEXT NOT NULL,
                    conversation_id TEXT NOT NULL,
                    active INTEGER NOT NULL CHECK(active IN (0, 1)),
                    PRIMARY KEY(plugin_id, component_id, installation_id, conversation_id)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS plugin_tool_any_chat_authorizations (
                    plugin_id TEXT NOT NULL,
                    component_id TEXT NOT NULL,
                    installation_id TEXT NOT NULL,
                    enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
                    PRIMARY KEY(plugin_id, component_id, installation_id)
                )
            """)
            db.execute("""
                CREATE TABLE IF NOT EXISTS toolbox_settings (
                    setting_key TEXT PRIMARY KEY,
                    boolean_value INTEGER NOT NULL CHECK(boolean_value IN (0, 1))
                )
            """)
        if os.name == "posix":
            os.chmod(self.database_file, 0o600)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_file, timeout=10.0, isolation_level=None)
        db.execute("PRAGMA busy_timeout=10000")
        return db

    def get_auto_start_enabled(self) -> bool:
        """Return the global Tool auto-start master switch (disabled by default)."""
        with self._lock, closing(self._connect()) as db:
            row = db.execute(
                "SELECT boolean_value FROM toolbox_settings WHERE setting_key=?",
                ("auto_start_enabled",),
            ).fetchone()
        return bool(row[0]) if row is not None else False

    def set_auto_start_enabled(self, enabled: bool) -> bool:
        """Persist the global Tool auto-start master switch."""
        if type(enabled) is not bool:
            raise ValueError("auto_start_enabled must be a boolean.")
        with self._lock, closing(self._connect()) as db:
            db.execute("""
                INSERT INTO toolbox_settings (setting_key, boolean_value) VALUES (?, ?)
                ON CONFLICT(setting_key) DO UPDATE SET boolean_value=excluded.boolean_value
            """, ("auto_start_enabled", int(enabled)))
        return enabled

    def get_any_chat_authorized(
        self, plugin_id: str, component_id: str, installation_id: str = "default"
    ) -> bool:
        self._validate(plugin_id, component_id)
        with self._lock, closing(self._connect()) as db:
            row = db.execute(
                "SELECT enabled FROM plugin_tool_any_chat_authorizations WHERE plugin_id=? AND component_id=? AND installation_id=?",
                (plugin_id, component_id, installation_id),
            ).fetchone()
        return bool(row[0]) if row is not None else False

    def set_any_chat_authorized(
        self, plugin_id: str, component_id: str, enabled: bool,
        installation_id: str = "default",
    ) -> bool:
        self._validate(plugin_id, component_id)
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean.")
        with self._lock, closing(self._connect()) as db:
            db.execute("""
                INSERT INTO plugin_tool_any_chat_authorizations VALUES (?, ?, ?, ?)
                ON CONFLICT(plugin_id, component_id, installation_id)
                DO UPDATE SET enabled=excluded.enabled
            """, (plugin_id, component_id, installation_id, int(enabled)))
        return enabled

    @staticmethod
    def _validate(plugin_id: str, component_id: str) -> None:
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise ValueError("Invalid plugin id.")
        if not isinstance(component_id, str) or not _COMPONENT_ID.fullmatch(component_id):
            raise ValueError("Invalid component id.")

    def get_global(self, plugin_id: str, component_id: str, installation_id: str = "default") -> bool:
        self._validate(plugin_id, component_id)
        with self._lock, closing(self._connect()) as db:
            row = db.execute(
                "SELECT enabled FROM plugin_tool_global_availability WHERE plugin_id=? AND component_id=? AND installation_id=?",
                (plugin_id, component_id, installation_id),
            ).fetchone()
        return bool(row[0]) if row is not None else False

    def set_global(self, plugin_id: str, component_id: str, enabled: bool, installation_id: str = "default") -> bool:
        self._validate(plugin_id, component_id)
        if type(enabled) is not bool:
            raise ValueError("enabled must be a boolean.")
        with self._lock, closing(self._connect()) as db:
            db.execute("""
                INSERT INTO plugin_tool_global_availability VALUES (?, ?, ?, ?)
                ON CONFLICT(plugin_id, component_id, installation_id)
                DO UPDATE SET enabled=excluded.enabled
            """, (plugin_id, component_id, installation_id, int(enabled)))
        return enabled

    def get_chat_override(
        self, plugin_id: str, component_id: str, conversation_id: str,
        installation_id: str = "default",
    ) -> bool | None:
        self._validate(plugin_id, component_id)
        if not isinstance(conversation_id, str) or not _SCOPE_ID.fullmatch(conversation_id):
            raise ValueError("Invalid conversation id.")
        with self._lock, closing(self._connect()) as db:
            row = db.execute("""
                SELECT active FROM plugin_tool_chat_overrides
                WHERE plugin_id=? AND component_id=? AND installation_id=? AND conversation_id=?
            """, (plugin_id, component_id, installation_id, conversation_id)).fetchone()
        return bool(row[0]) if row is not None else None

    def set_chat_override(
        self, plugin_id: str, component_id: str, conversation_id: str,
        active: bool | None, installation_id: str = "default",
    ) -> bool | None:
        self._validate(plugin_id, component_id)
        if not isinstance(conversation_id, str) or not _SCOPE_ID.fullmatch(conversation_id):
            raise ValueError("Invalid conversation id.")
        if active is not None and type(active) is not bool:
            raise ValueError("active must be a boolean or null.")
        with self._lock, closing(self._connect()) as db:
            if active is None:
                db.execute("""
                    DELETE FROM plugin_tool_chat_overrides
                    WHERE plugin_id=? AND component_id=? AND installation_id=? AND conversation_id=?
                """, (plugin_id, component_id, installation_id, conversation_id))
            else:
                db.execute("""
                    INSERT INTO plugin_tool_chat_overrides VALUES (?, ?, ?, ?, ?)
                    ON CONFLICT(plugin_id, component_id, installation_id, conversation_id)
                    DO UPDATE SET active=excluded.active
                """, (plugin_id, component_id, installation_id, conversation_id, int(active)))
        return active

    def clear_chat_overrides(self, conversation_id: str) -> int:
        """Delete every Tool availability override owned by one chat scope."""
        if not isinstance(conversation_id, str) or not _SCOPE_ID.fullmatch(conversation_id):
            raise ValueError("Invalid conversation id.")
        with self._lock, closing(self._connect()) as db:
            cursor = db.execute(
                "DELETE FROM plugin_tool_chat_overrides WHERE conversation_id=?",
                (conversation_id,),
            )
            return cursor.rowcount

    def effective(
        self, plugin_id: str, component_id: str, conversation_id: str,
        installation_id: str = "default",
    ) -> dict[str, Any]:
        global_enabled = self.get_global(plugin_id, component_id, installation_id)
        override = self.get_chat_override(plugin_id, component_id, conversation_id, installation_id)
        active = global_enabled and override is not False
        return {
            "plugin_id": plugin_id,
            "component_id": component_id,
            "global_enabled": global_enabled,
            "chat_override": override,
            "available": active,
        }


class ToolAvailabilityService:
    """Resolve availability only for current, installed Tool declarations."""

    def __init__(
        self,
        store: ToolAvailabilityStore,
        manifest_resolver: Callable[[str], Mapping[str, Any]],
        *,
        dependency_ready: Callable[[str, str, Mapping[str, Any]], bool] | None = None,
        runtime_ready: Callable[[str, str, Mapping[str, Any], Mapping[str, Any]], bool] | None = None,
        installation_identity: Callable[[str], str] | None = None,
        dependency_review: Callable[
            [str, str, Mapping[str, Any], str | None], Mapping[str, Any]
        ] | None = None,
    ) -> None:
        if not isinstance(store, ToolAvailabilityStore) or not callable(manifest_resolver):
            raise TypeError("Availability store and installed manifest resolver are required.")
        if runtime_ready is not None and not callable(runtime_ready):
            raise TypeError("runtime_ready must be callable.")
        if installation_identity is not None and not callable(installation_identity):
            raise TypeError("installation_identity must be callable.")
        if dependency_review is not None and not callable(dependency_review):
            raise TypeError("dependency_review must be callable.")
        self._store = store
        self._manifest_resolver = manifest_resolver
        self._installation_identity = installation_identity or (lambda _plugin: "default")
        # Dependencies are not assumed ready. Until an application-owned
        # Integration readiness provider is wired, dependency-bearing Tools fail closed.
        self._dependency_ready = dependency_ready or (
            lambda _plugin, _component, tool: not bool(tool.get("dependencies"))
        )
        self._runtime_ready = runtime_ready or (
            lambda _plugin, _component, _manifest, _tool: True
        )
        self._dependency_review = dependency_review

    def _tool(self, plugin_id: str, component_id: str) -> tuple[Mapping[str, Any], Mapping[str, Any]]:
        ToolAvailabilityStore._validate(plugin_id, component_id)
        try:
            manifest = self._manifest_resolver(plugin_id)
        except ActionAuthorizationError:
            raise
        except Exception as exc:
            raise ActionAuthorizationError(
                "Installed plugin manifest is unavailable.",
                code="plugin_manifest_unavailable",
            ) from exc
        plugin = manifest.get("plugin") if isinstance(manifest, Mapping) else None
        components = manifest.get("components") if isinstance(manifest, Mapping) else None
        if not isinstance(plugin, Mapping) or plugin.get("id") != plugin_id or not isinstance(components, list):
            raise ActionAuthorizationError(
                "Installed plugin manifest is unavailable or mismatched.",
                code="plugin_manifest_unavailable",
            )
        tool = next((
            item for item in components
            if isinstance(item, Mapping)
            and item.get("id") == component_id
            and item.get("type") == "tool"
        ), None)
        if tool is None:
            raise ActionAuthorizationError(
                "Installed Tool component is not declared.",
                code="unknown_plugin_component",
            )
        return manifest, tool

    def set_global(self, plugin_id: str, component_id: str, enabled: bool) -> dict[str, Any]:
        self._tool(plugin_id, component_id)
        identity = self._installation_identity(plugin_id)
        self._store.set_global(plugin_id, component_id, enabled, identity)
        return self.review(plugin_id, component_id)

    def set_any_chat_authorized(
        self, plugin_id: str, component_id: str, enabled: bool
    ) -> dict[str, Any]:
        self._tool(plugin_id, component_id)
        identity = self._installation_identity(plugin_id)
        self._store.set_any_chat_authorized(
            plugin_id, component_id, enabled, identity
        )
        return self.review(plugin_id, component_id)

    def any_chat_authorized(self, plugin_id: str, component_id: str) -> bool:
        self._tool(plugin_id, component_id)
        identity = self._installation_identity(plugin_id)
        return self._store.get_any_chat_authorized(
            plugin_id, component_id, identity
        )

    def set_chat(
        self, plugin_id: str, component_id: str, conversation_id: str,
        active: bool | None,
    ) -> dict[str, Any]:
        _manifest, _tool = self._tool(plugin_id, component_id)
        identity = self._installation_identity(plugin_id)
        if active is True and not self._store.get_global(plugin_id, component_id, identity):
            raise ActionAuthorizationError(
                "A chat cannot activate a Tool that is globally unavailable.",
                code="tool_globally_disabled",
            )
        self._store.set_chat_override(plugin_id, component_id, conversation_id, active, identity)
        return self.review(plugin_id, component_id, conversation_id)

    def review(
        self, plugin_id: str, component_id: str, conversation_id: str | None = None
    ) -> dict[str, Any]:
        manifest, tool = self._tool(plugin_id, component_id)
        identity = self._installation_identity(plugin_id)
        result = (
            self._store.effective(plugin_id, component_id, conversation_id, identity)
            if conversation_id is not None
            else {
                "plugin_id": plugin_id,
                "component_id": component_id,
                "global_enabled": self._store.get_global(plugin_id, component_id, identity),
            }
        )
        result["any_chat_authorized"] = self._store.get_any_chat_authorized(
            plugin_id, component_id, identity
        )
        dependency_details: list[dict[str, Any]] = []
        if self._dependency_review is not None:
            try:
                dependency_state = self._dependency_review(
                    plugin_id, component_id, tool, conversation_id
                )
            except Exception:
                dependency_state = {"ready": False, "details": []}
            if not isinstance(dependency_state, Mapping) or type(dependency_state.get("ready")) is not bool:
                dependency_state = {"ready": False, "details": []}
            ready = dependency_state["ready"]
            activation_ready = dependency_state.get("activation_ready", False) is True
            selection_ready = dependency_state.get("selection_ready", True) is True
            selection_required = dependency_state.get("selection_required", False) is True
            selection_status = dependency_state.get(
                "selection_status",
                "selected" if selection_required and selection_ready
                else ("selection_required" if selection_required else "not_required"),
            )
            if selection_status not in {
                "not_required", "selected", "blocked", "unavailable", "selection_required"
            }:
                selection_status = "unavailable"
            raw_details = dependency_state.get("details", [])
            if isinstance(raw_details, list):
                dependency_details = [
                    dict(item) for item in raw_details if isinstance(item, Mapping)
                ]
        else:
            ready = bool(self._dependency_ready(plugin_id, component_id, tool))
            activation_ready = False
            selection_ready = True
            selection_required = False
            selection_status = "not_required"
        running = bool(self._runtime_ready(plugin_id, component_id, manifest, tool))
        result["dependencies_ready"] = ready
        result["activation_ready"] = activation_ready
        result["dependency_details"] = dependency_details
        result["integration_selection_ready"] = selection_ready
        result["integration_selection_required"] = selection_required
        result["integration_selection_status"] = selection_status
        result["runtime_ready"] = running
        global_enabled = bool(result["global_enabled"])
        result["effective_global_selection_available"] = global_enabled and (
            (ready and selection_ready)
            or (
                activation_ready
                and (
                    selection_ready
                    or (selection_required and selection_status == "blocked")
                )
            )
        )
        result["effective_global_available"] = global_enabled and ready and selection_ready and running
        reasons: list[str] = []
        if not global_enabled:
            reasons.append("globally_disabled")
        if conversation_id is not None and result.get("chat_override") is False:
            reasons.append("disabled_in_chat")
        if not ready:
            reasons.append("dependencies_not_ready")
        if not selection_ready:
            reasons.append("integration_selection_not_ready")
        if not running:
            reasons.append("runtime_not_ready")
        result["availability_reasons"] = reasons
        if conversation_id is not None:
            result["chat_active"] = bool(
                global_enabled and result.get("chat_override") is not False
            )
            result["available"] = bool(
                result["chat_active"] and ready and selection_ready and running
            )
        return result

    def require_available(self, plugin_id: str, component_id: str, conversation_id: str) -> dict[str, Any]:
        state = self.review(plugin_id, component_id, conversation_id)
        if not state["available"]:
            raise ActionAuthorizationError(
                "Tool is not globally enabled, active in this chat, dependency-ready, or runtime-ready.",
                code="tool_not_available",
            )
        return state


__all__ = ["ToolAvailabilityStore", "ToolAvailabilityService"]
