"""Persistent application-owned sandbox defaults and plugin overrides.

Only capability settings are stored here. Per-installation filesystem roots
remain application-resolved at launch time and cannot be supplied by a plugin
or by this settings store.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
from typing import Any

from .sandbox_policy import (
    SandboxPolicy,
    SandboxPolicyError,
    SandboxPolicyOverrides,
    SandboxResourceLimits,
    resolve_sandbox_policy,
)

_SCHEMA_VERSION = 1
_MAX_STORE_BYTES = 256 * 1024
_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_ALLOWED_FIELDS = frozenset({
    "network_access",
    "process_execution",
    "environment_variables",
    "resource_limits",
})
_LIMIT_FIELDS = frozenset({
    "memory_bytes", "process_count", "open_files", "cpu_seconds",
})


class SandboxPolicyStoreError(ValueError):
    """Persistent sandbox policy is invalid, unsafe, or unavailable."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def default_sandbox_policy_path() -> Path:
    """Return the private application configuration path for sandbox policy."""
    if os.name == "nt":
        base = os.environ.get("APPDATA")
        root = Path(base).expanduser() if base else Path.home() / "AppData" / "Roaming"
        return root / "betterVRAMd" / "sandbox-policy.json"
    base = os.environ.get("XDG_CONFIG_HOME")
    root = Path(base).expanduser() if base else Path.home() / ".config"
    return root / "bettervramd" / "sandbox-policy.json"


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r} is not allowed")


def _serialize_overrides(value: SandboxPolicyOverrides) -> dict[str, Any]:
    unsupported = (
        "filesystem", "system_information", "device_access",
        "clipboard_access", "desktop_automation",
    )
    if any(getattr(value, name) is not None for name in unsupported):
        raise SandboxPolicyStoreError(
            "unsupported_policy", "Filesystem and unsupported host capabilities cannot be overridden in this slice."
        )
    if value.environment_variables is not None:
        try:
            SandboxPolicy(environment_variables=value.environment_variables)
        except SandboxPolicyError as exc:
            raise SandboxPolicyStoreError(
                "invalid_policy", "Environment variable names are invalid."
            ) from exc
    result: dict[str, Any] = {}
    for name in sorted(_ALLOWED_FIELDS):
        item = getattr(value, name)
        if item is None:
            continue
        if name == "resource_limits":
            result[name] = {
                field: getattr(item, field)
                for field in sorted(_LIMIT_FIELDS)
                if getattr(item, field) is not None
            }
        else:
            result[name] = list(item) if name == "environment_variables" else item
    return result


def _parse_overrides(value: Any) -> SandboxPolicyOverrides:
    if not isinstance(value, dict) or set(value) - _ALLOWED_FIELDS:
        raise SandboxPolicyStoreError(
            "invalid_policy", "Sandbox policy contains unsupported or invalid fields."
        )
    parsed: dict[str, Any] = {}
    for name, item in value.items():
        if name == "environment_variables":
            if not isinstance(item, list) or any(
                not isinstance(entry, str) for entry in item
            ):
                raise SandboxPolicyStoreError(
                    "invalid_policy", "Environment variable access must be a list of names."
                )
            try:
                SandboxPolicy(environment_variables=tuple(item))
            except SandboxPolicyError as exc:
                raise SandboxPolicyStoreError(
                    "invalid_policy", "Environment variable names are invalid."
                ) from exc
            parsed[name] = tuple(item)
        elif name == "resource_limits":
            if not isinstance(item, dict) or set(item) - _LIMIT_FIELDS:
                raise SandboxPolicyStoreError(
                    "invalid_policy", "Sandbox resource limits are invalid."
                )
            try:
                parsed[name] = SandboxResourceLimits(**item)
            except (TypeError, SandboxPolicyError) as exc:
                raise SandboxPolicyStoreError(
                    "invalid_policy", "Sandbox resource limits are invalid."
                ) from exc
        else:
            if type(item) is not bool:
                raise SandboxPolicyStoreError(
                    "invalid_policy", f"{name} must be a boolean."
                )
            parsed[name] = item
    try:
        return SandboxPolicyOverrides(**parsed)
    except (TypeError, SandboxPolicyError) as exc:
        raise SandboxPolicyStoreError(
            "invalid_policy", "Sandbox policy values are invalid."
        ) from exc


def parse_sandbox_policy_overrides(value: Any) -> SandboxPolicyOverrides:
    """Parse the bounded JSON representation used by API and owner RPC."""
    return _parse_overrides(value)


def sandbox_policy_overrides_json(value: SandboxPolicyOverrides) -> dict[str, Any]:
    """Return a JSON-safe sparse representation of one policy override."""
    if not isinstance(value, SandboxPolicyOverrides):
        raise SandboxPolicyStoreError("invalid_policy", "Sandbox policy overrides are invalid.")
    return _serialize_overrides(value)


class SandboxPolicyStore:
    """Atomically persist global defaults and sparse per-plugin overrides."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path).expanduser() if path is not None else default_sandbox_policy_path()
        self._lock = threading.RLock()

    @staticmethod
    def _plugin_id(plugin_id: str) -> str:
        if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
            raise SandboxPolicyStoreError("invalid_plugin_id", "Invalid plugin id.")
        return plugin_id

    def _ensure_directory(self, *, create: bool) -> None:
        directory = self.path.parent
        try:
            if create:
                directory.mkdir(parents=True, exist_ok=True, mode=0o700)
            info = directory.lstat()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise SandboxPolicyStoreError(
                "policy_unavailable", "Sandbox policy directory is unavailable."
            ) from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise SandboxPolicyStoreError(
                "unsafe_policy_directory", "Sandbox policy directory must be a real directory."
            )
        if create and os.name == "posix":
            try:
                os.chmod(directory, 0o700)
            except OSError as exc:
                raise SandboxPolicyStoreError(
                    "policy_unavailable", "Sandbox policy directory permissions could not be secured."
                ) from exc

    def _read(self) -> dict[str, Any]:
        self._ensure_directory(create=False)
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return {"schema_version": _SCHEMA_VERSION, "global_defaults": {}, "plugins": {}}
        except OSError as exc:
            raise SandboxPolicyStoreError(
                "policy_unavailable", "Sandbox policy file could not be inspected."
            ) from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise SandboxPolicyStoreError(
                "unsafe_policy_file", "Sandbox policy must be a regular, non-linked file."
            )
        if info.st_size > _MAX_STORE_BYTES:
            raise SandboxPolicyStoreError(
                "policy_too_large", "Sandbox policy file exceeds the size limit."
            )
        descriptor = -1
        try:
            descriptor = os.open(
                self.path,
                os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0),
            )
            opened = os.fstat(descriptor)
            if stat.S_ISLNK(opened.st_mode) or not stat.S_ISREG(opened.st_mode):
                raise SandboxPolicyStoreError(
                    "unsafe_policy_file", "Sandbox policy changed to an unsafe file."
                )
            if opened.st_size > _MAX_STORE_BYTES:
                raise SandboxPolicyStoreError(
                    "policy_too_large", "Sandbox policy file exceeds the size limit."
                )
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                raw = handle.read(_MAX_STORE_BYTES + 1)
            if len(raw) > _MAX_STORE_BYTES:
                raise SandboxPolicyStoreError(
                    "policy_too_large", "Sandbox policy file exceeds the size limit."
                )
            value = json.loads(
                raw.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_constant,
            )
        except SandboxPolicyStoreError:
            raise
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            raise SandboxPolicyStoreError(
                "policy_corrupt", "Sandbox policy file is invalid or unreadable."
            ) from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if (
            not isinstance(value, dict)
            or set(value) != {"schema_version", "global_defaults", "plugins"}
            or type(value.get("schema_version")) is not int
            or value.get("schema_version") != _SCHEMA_VERSION
            or not isinstance(value.get("plugins"), dict)
        ):
            raise SandboxPolicyStoreError(
                "policy_corrupt", "Sandbox policy file has an unsupported structure."
            )
        try:
            _parse_overrides(value["global_defaults"])
            for plugin_id, override in value["plugins"].items():
                self._plugin_id(plugin_id)
                _parse_overrides(override)
        except SandboxPolicyStoreError as exc:
            raise SandboxPolicyStoreError(
                "policy_corrupt", "Sandbox policy file contains invalid policy data."
            ) from exc
        return value

    def _write(self, value: dict[str, Any]) -> None:
        encoded = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        if len(encoded) > _MAX_STORE_BYTES:
            raise SandboxPolicyStoreError(
                "policy_too_large", "Sandbox policy file exceeds the size limit."
            )
        self._ensure_directory(create=True)
        descriptor = -1
        temporary: str | None = None
        try:
            descriptor, temporary = tempfile.mkstemp(
                prefix=".sandbox-policy.", suffix=".tmp", dir=self.path.parent
            )
            if hasattr(os, "fchmod"):
                os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                descriptor = -1
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                current = self.path.lstat()
            except FileNotFoundError:
                current = None
            if current is not None and (
                stat.S_ISLNK(current.st_mode) or not stat.S_ISREG(current.st_mode)
            ):
                raise SandboxPolicyStoreError(
                    "unsafe_policy_file", "Sandbox policy target changed to an unsafe file."
                )
            os.replace(temporary, self.path)
            temporary = None
            if os.name == "posix":
                try:
                    directory_fd = os.open(
                        self.path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                    )
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    pass
        except SandboxPolicyStoreError:
            raise
        except OSError as exc:
            raise SandboxPolicyStoreError(
                "policy_write_failed", "Sandbox policy could not be written atomically."
            ) from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            value = self._read()
            global_defaults = _parse_overrides(value["global_defaults"])
            plugins = {
                plugin_id: _parse_overrides(override)
                for plugin_id, override in value["plugins"].items()
            }
            return {
                "global_defaults": global_defaults,
                "plugins": plugins,
            }

    def get_global_defaults(self) -> SandboxPolicyOverrides:
        return self.snapshot()["global_defaults"]

    def get_plugin_overrides(self, plugin_id: str) -> SandboxPolicyOverrides:
        plugin_id = self._plugin_id(plugin_id)
        return self.snapshot()["plugins"].get(plugin_id, SandboxPolicyOverrides())

    def resolve(self, baseline: SandboxPolicy, plugin_id: str) -> SandboxPolicy:
        snapshot = self.snapshot()
        global_policy = resolve_sandbox_policy(baseline, snapshot["global_defaults"])
        return resolve_sandbox_policy(
            global_policy,
            snapshot["plugins"].get(self._plugin_id(plugin_id)),
        )

    def set_global_defaults(self, overrides: SandboxPolicyOverrides) -> SandboxPolicyOverrides:
        if not isinstance(overrides, SandboxPolicyOverrides):
            raise SandboxPolicyStoreError("invalid_policy", "Global sandbox defaults are invalid.")
        with self._lock:
            value = self._read()
            value["global_defaults"] = _serialize_overrides(overrides)
            self._write(value)
        return overrides

    def set_plugin_overrides(
        self, plugin_id: str, overrides: SandboxPolicyOverrides
    ) -> SandboxPolicyOverrides:
        plugin_id = self._plugin_id(plugin_id)
        if not isinstance(overrides, SandboxPolicyOverrides):
            raise SandboxPolicyStoreError("invalid_policy", "Plugin sandbox overrides are invalid.")
        with self._lock:
            value = self._read()
            serialized = _serialize_overrides(overrides)
            if serialized:
                value["plugins"][plugin_id] = serialized
            else:
                value["plugins"].pop(plugin_id, None)
            self._write(value)
        return overrides

    def clear_plugin_overrides(self, plugin_id: str) -> bool:
        plugin_id = self._plugin_id(plugin_id)
        with self._lock:
            value = self._read()
            removed = value["plugins"].pop(plugin_id, None) is not None
            if removed:
                self._write(value)
            return removed


__all__ = [
    "SandboxPolicyStore",
    "SandboxPolicyStoreError",
    "default_sandbox_policy_path",
    "parse_sandbox_policy_overrides",
    "sandbox_policy_overrides_json",
]
