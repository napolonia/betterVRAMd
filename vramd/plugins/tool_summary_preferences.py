"""Dedicated persistence for per-Tool result-summary preferences.

These preferences are application-owned Toolbox settings, separate from a
plugin's ordinary configuration and Tool availability/Auto-start state.
"""
from __future__ import annotations

from contextlib import closing
import os
from pathlib import Path
import re
import sqlite3
import threading

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_COMPONENT_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")


class ToolSummaryPreferenceStore:
    """Persist optional user overrides keyed by stable Tool identity."""

    def __init__(self, database_file: str | Path) -> None:
        self.database_file = Path(database_file).expanduser()
        self.database_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        self._lock = threading.RLock()
        with closing(self._connect()) as db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS toolbox_tool_summary_preferences (
                    plugin_id TEXT NOT NULL,
                    component_id TEXT NOT NULL,
                    enabled INTEGER NOT NULL CHECK(enabled IN (0, 1)),
                    PRIMARY KEY(plugin_id, component_id)
                )
            """)
        if os.name == "posix":
            os.chmod(self.database_file, 0o600)

    def _connect(self) -> sqlite3.Connection:
        db = sqlite3.connect(self.database_file, timeout=10.0, isolation_level=None)
        db.execute("PRAGMA busy_timeout=10000")
        return db

    @staticmethod
    def _validate(plugin_id: str, component_id: str) -> None:
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise ValueError("Invalid plugin id.")
        if not isinstance(component_id, str) or not _COMPONENT_ID.fullmatch(component_id):
            raise ValueError("Invalid component id.")

    def get_override(self, plugin_id: str, component_id: str) -> bool | None:
        self._validate(plugin_id, component_id)
        with self._lock, closing(self._connect()) as db:
            row = db.execute(
                """
                SELECT enabled FROM toolbox_tool_summary_preferences
                WHERE plugin_id=? AND component_id=?
                """,
                (plugin_id, component_id),
            ).fetchone()
        return bool(row[0]) if row is not None else None

    def set_override(
        self, plugin_id: str, component_id: str, enabled: bool | None
    ) -> bool | None:
        self._validate(plugin_id, component_id)
        if enabled is not None and type(enabled) is not bool:
            raise ValueError("summary_enabled must be a boolean or null.")
        with self._lock, closing(self._connect()) as db:
            if enabled is None:
                db.execute(
                    """
                    DELETE FROM toolbox_tool_summary_preferences
                    WHERE plugin_id=? AND component_id=?
                    """,
                    (plugin_id, component_id),
                )
            else:
                db.execute(
                    """
                    INSERT INTO toolbox_tool_summary_preferences
                        (plugin_id, component_id, enabled)
                    VALUES (?, ?, ?)
                    ON CONFLICT(plugin_id, component_id)
                    DO UPDATE SET enabled=excluded.enabled
                    """,
                    (plugin_id, component_id, int(enabled)),
                )
        return enabled
