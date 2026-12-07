"""Permissioned integration catalog metadata.

Catalog entries are declarative only. This module never imports, launches, or
executes plugin code; runtime integration support requires a separate design.
"""
from __future__ import annotations

import json
import os
import re
import stat
import tempfile
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_PERMISSION_IDS = frozenset({
    "models.read",
    "library.read",
    "library.write",
    "chat.context",
    "inference.submit",
})
_MAX_PLUGINS = 128
_MAX_CATALOG_BYTES = 1024 * 1024
_MAX_DESCRIPTION = 500


class PluginCatalogError(ValueError):
    """Invalid or unavailable plugin catalog data."""


class PluginCatalog:
    """Persist user-managed plugin descriptors and dormant permission grants."""

    def __init__(self, path: Path | None = None):
        config_home = Path(
            os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
        ).expanduser()
        self.path = (path or (config_home / "bettervramd" / "plugins.json")).expanduser()
        self._lock = threading.RLock()

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(timezone.utc).isoformat()

    @staticmethod
    def supported_permissions() -> list[dict[str, str]]:
        return [
            {"id": "models.read", "label": "Read registered model metadata"},
            {"id": "library.read", "label": "Read Library documents"},
            {"id": "library.write", "label": "Add or modify Library documents"},
            {"id": "chat.context", "label": "Receive explicitly selected chat context"},
            {"id": "inference.submit", "label": "Submit inference requests"},
        ]

    def _read(self) -> dict[str, dict[str, Any]]:
        try:
            parent_info = self.path.parent.lstat()
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise PluginCatalogError("The plugin catalog directory could not be read.") from exc
        if not stat.S_ISDIR(parent_info.st_mode):
            raise PluginCatalogError("The plugin catalog directory must be a real directory.")
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise PluginCatalogError("The plugin catalog could not be read.") from exc
        if stat.S_ISLNK(info.st_mode):
            raise PluginCatalogError("The plugin catalog must not be a symbolic link.")
        if not stat.S_ISREG(info.st_mode):
            raise PluginCatalogError("The plugin catalog must be a regular file.")
        if info.st_size > _MAX_CATALOG_BYTES:
            raise PluginCatalogError("The plugin catalog exceeds the 1 MiB size limit.")

        descriptor = -1
        try:
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(self.path, flags)
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode):
                raise PluginCatalogError("The plugin catalog must be a regular file.")
            if opened.st_size > _MAX_CATALOG_BYTES:
                raise PluginCatalogError("The plugin catalog exceeds the 1 MiB size limit.")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                encoded = handle.read(_MAX_CATALOG_BYTES + 1)
            if len(encoded) > _MAX_CATALOG_BYTES:
                raise PluginCatalogError("The plugin catalog exceeds the 1 MiB size limit.")
            raw = json.loads(encoded.decode("utf-8"))
        except PluginCatalogError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError) as exc:
            raise PluginCatalogError("The plugin catalog could not be read.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if (
            not isinstance(raw, dict)
            or type(raw.get("version")) is not int
            or raw.get("version") != 1
            or not isinstance(raw.get("plugins"), list)
        ):
            raise PluginCatalogError("The plugin catalog has an unsupported format.")
        if len(raw["plugins"]) > _MAX_PLUGINS:
            raise PluginCatalogError("The plugin catalog exceeds its 128-entry limit.")
        plugins: dict[str, dict[str, Any]] = {}
        for entry in raw["plugins"]:
            if not isinstance(entry, dict):
                raise PluginCatalogError("The plugin catalog contains an invalid entry.")
            plugin_id = entry.get("id")
            if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
                raise PluginCatalogError("The plugin catalog contains an invalid identifier.")
            if plugin_id in plugins:
                raise PluginCatalogError("The plugin catalog contains duplicate identifiers.")
            plugins[plugin_id] = self._normalize_entry(entry)
        return plugins

    def _normalize_entry(self, entry: dict[str, Any]) -> dict[str, Any]:
        plugin_id = entry.get("id")
        name = entry.get("name")
        description = entry.get("description", "")
        requested = entry.get("requested_permissions", [])
        granted = entry.get("granted_permissions", [])
        enabled = entry.get("enabled", False)
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginCatalogError("Plugin id must be 2–64 lowercase letters, digits, dots, underscores or hyphens.")
        if not isinstance(name, str) or not name.strip() or len(name.strip()) > 80:
            raise PluginCatalogError("Plugin name must contain 1–80 characters.")
        if not isinstance(description, str) or len(description) > _MAX_DESCRIPTION:
            raise PluginCatalogError("Plugin description must be at most 500 characters.")
        if not isinstance(requested, list) or len(requested) > len(_PERMISSION_IDS):
            raise PluginCatalogError("requested_permissions must be a list of supported permission ids.")
        if any(not isinstance(item, str) or item not in _PERMISSION_IDS for item in requested):
            raise PluginCatalogError("A plugin requested an unsupported permission.")
        requested = list(dict.fromkeys(requested))
        if not isinstance(granted, list) or any(
            not isinstance(item, str) or item not in requested for item in granted
        ):
            raise PluginCatalogError("Granted permissions must be a subset of requested permissions.")
        if type(enabled) is not bool:
            raise PluginCatalogError("enabled must be a boolean.")
        return {
            "id": plugin_id,
            "name": name.strip(),
            "description": description.strip(),
            "requested_permissions": requested,
            "granted_permissions": list(dict.fromkeys(granted)),
            "enabled": enabled,
            "execution_available": False,
            "status": "catalog_only",
            "created_at": str(entry.get("created_at") or self._timestamp()),
            "updated_at": str(entry.get("updated_at") or self._timestamp()),
        }

    def _write(self, plugins: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            parent_info = self.path.parent.lstat()
        except OSError as exc:
            raise PluginCatalogError("The plugin catalog directory could not be secured.") from exc
        if not stat.S_ISDIR(parent_info.st_mode):
            raise PluginCatalogError("The plugin catalog directory must be a real directory.")
        if os.name == "posix":
            try:
                os.chmod(self.path.parent, 0o700)
            except OSError as exc:
                raise PluginCatalogError("The plugin catalog directory could not be secured.") from exc
        try:
            existing = self.path.lstat()
        except FileNotFoundError:
            existing = None
        except OSError as exc:
            raise PluginCatalogError("The plugin catalog could not be written.") from exc
        if existing is not None and stat.S_ISLNK(existing.st_mode):
            raise PluginCatalogError("The plugin catalog must not be a symbolic link.")

        payload = json.dumps(
            {"version": 1, "plugins": list(plugins.values())},
            ensure_ascii=False,
            indent=2,
        ) + "\n"
        descriptor, temporary = tempfile.mkstemp(
            prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
        )
        try:
            if hasattr(os, "fchmod"):
                os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary, self.path)
            if os.name == "posix":
                os.chmod(self.path, 0o600)
                directory_fd = os.open(
                    self.path.parent,
                    os.O_RDONLY | getattr(os, "O_DIRECTORY", 0),
                )
                try:
                    os.fsync(directory_fd)
                finally:
                    os.close(directory_fd)
        except Exception:
            try:
                os.unlink(temporary)
            except OSError:
                pass
            raise

    def list_plugins(self) -> dict[str, Any]:
        with self._lock:
            plugins = self._read()
            return {
                "data": sorted(plugins.values(), key=lambda item: item["name"].casefold()),
                "execution_available": False,
                "supported_permissions": self.supported_permissions(),
            }

    def add_plugin(self, payload: dict[str, Any]) -> dict[str, Any]:
        allowed = {"id", "name", "description", "requested_permissions"}
        if set(payload) != allowed:
            raise PluginCatalogError(
                "Plugin descriptors require exactly id, name, description and requested_permissions."
            )
        entry = self._normalize_entry(payload)
        with self._lock:
            plugins = self._read()
            if entry["id"] in plugins:
                raise PluginCatalogError("A plugin with this id is already in the catalog.")
            if len(plugins) >= _MAX_PLUGINS:
                raise PluginCatalogError("The plugin catalog has reached its 128-entry limit.")
            self._write({**plugins, entry["id"]: entry})
        return entry

    def update_plugin(self, plugin_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginCatalogError("Invalid plugin id.")
        if not payload or set(payload) - {"enabled", "granted_permissions"}:
            raise PluginCatalogError("Only enabled and granted_permissions can be updated.")
        with self._lock:
            plugins = self._read()
            if plugin_id not in plugins:
                raise KeyError(plugin_id)
            current = plugins[plugin_id]
            updated = {**current, **payload, "updated_at": self._timestamp()}
            updated = self._normalize_entry(updated)
            plugins[plugin_id] = updated
            self._write(plugins)
            return updated

    def delete_plugin(self, plugin_id: str) -> bool:
        if not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginCatalogError("Invalid plugin id.")
        with self._lock:
            plugins = self._read()
            if plugin_id not in plugins:
                return False
            del plugins[plugin_id]
            self._write(plugins)
            return True
