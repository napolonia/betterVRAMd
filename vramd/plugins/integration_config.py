"""Persistent, non-secret Integration instance configuration.

This store persists Integration instance metadata/configuration and global/chat
selection references. Secret values are not accepted here; credentials remain
in the native PluginCredentialStore. No service connections or plugin code are
started by this module.
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
from typing import Any

from .components import ComponentCatalog, ComponentRef
from .config_schema import ConfigSchemaError, ConfigSchemaIssue, apply_integration_config_defaults, validate_integration_config
from .integrations import (
    IntegrationError,
    IntegrationInstance,
    IntegrationInstanceRef,
    IntegrationSelection,
    IntegrationUsageTracker,
    resolve_integration_selection,
)
from .registry import default_plugin_registry_path


_SCHEMA_VERSION = 1
_MAX_STORE_BYTES = 1024 * 1024
_MAX_INSTANCES = 256
_MAX_CHAT_ID = 128
_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_COMPONENT_ID = re.compile(r"^[a-z][a-z0-9._-]{0,63}$")
_INSTANCE_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
_SECRET_KEY_PARTS = ("password", "passwd", "secret", "api_key", "access_token", "refresh_token")


class IntegrationConfigError(ValueError):
    """Invalid or unavailable persisted Integration configuration."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class StoredIntegrationInstance:
    instance: IntegrationInstance
    config: dict[str, Any]
    config_valid: bool = True
    config_issues: tuple[ConfigSchemaIssue, ...] = ()


def default_integration_config_path() -> Path:
    """Return the application-owned Integration settings file path."""
    return default_plugin_registry_path().parent / "integrations.json"


def _component_ref(plugin_id: Any, component_id: Any) -> ComponentRef:
    if (
        not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id)
        or not isinstance(component_id, str) or not _COMPONENT_ID.fullmatch(component_id)
    ):
        raise IntegrationConfigError("invalid_component_ref", "Invalid Integration component reference.")
    return ComponentRef(plugin_id, component_id)


def _instance_ref(raw: Any) -> IntegrationInstanceRef:
    if not isinstance(raw, dict) or set(raw) != {"plugin_id", "component_id", "instance_id"}:
        raise IntegrationConfigError("invalid_instance_ref", "Invalid Integration instance reference.")
    component = _component_ref(raw["plugin_id"], raw["component_id"])
    instance_id = raw["instance_id"]
    if not isinstance(instance_id, str) or not _INSTANCE_ID.fullmatch(instance_id):
        raise IntegrationConfigError("invalid_instance_ref", "Invalid Integration instance identifier.")
    return IntegrationInstanceRef(component, instance_id)


def _ref_data(ref: IntegrationInstanceRef) -> dict[str, str]:
    return {
        "plugin_id": ref.component.plugin_id,
        "component_id": ref.component.component_id,
        "instance_id": ref.instance_id,
    }


def _validate_config(value: Any, depth: int = 0) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise IntegrationConfigError("invalid_config", "Integration configuration must be a JSON object.")
    if depth > 32:
        raise IntegrationConfigError("config_too_deep", "Integration configuration is too deeply nested.")
    for key, item in value.items():
        if not isinstance(key, str):
            raise IntegrationConfigError("invalid_config", "Configuration keys must be strings.")
        normalized = key.casefold().replace("-", "_")
        if any(part in normalized for part in _SECRET_KEY_PARTS):
            raise IntegrationConfigError(
                "secret_in_plaintext_config",
                "Secret values must use the secure credential store, not Integration configuration.",
            )
        if normalized in {"token", "credential", "credentials", "authorization", "client_secret"}:
            raise IntegrationConfigError(
                "secret_in_plaintext_config",
                "Secret values must use the secure credential store, not Integration configuration.",
            )
        _validate_value(item, depth + 1)
    try:
        encoded = json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError, RecursionError) as exc:
        raise IntegrationConfigError("invalid_config", "Integration configuration must contain JSON values.") from exc
    if len(encoded) > 256 * 1024:
        raise IntegrationConfigError("config_too_large", "Integration configuration exceeds 256 KiB.")
    return dict(value)


def _validate_value(value: Any, depth: int) -> None:
    if depth > 32:
        raise IntegrationConfigError("config_too_deep", "Integration configuration is too deeply nested.")
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        import math
        if not math.isfinite(value):
            raise IntegrationConfigError("invalid_config", "Non-finite numbers are not allowed.")
        return
    if isinstance(value, list):
        for item in value:
            _validate_value(item, depth + 1)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise IntegrationConfigError("invalid_config", "Configuration keys must be strings.")
            normalized = key.casefold().replace("-", "_")
            if (
                any(part in normalized for part in _SECRET_KEY_PARTS)
                or normalized in {"token", "credential", "credentials", "authorization", "client_secret"}
            ):
                raise IntegrationConfigError(
                    "secret_in_plaintext_config",
                    "Secret values must use the secure credential store, not Integration configuration.",
                )
            _validate_value(item, depth + 1)
        return
    raise IntegrationConfigError("invalid_config", "Integration configuration must contain JSON values.")


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r} is not allowed")


class IntegrationConfigStore:
    """Atomic persistence for Integration instances and selection defaults."""

    def __init__(
        self,
        path: str | os.PathLike[str] | None = None,
        *,
        usage_tracker: IntegrationUsageTracker | None = None,
    ) -> None:
        self.path = Path(path).expanduser() if path is not None else default_integration_config_path()
        self.usage_tracker = usage_tracker or IntegrationUsageTracker()
        self._lock = threading.RLock()

    def _empty(self) -> dict[str, Any]:
        return {"schema_version": _SCHEMA_VERSION, "instances": [], "global_selections": [], "chat_overrides": []}

    def _ensure_parent(self, *, create: bool) -> None:
        try:
            if create:
                self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            info = self.path.parent.lstat()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise IntegrationConfigError("store_unavailable", "Integration configuration directory is unavailable.") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise IntegrationConfigError("unsafe_store_directory", "Integration configuration directory must be a real directory.")
        if create and os.name == "posix":
            try:
                os.chmod(self.path.parent, 0o700)
            except OSError as exc:
                raise IntegrationConfigError("store_unavailable", "Integration configuration permissions could not be secured.") from exc

    def _read(self) -> dict[str, Any]:
        self._ensure_parent(create=False)
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return self._empty()
        except OSError as exc:
            raise IntegrationConfigError("store_unavailable", "Integration configuration file could not be inspected.") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            raise IntegrationConfigError("unsafe_store_file", "Integration configuration must be a regular, non-linked file.")
        if info.st_size > _MAX_STORE_BYTES:
            raise IntegrationConfigError("store_too_large", "Integration configuration exceeds 1 MiB.")
        descriptor = -1
        try:
            descriptor = os.open(self.path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0))
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > _MAX_STORE_BYTES:
                raise IntegrationConfigError("unsafe_store_file", "Integration configuration changed or is unsafe.")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                encoded = handle.read(_MAX_STORE_BYTES + 1)
            if len(encoded) > _MAX_STORE_BYTES:
                raise IntegrationConfigError("store_too_large", "Integration configuration exceeds 1 MiB.")
            raw = json.loads(encoded.decode("utf-8"), object_pairs_hook=_reject_duplicate_keys, parse_constant=_reject_constant)
        except IntegrationConfigError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
            raise IntegrationConfigError("store_corrupt", "Integration configuration JSON is invalid.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        if (
            not isinstance(raw, dict)
            or set(raw) != {"schema_version", "instances", "global_selections", "chat_overrides"}
            or type(raw.get("schema_version")) is not int
            or raw["schema_version"] != _SCHEMA_VERSION
            or not all(isinstance(raw.get(key), list) for key in ("instances", "global_selections", "chat_overrides"))
        ):
            raise IntegrationConfigError("unsupported_schema", "Integration configuration has an unsupported schema.")
        if len(raw["instances"]) > _MAX_INSTANCES:
            raise IntegrationConfigError("too_many_instances", "Integration instance limit exceeded.")
        instance_refs: set[IntegrationInstanceRef] = set()
        for item in raw["instances"]:
            record = self._instance_record(item)
            if record.instance.ref in instance_refs:
                raise IntegrationConfigError("duplicate_instance", "Integration configuration contains duplicate instance references.")
            instance_refs.add(record.instance.ref)
        for collection, is_chat in ((raw["global_selections"], False), (raw["chat_overrides"], True)):
            seen: set[tuple[Any, ...]] = set()
            for item in collection:
                expected = {
                    "tool_plugin_id", "tool_component_id", "integration_plugin_id",
                    "integration_component_id", "instance",
                }
                if is_chat:
                    expected.add("chat_id")
                if not isinstance(item, dict) or set(item) != expected:
                    raise IntegrationConfigError("invalid_selection", "Stored Integration selection has invalid fields.")
                tool_ref = _component_ref(item["tool_plugin_id"], item["tool_component_id"])
                integration_ref = _component_ref(item["integration_plugin_id"], item["integration_component_id"])
                selected_ref = _instance_ref(item["instance"])
                if selected_ref.component != integration_ref:
                    raise IntegrationConfigError("invalid_selection", "Stored selection references a different Integration component.")
                identity: tuple[Any, ...] = (tool_ref, integration_ref)
                if is_chat:
                    chat_id = item["chat_id"]
                    if (
                        not isinstance(chat_id, str) or not chat_id.strip()
                        or len(chat_id) > _MAX_CHAT_ID or any(ord(char) < 32 for char in chat_id)
                    ):
                        raise IntegrationConfigError("invalid_chat_id", "Stored chat identifier is invalid.")
                    identity += (chat_id,)
                if identity in seen:
                    raise IntegrationConfigError("duplicate_selection", "Integration configuration contains duplicate selections.")
                seen.add(identity)
        return raw

    def _write(self, data: dict[str, Any]) -> None:
        self._ensure_parent(create=True)
        encoded = (json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        if len(encoded) > _MAX_STORE_BYTES:
            raise IntegrationConfigError("store_too_large", "Integration configuration exceeds 1 MiB.")
        descriptor = -1
        temporary: str | None = None
        try:
            descriptor, temporary = tempfile.mkstemp(prefix=".integrations.", suffix=".tmp", dir=self.path.parent)
            if hasattr(os, "fchmod"):
                os.fchmod(descriptor, 0o600)
            with os.fdopen(descriptor, "wb") as handle:
                descriptor = -1
                handle.write(encoded)
                handle.flush()
                os.fsync(handle.fileno())
            try:
                existing = self.path.lstat()
            except FileNotFoundError:
                existing = None
            if existing is not None and (stat.S_ISLNK(existing.st_mode) or not stat.S_ISREG(existing.st_mode)):
                raise IntegrationConfigError("unsafe_store_file", "Integration configuration target is unsafe.")
            os.replace(temporary, self.path)
            temporary = None
            if os.name == "posix":
                try:
                    directory_fd = os.open(self.path.parent, os.O_RDONLY | getattr(os, "O_DIRECTORY", 0))
                    try:
                        os.fsync(directory_fd)
                    finally:
                        os.close(directory_fd)
                except OSError:
                    pass
        except IntegrationConfigError:
            raise
        except OSError as exc:
            raise IntegrationConfigError("store_write_failed", "Integration configuration could not be written atomically.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    @staticmethod
    def _instance_record(raw: Any) -> StoredIntegrationInstance:
        if not isinstance(raw, dict) or set(raw) != {
            "ref", "integration_type", "enabled", "config"
        }:
            raise IntegrationConfigError("invalid_instance", "Stored Integration instance has invalid fields.")
        ref = _instance_ref(raw["ref"])
        integration_type = raw["integration_type"]
        enabled = raw["enabled"]
        if not isinstance(integration_type, str) or not integration_type.strip() or type(enabled) is not bool:
            raise IntegrationConfigError("invalid_instance", "Stored Integration instance metadata is invalid.")
        config = _validate_config(raw["config"])
        return StoredIntegrationInstance(IntegrationInstance(ref, integration_type, enabled), config)

    def list_instances(self, catalog: ComponentCatalog) -> tuple[StoredIntegrationInstance, ...]:
        with self._lock:
            data = self._read()
            records = [self._instance_record(item) for item in data["instances"]]
            if len(records) > _MAX_INSTANCES:
                raise IntegrationConfigError("too_many_instances", "Integration instance limit exceeded.")
            try:
                from .integrations import validate_integration_instances
                validate_integration_instances(catalog, [record.instance for record in records])
            except IntegrationError as exc:
                raise IntegrationConfigError("instance_catalog_mismatch", str(exc)) from exc
            checked: list[StoredIntegrationInstance] = []
            for record in records:
                resolution = catalog.get(record.instance.ref.component)
                schema = resolution.component.config_schema if resolution is not None else None
                if schema is None:
                    checked.append(record)
                    continue
                try:
                    validate_integration_config(schema, record.config)
                except ConfigSchemaError as exc:
                    checked.append(StoredIntegrationInstance(record.instance, record.config, False, tuple(exc.issues)))
                else:
                    checked.append(record)
            return tuple(sorted(checked, key=lambda item: item.instance.ref))

    def put_instance(
        self,
        catalog: ComponentCatalog,
        ref: IntegrationInstanceRef,
        integration_type: str,
        *,
        config: dict[str, Any] | None = None,
        enabled: bool = True,
    ) -> StoredIntegrationInstance:
        instance = IntegrationInstance(ref, integration_type, enabled)
        config_value = _validate_config({} if config is None else config)
        try:
            from .integrations import validate_integration_instances
            validate_integration_instances(catalog, [instance])
        except IntegrationError as exc:
            raise IntegrationConfigError("instance_catalog_mismatch", str(exc)) from exc
        resolution = catalog.get(ref.component)
        config_schema = resolution.component.config_schema if resolution is not None else None
        if config_schema is not None:
            try:
                config_value = apply_integration_config_defaults(config_schema, config_value)
                config_value = _validate_config(config_value)
                validate_integration_config(config_schema, config_value)
            except ConfigSchemaError as exc:
                raise IntegrationConfigError("config_schema_invalid", str(exc)) from exc
        with self._lock:
            data = self._read()
            records = {self._instance_record(item).instance.ref: self._instance_record(item) for item in data["instances"]}
            if ref not in records and len(records) >= _MAX_INSTANCES:
                raise IntegrationConfigError("too_many_instances", "Integration instance limit exceeded.")
            record = StoredIntegrationInstance(instance, config_value)
            records[ref] = record
            data["instances"] = [
                {"ref": _ref_data(item.instance.ref), "integration_type": item.instance.integration_type,
                 "enabled": item.instance.enabled, "config": item.config}
                for item in sorted(records.values(), key=lambda item: item.instance.ref)
            ]
            self._write(data)
            self.usage_tracker.allow_instance(ref)
            return record

    def remove_instance(self, ref: IntegrationInstanceRef) -> bool:
        def remove() -> bool:
            with self._lock:
                data = self._read()
                existing = [self._instance_record(item) for item in data["instances"]]
                kept = [item for item in existing if item.instance.ref != ref]
                if len(kept) == len(existing):
                    return False
                data["instances"] = [
                    {"ref": _ref_data(item.instance.ref), "integration_type": item.instance.integration_type,
                     "enabled": item.instance.enabled, "config": item.config}
                    for item in kept
                ]
                data["global_selections"] = [
                    item for item in data["global_selections"] if _instance_ref(item["instance"]) != ref
                ]
                data["chat_overrides"] = [
                    item for item in data["chat_overrides"] if _instance_ref(item["instance"]) != ref
                ]
                self._write(data)
                return True

        # The usage lock remains held throughout the store transaction, so an
        # operation cannot acquire a lease between the in-use check and removal.
        return self.usage_tracker.run_if_unused(ref, remove)

    @staticmethod
    def _selection_key(tool: ComponentRef, integration: ComponentRef) -> dict[str, str]:
        return {
            "tool_plugin_id": tool.plugin_id, "tool_component_id": tool.component_id,
            "integration_plugin_id": integration.plugin_id, "integration_component_id": integration.component_id,
        }

    @staticmethod
    def _read_selection(raw: Any) -> tuple[ComponentRef, ComponentRef, IntegrationInstanceRef]:
        if not isinstance(raw, dict):
            raise IntegrationConfigError("invalid_selection", "Stored Integration selection is invalid.")
        tool = _component_ref(raw.get("tool_plugin_id"), raw.get("tool_component_id"))
        integration = _component_ref(raw.get("integration_plugin_id"), raw.get("integration_component_id"))
        instance = _instance_ref(raw.get("instance"))
        return tool, integration, instance

    def set_selection(
        self,
        catalog: ComponentCatalog,
        *,
        tool: ComponentRef,
        integration: ComponentRef,
        instance: IntegrationInstanceRef,
        chat_id: str | None = None,
    ) -> None:
        if chat_id is not None and (
            not isinstance(chat_id, str) or not chat_id.strip() or len(chat_id) > _MAX_CHAT_ID
            or any(ord(char) < 32 for char in chat_id)
        ):
            raise IntegrationConfigError("invalid_chat_id", "Chat identifier is invalid.")
        with self._lock:
            data = self._read()
            records = [self._instance_record(item) for item in data["instances"]]
            selected_record = next((item for item in records if item.instance.ref == instance), None)
            resolution = catalog.get(integration)
            schema = resolution.component.config_schema if resolution is not None else None
            if selected_record is not None and schema is not None:
                try:
                    validate_integration_config(schema, selected_record.config)
                except ConfigSchemaError as exc:
                    raise IntegrationConfigError("config_schema_invalid", str(exc)) from exc
            stored = [item.instance for item in records]
            try:
                resolved = resolve_integration_selection(
                    catalog, stored, tool=tool, integration=integration,
                    chat_override=instance if chat_id is not None else None,
                    global_selection=instance if chat_id is None else None,
                )
            except IntegrationError as exc:
                raise IntegrationConfigError("invalid_selection", str(exc)) from exc
            if resolved.status != "selected":
                raise IntegrationConfigError("invalid_selection", "Selected Integration instance is not available for this Tool.")
            key = self._selection_key(tool, integration)
            target = data["chat_overrides"] if chat_id is not None else data["global_selections"]
            replacement = {**key, "instance": _ref_data(instance)}
            if chat_id is not None:
                replacement["chat_id"] = chat_id
            updated = []
            found = False
            for item in target:
                same = all(item.get(field) == value for field, value in key.items())
                if chat_id is not None:
                    same = same and item.get("chat_id") == chat_id
                if same:
                    if not found:
                        updated.append(replacement)
                        found = True
                else:
                    updated.append(item)
            if not found:
                updated.append(replacement)
            if chat_id is not None:
                data["chat_overrides"] = updated
            else:
                data["global_selections"] = updated
            self._write(data)

    def clear_selection(
        self, *, tool: ComponentRef, integration: ComponentRef, chat_id: str | None = None
    ) -> bool:
        with self._lock:
            data = self._read()
            key = self._selection_key(tool, integration)
            target_key = "chat_overrides" if chat_id is not None else "global_selections"
            kept = []
            removed = False
            for item in data[target_key]:
                same = all(item.get(field) == value for field, value in key.items())
                if chat_id is not None:
                    same = same and item.get("chat_id") == chat_id
                if same:
                    removed = True
                else:
                    kept.append(item)
            if removed:
                data[target_key] = kept
                self._write(data)
            return removed

    def resolve_selection(
        self,
        catalog: ComponentCatalog,
        *,
        tool: ComponentRef,
        integration: ComponentRef,
        chat_id: str | None = None,
    ):
        with self._lock:
            data = self._read()
            stored = [self._instance_record(item).instance for item in data["instances"]]
            key = self._selection_key(tool, integration)
            global_ref = None
            chat_ref = None
            for item in data["global_selections"]:
                if all(item.get(field) == value for field, value in key.items()):
                    global_ref = _instance_ref(item.get("instance"))
                    break
            if chat_id is not None:
                for item in data["chat_overrides"]:
                    if all(item.get(field) == value for field, value in key.items()) and item.get("chat_id") == chat_id:
                        chat_ref = _instance_ref(item.get("instance"))
                        break
            try:
                result = resolve_integration_selection(
                    catalog, stored, tool=tool, integration=integration,
                    global_selection=global_ref, chat_override=chat_ref,
                )
            except IntegrationError as exc:
                raise IntegrationConfigError("selection_resolution_failed", str(exc)) from exc
            if result.selected is not None:
                selected_record = next(
                    (self._instance_record(item) for item in data["instances"]
                     if _instance_ref(item["ref"]) == result.selected),
                    None,
                )
                resolution = catalog.get(result.selected.component)
                schema = resolution.component.config_schema if resolution is not None else None
                if selected_record is not None and schema is not None:
                    try:
                        validate_integration_config(schema, selected_record.config)
                    except ConfigSchemaError:
                        return IntegrationSelection(
                            tool, integration, "unavailable",
                            candidates=result.candidates, source=result.source,
                            error="configuration_invalid",
                        )
            return result


__all__ = [
    "IntegrationConfigError",
    "IntegrationConfigStore",
    "StoredIntegrationInstance",
    "default_integration_config_path",
]
