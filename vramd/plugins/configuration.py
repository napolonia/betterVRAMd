"""Private, per-plugin persistence for ordinary non-secret configuration.

Configuration is data only. This module never imports, evaluates, or executes
plugin content and deliberately provides no credential storage interface.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import shutil
import tempfile
import threading
from typing import Any, Callable

from .registry import PluginRegistry, PluginRegistryError

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
MAX_PLUGIN_CONFIG_BYTES = 256 * 1024
MAX_PLUGIN_CONFIG_DEPTH = 32


class PluginConfigError(ValueError):
    """Plugin configuration is invalid, unsafe, or unavailable."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def default_plugin_config_root() -> Path:
    """Return the platform configuration root for ordinary plugin settings."""
    if os.name == "nt":
        base = os.environ.get("APPDATA")
        if base:
            return Path(base).expanduser() / "betterVRAMd" / "plugin-config"
        return Path.home() / "AppData" / "Roaming" / "betterVRAMd" / "plugin-config"
    base = os.environ.get("XDG_CONFIG_HOME")
    if base:
        return Path(base).expanduser() / "bettervramd" / "plugin-config"
    return Path.home() / ".config" / "bettervramd" / "plugin-config"


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r} is not allowed")


def _validate_json_value(value: Any, depth: int = 0) -> None:
    if depth > MAX_PLUGIN_CONFIG_DEPTH:
        raise PluginConfigError("config_too_deep", "Plugin configuration exceeds the maximum JSON nesting depth.")
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        import math
        if not math.isfinite(value):
            raise PluginConfigError("invalid_config", "Plugin configuration cannot contain non-finite numbers.")
        return
    if isinstance(value, list):
        for item in value:
            _validate_json_value(item, depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise PluginConfigError("invalid_config", "Plugin configuration object keys must be strings.")
            _validate_json_value(item, depth + 1)
        return
    raise PluginConfigError("invalid_config", "Plugin configuration must contain only JSON-compatible values.")


def _validate_config(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise PluginConfigError("invalid_config", "Plugin configuration must be a JSON object.")
    _validate_json_value(value)
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise PluginConfigError("invalid_config", "Plugin configuration is not valid JSON data.") from exc
    if len(encoded) > MAX_PLUGIN_CONFIG_BYTES:
        raise PluginConfigError("config_too_large", f"Plugin configuration exceeds the {MAX_PLUGIN_CONFIG_BYTES}-byte limit.")
    return value


def _is_reparse_point(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return stat.S_ISLNK(info.st_mode) or bool(attributes & reparse_flag)


class PluginConfigStore:
    """Read and atomically replace configuration for registered plugins."""

    def __init__(
        self,
        root: str | os.PathLike[str] | None = None,
        registry: PluginRegistry | None = None,
    ) -> None:
        self.root = Path(root).expanduser() if root is not None else default_plugin_config_root()
        self.registry = registry or PluginRegistry()
        self._lock = threading.RLock()

    def _plugin_id(self, plugin_id: str) -> str:
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginConfigError("invalid_plugin_id", "Invalid plugin id.")
        try:
            entry = self.registry.get_entry(plugin_id)
        except PluginRegistryError as exc:
            raise PluginConfigError(exc.code, str(exc)) from exc
        if entry is None:
            raise PluginConfigError("not_registered", "Plugin is not registered as installed.")
        return plugin_id

    def _ensure_root(self, *, create: bool) -> None:
        try:
            if create:
                self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            info = self.root.lstat()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise PluginConfigError("config_unavailable", "Plugin configuration directory is unavailable.") from exc
        if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
            raise PluginConfigError("unsafe_config_directory", "Plugin configuration root must be a real directory.")
        if create and os.name == "posix":
            try:
                os.chmod(self.root, 0o700)
            except OSError as exc:
                raise PluginConfigError("config_unavailable", "Plugin configuration directory permissions could not be secured.") from exc

    def _plugin_directory(self, plugin_id: str, *, create: bool) -> Path:
        self._ensure_root(create=create)
        directory = self.root / plugin_id
        try:
            if create:
                directory.mkdir(mode=0o700)
            info = directory.lstat()
        except FileNotFoundError:
            if not create:
                return directory
            raise PluginConfigError("config_unavailable", "Plugin configuration directory could not be created.")
        except FileExistsError:
            info = directory.lstat()
        except OSError as exc:
            raise PluginConfigError("config_unavailable", "Plugin configuration directory could not be accessed.") from exc
        if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
            raise PluginConfigError("unsafe_config_directory", "Plugin configuration directory must be a real directory.")
        if create and os.name == "posix":
            try:
                os.chmod(directory, 0o700)
            except OSError as exc:
                raise PluginConfigError("config_unavailable", "Plugin configuration directory permissions could not be secured.") from exc
        return directory

    def get_config(self, plugin_id: str) -> dict[str, Any]:
        plugin_id = self._plugin_id(plugin_id)
        with self._lock:
            directory = self._plugin_directory(plugin_id, create=False)
            try:
                directory_info = directory.lstat()
            except FileNotFoundError:
                return {}
            if _is_reparse_point(directory_info) or not stat.S_ISDIR(directory_info.st_mode):
                raise PluginConfigError("unsafe_config_directory", "Plugin configuration directory must be a real directory.")
            path = directory / "config.json"
            try:
                info = path.lstat()
            except FileNotFoundError:
                return {}
            except OSError as exc:
                raise PluginConfigError("config_unavailable", "Plugin configuration file could not be inspected.") from exc
            if _is_reparse_point(info) or not stat.S_ISREG(info.st_mode):
                raise PluginConfigError("unsafe_config_file", "Plugin configuration must be a regular, non-linked file.")
            if info.st_size > MAX_PLUGIN_CONFIG_BYTES:
                raise PluginConfigError("config_too_large", "Plugin configuration exceeds the size limit.")
            descriptor = -1
            try:
                flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
                descriptor = os.open(path, flags)
                opened = os.fstat(descriptor)
                if _is_reparse_point(opened) or not stat.S_ISREG(opened.st_mode) or opened.st_size > MAX_PLUGIN_CONFIG_BYTES:
                    raise PluginConfigError("unsafe_config_file", "Plugin configuration changed or is not a regular file.")
                with os.fdopen(descriptor, "rb") as handle:
                    descriptor = -1
                    encoded = handle.read(MAX_PLUGIN_CONFIG_BYTES + 1)
                if len(encoded) > MAX_PLUGIN_CONFIG_BYTES:
                    raise PluginConfigError("config_too_large", "Plugin configuration exceeds the size limit.")
                raw = json.loads(
                    encoded.decode("utf-8"),
                    object_pairs_hook=_reject_duplicate_keys,
                    parse_constant=_reject_constant,
                )
            except PluginConfigError:
                raise
            except (OSError, UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
                raise PluginConfigError("config_corrupt", f"Plugin configuration JSON is invalid: {exc}") from exc
            finally:
                if descriptor >= 0:
                    os.close(descriptor)
            return dict(_validate_config(raw))

    def set_config(self, plugin_id: str, config: dict[str, Any]) -> dict[str, Any]:
        plugin_id = self._plugin_id(plugin_id)
        normalized = _validate_config(config)
        encoded = (json.dumps(normalized, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        if len(encoded) > MAX_PLUGIN_CONFIG_BYTES:
            raise PluginConfigError("config_too_large", f"Plugin configuration exceeds the {MAX_PLUGIN_CONFIG_BYTES}-byte limit.")
        with self._lock:
            # Refuse to replace corrupt or unsafe existing data implicitly.
            # An explicit repair workflow can be designed separately.
            self.get_config(plugin_id)
            directory = self._plugin_directory(plugin_id, create=True)
            path = directory / "config.json"
            try:
                existing = path.lstat()
            except FileNotFoundError:
                existing = None
            except OSError as exc:
                raise PluginConfigError("config_unavailable", "Plugin configuration file could not be inspected.") from exc
            if existing is not None and (_is_reparse_point(existing) or not stat.S_ISREG(existing.st_mode)):
                raise PluginConfigError("unsafe_config_file", "Plugin configuration must be a regular, non-linked file.")
            descriptor = -1
            temporary: str | None = None
            try:
                descriptor, temporary = tempfile.mkstemp(prefix=".config.", suffix=".tmp", dir=directory)
                if hasattr(os, "fchmod"):
                    os.fchmod(descriptor, 0o600)
                with os.fdopen(descriptor, "wb") as handle:
                    descriptor = -1
                    handle.write(encoded)
                    handle.flush()
                    os.fsync(handle.fileno())
                # Do not replace an unsafe target that appeared while writing.
                try:
                    current = path.lstat()
                except FileNotFoundError:
                    current = None
                if current is not None and (_is_reparse_point(current) or not stat.S_ISREG(current.st_mode)):
                    raise PluginConfigError("unsafe_config_file", "Plugin configuration target changed to an unsafe file.")
                os.replace(temporary, path)
                temporary = None
                if os.name == "posix":
                    try:
                        directory_fd = os.open(directory, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                        try:
                            os.fsync(directory_fd)
                        finally:
                            os.close(directory_fd)
                    except OSError:
                        pass
            except PluginConfigError:
                raise
            except OSError as exc:
                raise PluginConfigError("config_write_failed", "Plugin configuration could not be written atomically.") from exc
            finally:
                if descriptor >= 0:
                    os.close(descriptor)
                if temporary is not None:
                    try:
                        os.unlink(temporary)
                    except OSError:
                        pass
        return dict(normalized)

    def update_config(
        self, plugin_id: str, updater: Callable[[dict[str, Any]], dict[str, Any]]
    ) -> dict[str, Any]:
        """Atomically read, transform, and persist one plugin configuration."""
        if not callable(updater):
            raise TypeError("updater must be callable.")
        with self._lock:
            current = self.get_config(plugin_id)
            updated = updater(dict(current))
            if not isinstance(updated, dict):
                raise PluginConfigError(
                    "invalid_config", "Plugin configuration update must return an object."
                )
            return self.set_config(plugin_id, updated)

    def _delete_plugin_config_after_uninstall(self, plugin_id: str) -> bool:
        """Delete one plugin's ordinary config after uninstall has committed.

        This internal cleanup deliberately works after registry removal. It
        refuses linked/special entries and never follows a path outside root.
        """
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise PluginConfigError("invalid_plugin_id", "Invalid plugin id.")
        with self._lock:
            self._ensure_root(create=False)
            directory = self.root / plugin_id
            try:
                info = directory.lstat()
            except FileNotFoundError:
                return False
            except OSError as exc:
                raise PluginConfigError("config_unavailable", "Plugin configuration directory could not be inspected.") from exc
            if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
                raise PluginConfigError("unsafe_config_directory", "Plugin configuration directory must be a real directory.")
            pending = [directory]
            while pending:
                current = pending.pop()
                try:
                    with os.scandir(current) as entries:
                        for entry in entries:
                            child_info = entry.stat(follow_symlinks=False)
                            if _is_reparse_point(child_info):
                                raise PluginConfigError("unsafe_config_entry", "Plugin configuration contains a linked entry.")
                            if stat.S_ISDIR(child_info.st_mode):
                                pending.append(Path(entry.path))
                            elif not stat.S_ISREG(child_info.st_mode):
                                raise PluginConfigError("unsafe_config_entry", "Plugin configuration contains a special entry.")
                except PluginConfigError:
                    raise
                except OSError as exc:
                    raise PluginConfigError("config_unavailable", "Plugin configuration could not be inspected.") from exc
            try:
                shutil.rmtree(directory)
            except OSError as exc:
                raise PluginConfigError("config_delete_failed", "Plugin configuration could not be deleted.") from exc
            return True

    def clear_config(self, plugin_id: str) -> None:
        self.set_config(plugin_id, {})


__all__ = [
    "MAX_PLUGIN_CONFIG_BYTES",
    "MAX_PLUGIN_CONFIG_DEPTH",
    "PluginConfigError",
    "PluginConfigStore",
    "default_plugin_config_root",
]
