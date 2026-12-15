"""Strict, atomic persistence for the installed-plugin registry.

The registry records installation state only. Plugin metadata remains in the
validated installed manifest; this module never imports or executes plugin code.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
import json
import os
import re
import stat
import tempfile
import threading
from pathlib import Path
from typing import Any

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?\+00:00$")
_REGISTRY_SCHEMA_VERSION = 1
_MAX_REGISTRY_BYTES = 1024 * 1024
_MAX_PLUGINS = 128


class PluginRegistryError(ValueError):
    """The installed-plugin registry is invalid or unavailable."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class PluginRegistryEntry:
    """Persisted installation facts, not editable plugin metadata."""

    plugin_id: str
    plugin_version: str
    install_dir: str
    installed_at: str


def default_plugin_registry_path() -> Path:
    """Return the platform configuration path for installed plugin records."""
    if os.name == "nt":
        base = os.environ.get("APPDATA")
        if base:
            return Path(base).expanduser() / "betterVRAMd" / "installed_plugins.json"
        return Path.home() / "AppData" / "Roaming" / "betterVRAMd" / "installed_plugins.json"

    config_home = os.environ.get("XDG_CONFIG_HOME")
    if config_home:
        return Path(config_home).expanduser() / "bettervramd" / "installed_plugins.json"
    return Path.home() / ".config" / "bettervramd" / "installed_plugins.json"


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r} is not allowed")


def _validate_entry(raw: Any) -> PluginRegistryEntry:
    if not isinstance(raw, dict) or set(raw) != {
        "plugin_id", "plugin_version", "install_dir", "installed_at"
    }:
        raise PluginRegistryError("invalid_entry", "Registry entry has missing or unknown fields.")

    plugin_id = raw["plugin_id"]
    version = raw["plugin_version"]
    install_dir = raw["install_dir"]
    installed_at = raw["installed_at"]

    if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
        raise PluginRegistryError("invalid_entry", "Registry entry has an invalid plugin id.")
    if not isinstance(version, str) or not version or len(version) > 64:
        raise PluginRegistryError("invalid_entry", "Registry entry has an invalid plugin version.")
    # Slice 04 deliberately uses a single ID-named directory, not arbitrary paths.
    if install_dir != plugin_id:
        raise PluginRegistryError("invalid_entry", "Registry install directory must match its plugin id.")
    if not isinstance(installed_at, str) or not _TIMESTAMP.fullmatch(installed_at):
        raise PluginRegistryError("invalid_entry", "Registry entry has an invalid UTC installation timestamp.")
    try:
        parsed = datetime.fromisoformat(installed_at)
    except ValueError as exc:
        raise PluginRegistryError("invalid_entry", "Registry entry has an invalid installation timestamp.") from exc
    if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        raise PluginRegistryError("invalid_entry", "Registry installation timestamp must be UTC.")

    return PluginRegistryEntry(plugin_id, version, install_dir, installed_at)


class PluginRegistry:
    """Read and atomically update the application's installed-plugin registry."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path).expanduser() if path is not None else default_plugin_registry_path()
        self._lock = threading.RLock()

    @staticmethod
    def _timestamp() -> str:
        return datetime.now(timezone.utc).isoformat()

    def _ensure_parent(self, *, create: bool) -> None:
        try:
            if create:
                self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            info = self.path.parent.lstat()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise PluginRegistryError("registry_unavailable", "Registry directory could not be accessed.") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise PluginRegistryError("unsafe_registry_directory", "Registry parent must be a real directory.")
        if os.name == "posix" and create:
            try:
                os.chmod(self.path.parent, 0o700)
            except OSError as exc:
                raise PluginRegistryError("registry_unavailable", "Registry directory permissions could not be secured.") from exc

    def _read(self) -> dict[str, PluginRegistryEntry]:
        self._ensure_parent(create=False)
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return {}
        except OSError as exc:
            raise PluginRegistryError("registry_unavailable", "Registry file could not be inspected.") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise PluginRegistryError("unsafe_registry_file", "Registry must be a regular, non-linked file.")
        if info.st_size > _MAX_REGISTRY_BYTES:
            raise PluginRegistryError("registry_too_large", "Registry exceeds the 1 MiB size limit.")

        descriptor = -1
        try:
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(self.path, flags)
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > _MAX_REGISTRY_BYTES:
                raise PluginRegistryError("unsafe_registry_file", "Registry changed or is not a regular file.")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                encoded = handle.read(_MAX_REGISTRY_BYTES + 1)
            if len(encoded) > _MAX_REGISTRY_BYTES:
                raise PluginRegistryError("registry_too_large", "Registry exceeds the 1 MiB size limit.")
            raw = json.loads(
                encoded.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_constant,
            )
        except PluginRegistryError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
            raise PluginRegistryError("registry_corrupt", f"Registry JSON is invalid: {exc}") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(raw, dict)
            or set(raw) != {"schema_version", "plugins"}
            or type(raw.get("schema_version")) is not int
            or raw["schema_version"] != _REGISTRY_SCHEMA_VERSION
            or not isinstance(raw.get("plugins"), list)
        ):
            raise PluginRegistryError("unsupported_registry", "Registry has an unsupported schema.")
        if len(raw["plugins"]) > _MAX_PLUGINS:
            raise PluginRegistryError("registry_full", "Registry exceeds the 128-plugin limit.")

        entries: dict[str, PluginRegistryEntry] = {}
        for item in raw["plugins"]:
            entry = _validate_entry(item)
            if entry.plugin_id in entries:
                raise PluginRegistryError("duplicate_plugin", "Registry contains duplicate plugin ids.")
            entries[entry.plugin_id] = entry
        return entries

    def _write(self, entries: dict[str, PluginRegistryEntry]) -> None:
        if len(entries) > _MAX_PLUGINS:
            raise PluginRegistryError("registry_full", "Registry exceeds the 128-plugin limit.")
        self._ensure_parent(create=True)
        payload = {
            "schema_version": _REGISTRY_SCHEMA_VERSION,
            "plugins": [
                {
                    "plugin_id": entry.plugin_id,
                    "plugin_version": entry.plugin_version,
                    "install_dir": entry.install_dir,
                    "installed_at": entry.installed_at,
                }
                for entry in sorted(entries.values(), key=lambda item: item.plugin_id)
            ],
        }
        encoded = (json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        if len(encoded) > _MAX_REGISTRY_BYTES:
            raise PluginRegistryError("registry_too_large", "Registry exceeds the 1 MiB size limit.")

        descriptor = -1
        temporary: str | None = None
        try:
            descriptor, temporary = tempfile.mkstemp(
                prefix=f".{self.path.name}.", suffix=".tmp", dir=self.path.parent
            )
            if hasattr(os, "fchmod"):
                os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                descriptor = -1
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            # Recheck the target immediately before replacement; never replace a link.
            try:
                existing = self.path.lstat()
            except FileNotFoundError:
                existing = None
            if existing is not None and (stat.S_ISLNK(existing.st_mode) or not stat.S_ISREG(existing.st_mode)):
                raise PluginRegistryError("unsafe_registry_file", "Registry must be a regular, non-linked file.")
            os.replace(temporary, self.path)
            temporary = None
            if os.name == "posix":
                # The replacement is already committed. Directory fsync improves
                # crash durability where supported, but must not turn a committed
                # registry write into a reported failure that triggers install rollback.
                try:
                    directory_fd = os.open(self.path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    pass
        except PluginRegistryError:
            raise
        except OSError as exc:
            raise PluginRegistryError("registry_write_failed", "Registry could not be written atomically.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def list_entries(self) -> list[PluginRegistryEntry]:
        with self._lock:
            entries = self._read()
            return [entries[key] for key in sorted(entries)]

    def get_entry(self, plugin_id: str) -> PluginRegistryEntry | None:
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginRegistryError("invalid_plugin_id", "Invalid plugin id.")
        with self._lock:
            return self._read().get(plugin_id)

    def register_installation(
        self, plugin_id: str, plugin_version: str, *, installed_at: str | None = None
    ) -> PluginRegistryEntry:
        timestamp = installed_at or self._timestamp()
        entry = _validate_entry({
            "plugin_id": plugin_id,
            "plugin_version": plugin_version,
            "install_dir": plugin_id,
            "installed_at": timestamp,
        })
        with self._lock:
            entries = self._read()
            if plugin_id in entries:
                raise PluginRegistryError("already_registered", "A plugin with this id is already registered.")
            if len(entries) >= _MAX_PLUGINS:
                raise PluginRegistryError("registry_full", "Registry exceeds the 128-plugin limit.")
            entries[plugin_id] = entry
            self._write(entries)
        return entry

    def update_installation(self, plugin_id: str, plugin_version: str) -> PluginRegistryEntry:
        """Atomically update the recorded package version, preserving install identity."""
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginRegistryError("invalid_plugin_id", "Invalid plugin id.")
        # Validate the new version and all persisted fields before taking the write lock.
        current_timestamp = self._timestamp()
        with self._lock:
            entries = self._read()
            current = entries.get(plugin_id)
            if current is None:
                raise PluginRegistryError("not_registered", "Plugin is not registered as installed.")
            entry = _validate_entry({
                "plugin_id": plugin_id,
                "plugin_version": plugin_version,
                "install_dir": current.install_dir,
                "installed_at": current.installed_at,
            })
            entries[plugin_id] = entry
            self._write(entries)
        return entry

    def unregister_installation(self, plugin_id: str) -> bool:
        """Remove only a registry record; filesystem cleanup belongs to the transaction owner."""
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginRegistryError("invalid_plugin_id", "Invalid plugin id.")
        with self._lock:
            entries = self._read()
            if plugin_id not in entries:
                return False
            del entries[plugin_id]
            self._write(entries)
            return True


__all__ = [
    "PluginRegistry",
    "PluginRegistryEntry",
    "PluginRegistryError",
    "default_plugin_registry_path",
]
