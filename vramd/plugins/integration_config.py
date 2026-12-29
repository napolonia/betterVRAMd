"""Persistent, non-secret Integration instance configuration.

This store persists Integration instance metadata/configuration and global/chat
selection references. Secret values are not accepted here; credentials remain
in the native PluginCredentialStore. No service connections or plugin code are
started by this module.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
from typing import Any, Callable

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


_SCHEMA_VERSION = 2
_MAX_STORE_BYTES = 1024 * 1024
_MAX_INSTANCES = 256
_MAX_CHAT_CONFIG_OVERLAYS = 4096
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
    config_schema_fingerprint: str | None = None
    config_needs_migration: bool = False
    credential_bindings: tuple[tuple[str, str], ...] = ()


@dataclass(slots=True)
class ResolvedIntegrationCredentials:
    """Short-lived secret bundle; repr and string conversion never expose values."""

    _values: dict[str, bytearray] = field(repr=False)
    instance_ref: IntegrationInstanceRef | None = field(default=None, repr=False)
    _closed: bool = field(default=False, init=False, repr=False)
    _on_close: Callable[[], None] | None = field(default=None, repr=False)

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._values))

    def get(self, name: str) -> memoryview:
        if self._closed:
            raise IntegrationConfigError("credentials_closed", "Resolved credentials are no longer available.")
        try:
            return memoryview(self._values[name]).toreadonly()
        except KeyError:
            raise IntegrationConfigError("credential_binding_not_found", "Credential binding was not found.") from None

    def close(self) -> None:
        for value in self._values.values():
            value[:] = bytes(len(value))
        self._values.clear()
        self._closed = True
        if self._on_close is not None:
            callback, self._on_close = self._on_close, None
            callback()

    def __enter__(self) -> "ResolvedIntegrationCredentials":
        if self._closed:
            raise IntegrationConfigError("credentials_closed", "Resolved credentials are no longer available.")
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def __repr__(self) -> str:
        return f"ResolvedIntegrationCredentials(names={self.names!r}, values=<redacted>)"


_CREDENTIAL_NAME = re.compile(r"^[a-z][a-z0-9._-]{0,63}$")
_CREDENTIAL_REFERENCE = re.compile(r"^bvr1_[A-Za-z0-9_-]{32}$")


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
        return {"schema_version": _SCHEMA_VERSION, "instances": [], "global_selections": [], "chat_overrides": [], "chat_config_overlays": []}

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
        legacy_keys = {"schema_version", "instances", "global_selections", "chat_overrides"}
        current_keys = legacy_keys | {"chat_config_overlays"}
        if not isinstance(raw, dict) or type(raw.get("schema_version")) is not int:
            raise IntegrationConfigError("unsupported_schema", "Integration configuration has an unsupported schema.")
        if raw["schema_version"] == 1 and set(raw) == legacy_keys:
            # Read legacy stores without rewriting them. The next ordinary
            # successful mutation persists the v2 shape atomically.
            raw = {**raw, "schema_version": _SCHEMA_VERSION, "chat_config_overlays": []}
        elif raw["schema_version"] != _SCHEMA_VERSION or set(raw) != current_keys:
            raise IntegrationConfigError("unsupported_schema", "Integration configuration has an unsupported schema.")
        if not all(isinstance(raw.get(key), list) for key in ("instances", "global_selections", "chat_overrides", "chat_config_overlays")):
            raise IntegrationConfigError("unsupported_schema", "Integration configuration has an unsupported schema.")
        if len(raw["instances"]) > _MAX_INSTANCES:
            raise IntegrationConfigError("too_many_instances", "Integration instance limit exceeded.")
        instance_refs: set[IntegrationInstanceRef] = set()
        for item in raw["instances"]:
            record = self._instance_record(item)
            if record.instance.ref in instance_refs:
                raise IntegrationConfigError("duplicate_instance", "Integration configuration contains duplicate instance references.")
            instance_refs.add(record.instance.ref)
        if len(raw["chat_config_overlays"]) > _MAX_CHAT_CONFIG_OVERLAYS:
            raise IntegrationConfigError("too_many_config_overlays", "Integration chat configuration overlay limit exceeded.")
        overlay_keys: set[tuple[str, IntegrationInstanceRef]] = set()
        for item in raw["chat_config_overlays"]:
            if not isinstance(item, dict) or set(item) != {"chat_id", "instance", "config"}:
                raise IntegrationConfigError("invalid_config_overlay", "Stored Integration configuration overlay has invalid fields.")
            chat_id = item["chat_id"]
            if (
                not isinstance(chat_id, str) or not chat_id.strip()
                or len(chat_id) > _MAX_CHAT_ID or any(ord(char) < 32 for char in chat_id)
            ):
                raise IntegrationConfigError("invalid_chat_id", "Stored chat identifier is invalid.")
            ref = _instance_ref(item["instance"])
            _validate_config(item["config"])
            identity = (chat_id, ref)
            if identity in overlay_keys:
                raise IntegrationConfigError("duplicate_config_overlay", "Integration configuration contains duplicate chat overlays.")
            overlay_keys.add(identity)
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
        allowed = {"ref", "integration_type", "enabled", "config", "config_schema_fingerprint", "credential_bindings"}
        required = {"ref", "integration_type", "enabled", "config"}
        if not isinstance(raw, dict) or not required.issubset(raw) or not set(raw).issubset(allowed):
            raise IntegrationConfigError("invalid_instance", "Stored Integration instance has invalid fields.")
        ref = _instance_ref(raw["ref"])
        integration_type = raw["integration_type"]
        enabled = raw["enabled"]
        if not isinstance(integration_type, str) or not integration_type.strip() or type(enabled) is not bool:
            raise IntegrationConfigError("invalid_instance", "Stored Integration instance metadata is invalid.")
        config = _validate_config(raw["config"])
        fingerprint = raw.get("config_schema_fingerprint")
        if fingerprint is not None and (
            not isinstance(fingerprint, str) or not re.fullmatch(r"[0-9a-f]{64}", fingerprint)
        ):
            raise IntegrationConfigError("invalid_instance", "Stored Integration schema fingerprint is invalid.")
        raw_bindings = raw.get("credential_bindings", {})
        if not isinstance(raw_bindings, dict) or len(raw_bindings) > 64:
            raise IntegrationConfigError("invalid_credential_bindings", "Stored credential bindings are invalid.")
        bindings: list[tuple[str, str]] = []
        for name, reference in raw_bindings.items():
            if not isinstance(name, str) or not _CREDENTIAL_NAME.fullmatch(name):
                raise IntegrationConfigError("invalid_credential_bindings", "Stored credential binding name is invalid.")
            if not isinstance(reference, str) or not _CREDENTIAL_REFERENCE.fullmatch(reference):
                raise IntegrationConfigError("invalid_credential_bindings", "Stored credential reference is invalid.")
            bindings.append((name, reference))
        return StoredIntegrationInstance(
            IntegrationInstance(ref, integration_type, enabled), config,
            config_schema_fingerprint=fingerprint,
            credential_bindings=tuple(sorted(bindings)),
        )

    @staticmethod
    def _schema_fingerprint(schema: dict[str, Any] | None) -> str | None:
        if schema is None:
            return None
        canonical = json.dumps(
            schema, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    @staticmethod
    def _instance_data(record: StoredIntegrationInstance) -> dict[str, Any]:
        result = {
            "ref": _ref_data(record.instance.ref),
            "integration_type": record.instance.integration_type,
            "enabled": record.instance.enabled,
            "config": record.config,
        }
        if record.config_schema_fingerprint is not None:
            result["config_schema_fingerprint"] = record.config_schema_fingerprint
        if record.credential_bindings:
            result["credential_bindings"] = dict(record.credential_bindings)
        return result

    @classmethod
    def _check_record_schema(cls, record: StoredIntegrationInstance, schema: dict[str, Any] | None) -> StoredIntegrationInstance:
        current = cls._schema_fingerprint(schema)
        if current != record.config_schema_fingerprint:
            issue = ConfigSchemaIssue("$", "configuration schema version changed; explicit migration is required")
            return StoredIntegrationInstance(record.instance, record.config, False, (issue,), record.config_schema_fingerprint, True, record.credential_bindings)
        if schema is None:
            return record
        try:
            validate_integration_config(schema, record.config)
        except ConfigSchemaError as exc:
            return StoredIntegrationInstance(record.instance, record.config, False, tuple(exc.issues), record.config_schema_fingerprint, False, record.credential_bindings)
        return record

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
                checked.append(self._check_record_schema(record, schema))
            return tuple(sorted(checked, key=lambda item: item.instance.ref))

    def list_instances_for_component(
        self, catalog: ComponentCatalog, component: ComponentRef, *,
        require_ready: bool = True,
    ) -> tuple[StoredIntegrationInstance, ...]:
        """List only one Integration component's instances.

        An unavailable unrelated Integration must not prevent a healthy
        component from resolving or invoking its own instances.
        """
        if not isinstance(component, ComponentRef):
            raise IntegrationConfigError("invalid_component_ref", "Integration component reference is invalid.")
        with self._lock:
            data = self._read()
            records = [
                self._instance_record(item) for item in data["instances"]
                if _instance_ref(item["ref"]).component == component
            ]
            try:
                from .integrations import validate_integration_instances
                validate_integration_instances(
                    catalog, [record.instance for record in records],
                    require_ready=require_ready,
                )
            except IntegrationError as exc:
                raise IntegrationConfigError("instance_catalog_mismatch", str(exc)) from exc
            checked: list[StoredIntegrationInstance] = []
            resolution = catalog.get(component)
            schema = resolution.component.config_schema if resolution is not None else None
            for record in records:
                checked.append(self._check_record_schema(record, schema))
            return tuple(sorted(checked, key=lambda item: item.instance.ref))

    @contextmanager
    def lease_instance(self, catalog: ComponentCatalog, ref: IntegrationInstanceRef):
        """Hold an active-use lease after revalidating the persisted instance."""
        if not isinstance(ref, IntegrationInstanceRef):
            raise IntegrationConfigError("invalid_instance_ref", "Integration instance reference is invalid.")
        self.usage_tracker.acquire(ref)
        try:
            with self._lock:
                data = self._read()
                raw = next(
                    (item for item in data["instances"] if _instance_ref(item["ref"]) == ref),
                    None,
                )
                if raw is None:
                    raise IntegrationConfigError("instance_not_found", "Integration instance does not exist.")
                record = self._instance_record(raw)
                try:
                    from .integrations import validate_integration_instances
                    validate_integration_instances(catalog, [record.instance])
                except IntegrationError as exc:
                    raise IntegrationConfigError("instance_catalog_mismatch", str(exc)) from exc
                resolution = catalog.get(ref.component)
                schema = resolution.component.config_schema if resolution is not None else None
                record = self._check_record_schema(record, schema)
                if not record.instance.enabled:
                    raise IntegrationConfigError("integration_disabled", "Integration instance is disabled.")
                if not record.config_valid:
                    code = "configuration_migration_required" if record.config_needs_migration else "configuration_invalid"
                    raise IntegrationConfigError(code, "Integration configuration must be valid before use.")
            yield record
        finally:
            self.usage_tracker.release(ref)

    def put_instance(
        self,
        catalog: ComponentCatalog,
        ref: IntegrationInstanceRef,
        integration_type: str,
        *,
        config: dict[str, Any] | None = None,
        enabled: bool = True,
        max_instances_for_component: int | None = None,
        require_ready: bool = True,
    ) -> StoredIntegrationInstance:
        if max_instances_for_component is not None and (
            isinstance(max_instances_for_component, bool)
            or not isinstance(max_instances_for_component, int)
            or max_instances_for_component < 1
        ):
            raise IntegrationConfigError(
                "invalid_instance_limit",
                "Integration instance limit must be a positive integer.",
            )
        instance = IntegrationInstance(ref, integration_type, enabled)
        config_value = _validate_config({} if config is None else config)
        try:
            from .integrations import validate_integration_instances
            validate_integration_instances(catalog, [instance], require_ready=require_ready)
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
        def persist() -> StoredIntegrationInstance:
            with self._lock:
                data = self._read()
                records = {
                    self._instance_record(item).instance.ref: self._instance_record(item)
                    for item in data["instances"]
                }
                if ref not in records and len(records) >= _MAX_INSTANCES:
                    raise IntegrationConfigError("too_many_instances", "Integration instance limit exceeded.")
                if ref not in records and max_instances_for_component is not None:
                    component_count = sum(
                        1 for existing_ref in records
                        if existing_ref.component == ref.component
                    )
                    if component_count >= max_instances_for_component:
                        raise IntegrationConfigError(
                            "integration_instance_cardinality_exceeded",
                            "Integration component has reached its declared instance cardinality.",
                        )
                previous = records.get(ref)
                record = StoredIntegrationInstance(
                    instance, config_value,
                    config_schema_fingerprint=self._schema_fingerprint(config_schema),
                    credential_bindings=previous.credential_bindings if previous is not None else (),
                )
                records[ref] = record
                data["instances"] = [
                    self._instance_data(item)
                    for item in sorted(records.values(), key=lambda item: item.instance.ref)
                ]
                self._write(data)
                return record

        # Use the same tracker -> store lock order as removal and operation
        # leases. Reconfiguration cannot race an active operation or removal.
        return self.usage_tracker.run_if_unused(
            ref, persist, restore_on_success=True
        )

    def migrate_instance(
        self,
        catalog: ComponentCatalog,
        ref: IntegrationInstanceRef,
        *,
        config: dict[str, Any] | None = None,
    ) -> StoredIntegrationInstance:
        """Explicitly migrate one unused instance to the catalog's current schema."""
        resolution = catalog.get(ref.component)
        if resolution is None or resolution.component.component_type != "integration":
            raise IntegrationConfigError("instance_catalog_mismatch", "Integration component is unavailable.")
        schema = resolution.component.config_schema
        try:
            from .integrations import validate_integration_instances
            validate_integration_instances(
                catalog,
                [IntegrationInstance(ref, resolution.component.integration_type or "", True)],
            )
        except IntegrationError as exc:
            raise IntegrationConfigError("instance_catalog_mismatch", str(exc)) from exc

        def migrate() -> StoredIntegrationInstance:
            with self._lock:
                data = self._read()
                raw_record = next(
                    (item for item in data["instances"] if _instance_ref(item["ref"]) == ref),
                    None,
                )
                if raw_record is None:
                    raise IntegrationConfigError("instance_not_found", "Integration instance does not exist.")
                existing = self._instance_record(raw_record)
                candidate = _validate_config(existing.config if config is None else config)
                if schema is not None:
                    try:
                        candidate = apply_integration_config_defaults(schema, candidate)
                        candidate = _validate_config(candidate)
                        validate_integration_config(schema, candidate)
                    except ConfigSchemaError as exc:
                        raise IntegrationConfigError("config_schema_invalid", str(exc)) from exc
                migrated = StoredIntegrationInstance(
                    existing.instance, candidate,
                    config_schema_fingerprint=self._schema_fingerprint(schema),
                    credential_bindings=existing.credential_bindings,
                )
                data["instances"] = [
                    self._instance_data(migrated) if _instance_ref(item["ref"]) == ref else item
                    for item in data["instances"]
                ]
                self._write(data)
                return migrated

        # Do not replace configuration while an operation holds this instance.
        return self.usage_tracker.run_if_unused(ref, migrate)

    def bind_credential(
        self, ref: IntegrationInstanceRef, name: str, credential_reference: str,
        credential_store: Any,
    ) -> StoredIntegrationInstance:
        """Bind an opaque plugin-owned credential reference to an Integration name."""
        if not isinstance(name, str) or not _CREDENTIAL_NAME.fullmatch(name):
            raise IntegrationConfigError("invalid_credential_name", "Credential binding name is invalid.")
        if not isinstance(credential_reference, str) or not _CREDENTIAL_REFERENCE.fullmatch(credential_reference):
            raise IntegrationConfigError("invalid_credential_reference", "Credential reference is invalid.")
        try:
            # This both verifies existence and enforces the Integration plugin's
            # ownership namespace in PluginCredentialStore.
            credential_store.retrieve_secret(ref.component.plugin_id, credential_reference)
        except Exception:
            raise IntegrationConfigError("credential_reference_unavailable", "Credential reference is unavailable to this Integration plugin.") from None
        with self._lock:
            data = self._read()
            records = [self._instance_record(item) for item in data["instances"]]
            current = next((item for item in records if item.instance.ref == ref), None)
            if current is None:
                raise IntegrationConfigError("instance_not_found", "Integration instance does not exist.")
            # Credential references are plugin-scoped. An Integration can only
            # consume credentials owned by the plugin that declares it.
            updated_bindings = dict(current.credential_bindings)
            if name not in updated_bindings and len(updated_bindings) >= 64:
                raise IntegrationConfigError("too_many_credential_bindings", "Integration credential binding limit exceeded.")
            updated_bindings[name] = credential_reference
            updated = StoredIntegrationInstance(
                current.instance, current.config,
                config_valid=current.config_valid,
                config_issues=current.config_issues,
                config_schema_fingerprint=current.config_schema_fingerprint,
                config_needs_migration=current.config_needs_migration,
                credential_bindings=tuple(sorted(updated_bindings.items())),
            )
            data["instances"] = [
                self._instance_data(updated if item.instance.ref == ref else item)
                for item in records
            ]
            self._write(data)
            return updated

    def unbind_credential(self, ref: IntegrationInstanceRef, name: str) -> bool:
        if not isinstance(name, str) or not _CREDENTIAL_NAME.fullmatch(name):
            raise IntegrationConfigError("invalid_credential_name", "Credential binding name is invalid.")
        with self._lock:
            data = self._read()
            records = [self._instance_record(item) for item in data["instances"]]
            current = next((item for item in records if item.instance.ref == ref), None)
            if current is None:
                raise IntegrationConfigError("instance_not_found", "Integration instance does not exist.")
            bindings = dict(current.credential_bindings)
            if name not in bindings:
                return False
            del bindings[name]
            updated = StoredIntegrationInstance(
                current.instance, current.config,
                config_schema_fingerprint=current.config_schema_fingerprint,
                credential_bindings=tuple(sorted(bindings.items())),
            )
            data["instances"] = [
                self._instance_data(updated if item.instance.ref == ref else item)
                for item in records
            ]
            self._write(data)
            return True

    def resolve_credentials(
        self, catalog: ComponentCatalog, ref: IntegrationInstanceRef, credential_store: Any
    ) -> ResolvedIntegrationCredentials:
        """Resolve bindings for trusted runtime use; returned bundle holds an active-use lease."""
        self.usage_tracker.acquire(ref)
        values: dict[str, bytearray] = {}
        try:
            with self._lock:
                data = self._read()
                raw = next((item for item in data["instances"] if _instance_ref(item["ref"]) == ref), None)
                if raw is None:
                    raise IntegrationConfigError("instance_not_found", "Integration instance does not exist.")
                record = self._instance_record(raw)
                resolution = catalog.get(ref.component)
                if resolution is None or resolution.component.component_type != "integration":
                    raise IntegrationConfigError("instance_catalog_mismatch", "Integration component is unavailable.")
                checked = self._check_record_schema(record, resolution.component.config_schema)
                if not checked.config_valid:
                    code = "configuration_migration_required" if checked.config_needs_migration else "configuration_invalid"
                    raise IntegrationConfigError(code, "Integration configuration must be valid before credentials can be resolved.")
                if not record.instance.enabled:
                    raise IntegrationConfigError("integration_disabled", "Integration instance is disabled.")
                bindings = record.credential_bindings
            for name, reference in bindings:
                secret = credential_store.retrieve_secret(ref.component.plugin_id, reference)
                values[name] = bytearray(secret)
            return ResolvedIntegrationCredentials(values, instance_ref=ref, _on_close=lambda: self.usage_tracker.release(ref))
        except Exception as exc:
            for value in values.values():
                value[:] = bytes(len(value))
            values.clear()
            self.usage_tracker.release(ref)
            if isinstance(exc, IntegrationConfigError):
                raise
            # Credential-store exceptions are sanitized at their own boundary;
            # do not propagate backend details into logs or API responses.
            raise IntegrationConfigError("credential_resolution_failed", "One or more Integration credentials could not be resolved.") from None

    def remove_instance(self, ref: IntegrationInstanceRef) -> bool:
        def remove() -> bool:
            with self._lock:
                data = self._read()
                existing = [self._instance_record(item) for item in data["instances"]]
                kept = [item for item in existing if item.instance.ref != ref]
                if len(kept) == len(existing):
                    return False
                data["instances"] = [self._instance_data(item) for item in kept]
                data["global_selections"] = [
                    item for item in data["global_selections"] if _instance_ref(item["instance"]) != ref
                ]
                data["chat_overrides"] = [
                    item for item in data["chat_overrides"] if _instance_ref(item["instance"]) != ref
                ]
                data["chat_config_overlays"] = [
                    item for item in data["chat_config_overlays"] if _instance_ref(item["instance"]) != ref
                ]
                self._write(data)
                return True

        # The usage lock remains held throughout the store transaction, so an
        # operation cannot acquire a lease between the in-use check and removal.
        return self.usage_tracker.run_if_unused(ref, remove)

    @staticmethod
    def _merge_config_overlay(base: dict[str, Any], overlay: dict[str, Any]) -> dict[str, Any]:
        """Recursively merge object values; arrays and scalars replace as a unit."""
        merged = dict(base)
        for key, value in overlay.items():
            previous = merged.get(key)
            if isinstance(previous, dict) and isinstance(value, dict):
                merged[key] = IntegrationConfigStore._merge_config_overlay(previous, value)
            else:
                merged[key] = value
        return merged

    @staticmethod
    def effective_config_fingerprint(config: dict[str, Any]) -> str:
        """Return a stable identity for non-secret effective configuration."""
        validated = _validate_config(config)
        canonical = json.dumps(
            validated, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
        ).encode("utf-8")
        return hashlib.sha256(canonical).hexdigest()

    def put_chat_config_overlay(
        self, catalog: ComponentCatalog, ref: IntegrationInstanceRef, *,
        chat_id: str, overlay: dict[str, Any],
    ) -> dict[str, Any]:
        """Replace one chat's sparse overlay for an Integration instance."""
        if (
            not isinstance(chat_id, str) or not chat_id.strip()
            or len(chat_id) > _MAX_CHAT_ID or any(ord(char) < 32 for char in chat_id)
        ):
            raise IntegrationConfigError("invalid_chat_id", "Chat identifier is invalid.")
        overlay_value = _validate_config(overlay)
        with self._lock:
            data = self._read()
            raw = next((item for item in data["instances"] if _instance_ref(item["ref"]) == ref), None)
            if raw is None:
                raise IntegrationConfigError("instance_not_found", "Integration instance does not exist.")
            record = self._instance_record(raw)
            resolution = catalog.get(ref.component)
            if resolution is None or resolution.component.component_type != "integration":
                raise IntegrationConfigError("instance_catalog_mismatch", "Integration component is unavailable.")
            checked = self._check_record_schema(record, resolution.component.config_schema)
            if not checked.config_valid:
                code = "configuration_migration_required" if checked.config_needs_migration else "configuration_invalid"
                raise IntegrationConfigError(code, "Integration instance configuration must be valid before applying a chat overlay.")
            if not record.instance.enabled:
                raise IntegrationConfigError("integration_disabled", "Integration instance is disabled.")
            effective = self._merge_config_overlay(record.config, overlay_value)
            if resolution.component.config_schema is not None:
                try:
                    validate_integration_config(resolution.component.config_schema, effective)
                except ConfigSchemaError as exc:
                    raise IntegrationConfigError("config_schema_invalid", str(exc)) from exc
            data["chat_config_overlays"] = [
                item for item in data["chat_config_overlays"]
                if not (item["chat_id"] == chat_id and _instance_ref(item["instance"]) == ref)
            ]
            if overlay_value:
                data["chat_config_overlays"].append({
                    "chat_id": chat_id, "instance": _ref_data(ref), "config": overlay_value,
                })
            self._write(data)
            return effective

    def resolve_effective_config(
        self, catalog: ComponentCatalog, ref: IntegrationInstanceRef, *,
        chat_id: str | None = None,
    ) -> dict[str, Any]:
        """Resolve and validate base plus the selected chat/instance overlay."""
        if chat_id is not None and (
            not isinstance(chat_id, str) or not chat_id.strip()
            or len(chat_id) > _MAX_CHAT_ID or any(ord(char) < 32 for char in chat_id)
        ):
            raise IntegrationConfigError("invalid_chat_id", "Chat identifier is invalid.")
        with self._lock:
            data = self._read()
            raw = next((item for item in data["instances"] if _instance_ref(item["ref"]) == ref), None)
            if raw is None:
                raise IntegrationConfigError("instance_not_found", "Integration instance does not exist.")
            record = self._instance_record(raw)
            resolution = catalog.get(ref.component)
            if resolution is None or resolution.component.component_type != "integration":
                raise IntegrationConfigError("instance_catalog_mismatch", "Integration component is unavailable.")
            checked = self._check_record_schema(record, resolution.component.config_schema)
            if not checked.config_valid:
                code = "configuration_migration_required" if checked.config_needs_migration else "configuration_invalid"
                raise IntegrationConfigError(code, "Integration instance configuration must be valid before use.")
            if not record.instance.enabled:
                raise IntegrationConfigError("integration_disabled", "Integration instance is disabled.")
            overlay = {}
            if chat_id is not None:
                stored = next((
                    item["config"] for item in data["chat_config_overlays"]
                    if item["chat_id"] == chat_id and _instance_ref(item["instance"]) == ref
                ), None)
                if stored is not None:
                    overlay = _validate_config(stored)
            effective = self._merge_config_overlay(record.config, overlay)
            if resolution.component.config_schema is not None:
                try:
                    validate_integration_config(resolution.component.config_schema, effective)
                except ConfigSchemaError as exc:
                    raise IntegrationConfigError("config_schema_invalid", str(exc)) from exc
            return effective

    def get_chat_config_overlay(
        self, *, ref: IntegrationInstanceRef, chat_id: str
    ) -> dict[str, Any]:
        """Return a copy of one chat's sparse overlay for an Integration instance."""
        if (
            not isinstance(chat_id, str) or not chat_id.strip()
            or len(chat_id) > _MAX_CHAT_ID or any(ord(char) < 32 for char in chat_id)
        ):
            raise IntegrationConfigError("invalid_chat_id", "Chat identifier is invalid.")
        if not isinstance(ref, IntegrationInstanceRef):
            raise IntegrationConfigError("invalid_instance_ref", "Integration instance reference is invalid.")
        with self._lock:
            data = self._read()
            stored = next((
                item["config"] for item in data["chat_config_overlays"]
                if item["chat_id"] == chat_id and _instance_ref(item["instance"]) == ref
            ), {})
            return _validate_config(stored)

    def clear_chat_config_overlay(
        self, *, ref: IntegrationInstanceRef, chat_id: str
    ) -> bool:
        """Remove the complete sparse overlay for one chat/instance pair."""
        if (
            not isinstance(chat_id, str) or not chat_id.strip()
            or len(chat_id) > _MAX_CHAT_ID or any(ord(char) < 32 for char in chat_id)
        ):
            raise IntegrationConfigError("invalid_chat_id", "Chat identifier is invalid.")
        with self._lock:
            data = self._read()
            kept = [
                item for item in data["chat_config_overlays"]
                if not (item["chat_id"] == chat_id and _instance_ref(item["instance"]) == ref)
            ]
            if len(kept) == len(data["chat_config_overlays"]):
                return False
            data["chat_config_overlays"] = kept
            self._write(data)
            return True

    def clear_chat_config_overlay_path(
        self, *, ref: IntegrationInstanceRef, chat_id: str, path: tuple[str, ...]
    ) -> bool:
        """Remove one object-key override path, restoring inheritance at that path."""
        if (
            not isinstance(chat_id, str) or not chat_id.strip()
            or len(chat_id) > _MAX_CHAT_ID or any(ord(char) < 32 for char in chat_id)
        ):
            raise IntegrationConfigError("invalid_chat_id", "Chat identifier is invalid.")
        if not isinstance(path, tuple) or not path or any(not isinstance(part, str) or not part for part in path):
            raise IntegrationConfigError("invalid_config_path", "Configuration override path is invalid.")
        with self._lock:
            data = self._read()
            for item in data["chat_config_overlays"]:
                if item["chat_id"] != chat_id or _instance_ref(item["instance"]) != ref:
                    continue
                target = item["config"]
                parents: list[tuple[dict[str, Any], str]] = []
                for part in path[:-1]:
                    child = target.get(part)
                    if not isinstance(child, dict):
                        return False
                    parents.append((target, part))
                    target = child
                if path[-1] not in target:
                    return False
                del target[path[-1]]
                for parent, part in reversed(parents):
                    child = parent.get(part)
                    if isinstance(child, dict) and not child:
                        del parent[part]
                if not item["config"]:
                    data["chat_config_overlays"] = [
                        candidate for candidate in data["chat_config_overlays"] if candidate is not item
                    ]
                self._write(data)
                return True
            return False

    def clear_chat_config_overlays(self, chat_id: str) -> int:
        """Remove all configuration overlays owned by a deleted conversation."""
        if (
            not isinstance(chat_id, str) or not chat_id.strip()
            or len(chat_id) > _MAX_CHAT_ID or any(ord(char) < 32 for char in chat_id)
        ):
            raise IntegrationConfigError("invalid_chat_id", "Chat identifier is invalid.")
        with self._lock:
            data = self._read()
            kept = [item for item in data["chat_config_overlays"] if item["chat_id"] != chat_id]
            removed = len(data["chat_config_overlays"]) - len(kept)
            if removed:
                data["chat_config_overlays"] = kept
                self._write(data)
            return removed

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
            if selected_record is not None:
                checked = self._check_record_schema(selected_record, schema)
                if not checked.config_valid:
                    raise IntegrationConfigError("config_schema_invalid", "; ".join(issue.message for issue in checked.config_issues))
            stored = [item.instance for item in records]
            try:
                resolved = resolve_integration_selection(
                    catalog, stored, tool=tool, integration=integration,
                    chat_override=instance if chat_id is not None else None,
                    global_selection=instance if chat_id is None else None,
                )
            except IntegrationError as exc:
                raise IntegrationConfigError("invalid_selection", str(exc)) from exc
            if resolved.status != "selected" and not (
                resolved.status == "blocked"
                and resolved.selected == instance
                and (tool_resolution := catalog.get(tool)) is not None
                and tool_resolution.enabled
                and resolution is not None
                and resolution.enabled
            ):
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
        chat_override: IntegrationInstanceRef | None = None,
    ):
        if chat_override is not None and (
            not isinstance(chat_override, IntegrationInstanceRef)
            or chat_override.component != integration
        ):
            raise IntegrationConfigError(
                "invalid_selection", "Chat Integration selection does not match the declared dependency."
            )
        with self._lock:
            data = self._read()
            stored = [
                self._instance_record(item).instance for item in data["instances"]
                if _instance_ref(item["ref"]).component == integration
            ]
            key = self._selection_key(tool, integration)
            global_ref = None
            chat_ref = chat_override
            for item in data["global_selections"]:
                if all(item.get(field) == value for field, value in key.items()):
                    global_ref = _instance_ref(item.get("instance"))
                    break
            if chat_ref is None and chat_id is not None:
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
                if selected_record is not None:
                    checked = self._check_record_schema(selected_record, schema)
                    if not checked.config_valid:
                        return IntegrationSelection(
                            tool, integration, "unavailable",
                            candidates=result.candidates, source=result.source,
                            error="configuration_migration_required" if checked.config_needs_migration else "configuration_invalid",
                        )
            return result


__all__ = [
    "IntegrationConfigError",
    "IntegrationConfigStore",
    "StoredIntegrationInstance",
    "default_integration_config_path",
]
