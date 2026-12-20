"""Durable metadata and write-ahead journal for shared installations.

This module stores manager-owned identities and relationships only. It does not
resolve providers, provision artifacts, execute package code, or manage runtime
processes. Package, Integration configuration, credential, and process state
remain owned by their existing stores/hosts.
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import re
import stat
import tempfile
import threading
from typing import Any, Mapping, Sequence

from .registry import default_plugin_registry_path

_SCHEMA_VERSION = 1
_MAX_STORE_BYTES = 4 * 1024 * 1024
_MAX_PROVIDERS = 512
_MAX_CONSUMERS = 4096
_MAX_RESOURCES = 1024
_MAX_USER_INTENTS = 1024
_MAX_OPERATIONS = 256
_MAX_PLAN_BYTES = 256 * 1024
_MAX_STEPS = 256
_MAX_JSON_DEPTH = 32

_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_COMPONENT_ID = re.compile(r"^[a-z][a-z0-9._-]{0,63}$")
_REQUIREMENT_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_PROVIDER_ID = re.compile(r"^[a-z][a-z0-9]*(?:-[a-z0-9]+)*(?:\.[a-z][a-z0-9]*(?:-[a-z0-9]+)*)+$")
_VERSION = re.compile(r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-((?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)(?:\.(?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*))?(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$")
_SHA256 = re.compile(r"^[a-f0-9]{64}$")
_ID = re.compile(r"^[a-z][a-z0-9_-]{2,127}$")
_LOCATION_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/-]{0,191}$")
_TIMESTAMP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?\+00:00$")

_PROVIDER_KINDS = frozenset({"integration", "service", "python-runtime"})
_PROVIDER_SCOPES = frozenset({"package", "service-instance", "provider-isolated"})
_COEXISTENCE = frozenset({"singleton", "side-by-side"})
_SOURCE_TYPES = frozenset({
    "package-payload", "python-index", "upstream-release", "source-archive", "application"
})
_VERIFICATION = frozenset({"pending", "verified", "failed", "not_required"})
_PROVIDER_STATES = frozenset({"staged", "installed", "removing", "cleanup_pending"})
_EDGE_STATES = frozenset({"staged", "committed", "pending_removal"})
_RESOURCE_KINDS = frozenset({
    "integration-instance", "service-instance", "python-environment",
    "data-directory", "config-directory"
})
_RETENTION = frozenset({"retain", "remove_with_provider", "user_choice"})
_CLEANUP = frozenset({"none", "pending", "blocked"})
_START_OVERRIDE = frozenset({"automatic", "start", "stop"})
_OPERATION_TYPES = frozenset({
    "install", "update", "remove", "repair", "create_instance",
    "remove_instance", "start", "stop"
})
_PHASES = frozenset({
    "planned", "applying", "compensating", "committed",
    "activation_pending", "cleanup_pending", "complete", "failed", "blocked"
})
_STEP_STATES = frozenset({"intent", "completed", "failed", "compensated"})
_PENDING_KINDS = frozenset({"activation", "cleanup", "verification"})

_TRANSITIONS = {
    "planned": frozenset({"applying", "blocked", "failed"}),
    "applying": frozenset({"applying", "compensating", "blocked", "failed"}),
    "compensating": frozenset({"compensating", "failed", "blocked"}),
    "committed": frozenset({"activation_pending", "cleanup_pending", "complete", "blocked"}),
    "activation_pending": frozenset({"activation_pending", "cleanup_pending", "complete", "blocked"}),
    "cleanup_pending": frozenset({"cleanup_pending", "complete", "blocked"}),
    "complete": frozenset(),
    "failed": frozenset(),
    "blocked": frozenset(),
}


class InstallationManagerStateError(ValueError):
    """The Installation Manager state is invalid or could not be persisted."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def default_installation_manager_state_path() -> Path:
    """Return the manager metadata path beside the existing plugin registry."""
    return default_plugin_registry_path().parent / "installation_manager.json"


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate object key {key!r}")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant {value!r} is not allowed")


def _fail(code: str, message: str) -> None:
    raise InstallationManagerStateError(code, message)


def _require_text(value: Any, field: str, *, maximum: int = 256, allow_empty: bool = False) -> str:
    if not isinstance(value, str) or len(value) > maximum or (not allow_empty and not value.strip()):
        _fail("invalid_record", f"{field} must be a non-empty string of at most {maximum} characters.")
    return value


def _require_choice(value: Any, choices: frozenset[str], field: str) -> str:
    if not isinstance(value, str) or value not in choices:
        _fail("invalid_record", f"{field} has an unsupported value.")
    return value


def _require_id(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _ID.fullmatch(value):
        _fail("invalid_identity", f"{field} is not a valid manager identity.")
    return value


def _require_location_id(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _LOCATION_ID.fullmatch(value):
        _fail("invalid_location_id", f"{field} is not a valid managed location identity.")
    parts = value.split("/")
    if any(part in {"", ".", ".."} for part in parts) or value.startswith("/"):
        _fail("invalid_location_id", f"{field} must be a safe relative identity.")
    return value


def _require_timestamp(value: Any, field: str) -> str:
    if not isinstance(value, str) or not _TIMESTAMP.fullmatch(value):
        _fail("invalid_timestamp", f"{field} must be a UTC ISO-8601 timestamp.")
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError as exc:
        raise InstallationManagerStateError("invalid_timestamp", f"{field} is invalid.") from exc
    if parsed.utcoffset() is None or parsed.utcoffset().total_seconds() != 0:
        _fail("invalid_timestamp", f"{field} must use UTC.")
    return value


def _validate_json_value(value: Any, *, depth: int = 0, reject_secrets: bool = True) -> None:
    if depth > _MAX_JSON_DEPTH:
        _fail("record_too_deep", "Stored JSON data exceeds the maximum nesting depth.")
    if value is None or isinstance(value, (str, bool, int)):
        if isinstance(value, str) and len(value) > _MAX_PLAN_BYTES:
            _fail("record_too_large", "Stored string exceeds the permitted size.")
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            _fail("invalid_json_value", "Non-finite numbers are not allowed.")
        return
    if isinstance(value, list):
        for item in value:
            _validate_json_value(item, depth=depth + 1, reject_secrets=reject_secrets)
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                _fail("invalid_json_value", "Stored object keys must be strings.")
            normalized = key.casefold().replace("-", "_")
            if reject_secrets and (
                any(part in normalized for part in ("password", "passwd", "secret", "api_key", "access_token", "refresh_token"))
                or normalized in {"token", "credentials", "authorization", "client_secret"}
            ):
                _fail("secret_in_state", "Secret values must remain in the native credential store.")
            _validate_json_value(item, depth=depth + 1, reject_secrets=reject_secrets)
        return
    _fail("invalid_json_value", "Stored data must contain only JSON values.")


def _validate_source(raw: Any) -> dict[str, Any]:
    expected = {"source_type", "canonical_source", "artifact", "sha256", "lock_reference"}
    if not isinstance(raw, dict) or set(raw) != expected:
        _fail("invalid_source", "Provider source metadata has missing or unknown fields.")
    source_type = _require_choice(raw["source_type"], _SOURCE_TYPES, "source_type")
    canonical = raw["canonical_source"]
    artifact = raw["artifact"]
    digest = raw["sha256"]
    lock_ref = raw["lock_reference"]
    for field, value in (("canonical_source", canonical), ("artifact", artifact), ("lock_reference", lock_ref)):
        if value is not None:
            _require_text(value, field, maximum=2048)
    if digest is not None and (not isinstance(digest, str) or not _SHA256.fullmatch(digest)):
        _fail("invalid_source", "sha256 must be a lowercase 64-character hexadecimal digest or null.")
    if source_type in {"python-index", "upstream-release", "source-archive"} and (
        canonical is None or artifact is None or digest is None
    ):
        _fail("invalid_source", "Upstream dependency sources require a canonical source, artifact, and SHA-256.")
    return dict(raw)


def _validate_provider(raw: Any) -> dict[str, Any]:
    expected = {
        "installation_id", "provider_id", "provider_version", "kind", "scope",
        "coexistence", "instances", "provisioning", "location_id", "source", "verification_status",
        "lifecycle_state", "created_at", "updated_at"
    }
    if not isinstance(raw, dict) or set(raw) != expected:
        _fail("invalid_provider", "Provider installation has missing or unknown fields.")
    _require_id(raw["installation_id"], "installation_id")
    if not isinstance(raw["provider_id"], str) or len(raw["provider_id"]) > 160 or not _PROVIDER_ID.fullmatch(raw["provider_id"]):
        _fail("invalid_provider", "provider_id is invalid.")
    if not isinstance(raw["provider_version"], str) or len(raw["provider_version"]) > 64 or not _VERSION.fullmatch(raw["provider_version"]):
        _fail("invalid_provider", "provider_version is invalid.")
    kind = _require_choice(raw["kind"], _PROVIDER_KINDS, "kind")
    scope = _require_choice(raw["scope"], _PROVIDER_SCOPES, "scope")
    _require_choice(raw["coexistence"], _COEXISTENCE, "coexistence")
    expected_scope = {"integration": "package", "service": "service-instance", "python-runtime": "provider-isolated"}[kind]
    if scope != expected_scope:
        _fail("invalid_provider", f"{kind} providers must use scope {expected_scope}.")
    instances = raw["instances"]
    if kind in {"integration", "service"}:
        if not isinstance(instances, dict) or set(instances) != {"cardinality", "sharing"}:
            _fail("invalid_provider", "Integration and Service providers require instance cardinality and sharing.")
        _require_choice(instances["cardinality"], frozenset({"single", "multiple"}), "instances.cardinality")
        _require_choice(instances["sharing"], frozenset({"shared", "dedicated"}), "instances.sharing")
    elif instances is not None:
        _fail("invalid_provider", "Python runtime providers cannot declare instance policy.")
    provisioning = raw["provisioning"]
    if not isinstance(provisioning, dict) or not isinstance(provisioning.get("strategy"), str):
        _fail("invalid_provider", "Provider provisioning metadata has missing or unknown fields.")
    strategy = provisioning["strategy"]
    if kind == "service" and strategy == "managed-service-archive":
        if set(provisioning) != {"strategy", "archive"} or not isinstance(provisioning.get("archive"), dict):
            _fail("invalid_provider", "Archive-backed Service provisioning metadata is malformed.")
        archive = provisioning["archive"]
        archive_fields = {"url", "sha256", "revision", "strip_prefix"}
        if frozenset(archive) not in {frozenset(archive_fields), frozenset(archive_fields | {"generated_files"})}:
            _fail("invalid_provider", "Archive-backed Service source pin has missing or unknown fields.")
        if (
            not isinstance(archive["url"], str) or not archive["url"].startswith("https://")
            or not isinstance(archive["sha256"], str) or not re.fullmatch(r"[a-f0-9]{64}", archive["sha256"])
            or not isinstance(archive["revision"], str) or not re.fullmatch(r"[a-f0-9]{7,64}", archive["revision"])
            or not isinstance(archive["strip_prefix"], str) or not archive["strip_prefix"]
            or archive["strip_prefix"].startswith("/") or "\\\\" in archive["strip_prefix"]
            or any(part in {"", ".", ".."} for part in archive["strip_prefix"].split("/"))
        ):
            _fail("invalid_provider", "Archive-backed Service source pin is invalid.")
        generated_files = archive.get("generated_files", [])
        if not isinstance(generated_files, list) or len(generated_files) > 32:
            _fail("invalid_provider", "Archive-backed Service generated files must be a bounded array.")
        total_generated_bytes = 0
        for generated in generated_files:
            if not isinstance(generated, dict) or set(generated) != {"path", "content", "sha256"}:
                _fail("invalid_provider", "Archive-backed Service generated file declaration is malformed.")
            relative = generated["path"]
            content = generated["content"]
            digest = generated["sha256"]
            if (
                not isinstance(relative, str) or not relative or len(relative) > 512
                or relative.startswith("/") or "\\\\" in relative
                or any(part in {"", ".", ".."} for part in relative.split("/"))
                or not isinstance(content, str) or len(content) > 65536
                or not isinstance(digest, str) or not _SHA256.fullmatch(digest)
            ):
                _fail("invalid_provider", "Archive-backed Service generated file declaration is invalid.")
            encoded = content.encode("utf-8")
            total_generated_bytes += len(encoded)
            if total_generated_bytes > 262144 or hashlib.sha256(encoded).hexdigest() != digest:
                _fail("invalid_provider", "Archive-backed Service generated file content failed its size or SHA-256 check.")
    else:
        expected_strategy = {"integration": "package-payload", "service": "managed-service", "python-runtime": "python-wheel-set"}[kind]
        expected_fields = {"strategy"} if kind == "integration" else {"strategy", "lockfile"}
        if kind == "integration" and provisioning.get("lockfile", object()) is None:
            expected_fields.add("lockfile")
        if kind == "python-runtime" and "requirements" in provisioning:
            expected_fields.add("requirements")
        if strategy != expected_strategy or set(provisioning) != expected_fields:
            _fail("invalid_provider", f"{kind} providers must use {expected_strategy}.")
        lockfile = provisioning.get("lockfile")
        if kind == "python-runtime":
            if not isinstance(lockfile, str) or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*\.json", lockfile) or any(part in {".", ".."} for part in lockfile.split("/")):
                _fail("invalid_provider", "Python runtime providers require a safe package-relative JSON lock-file reference.")
            requirements = provisioning.get("requirements")
            if requirements is not None and (
                not isinstance(requirements, str)
                or not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*(?:/[A-Za-z0-9_-][A-Za-z0-9_.-]*)*\.txt", requirements)
                or any(part in {".", ".."} for part in requirements.split("/"))
            ):
                _fail("invalid_provider", "Python runtime provider requirements must be a safe package-relative TXT reference.")
        elif lockfile is not None:
            _fail("invalid_provider", "Only Python runtime providers may declare a lock-file reference.")
    _require_location_id(raw["location_id"], "location_id")
    _validate_source(raw["source"])
    _require_choice(raw["verification_status"], _VERIFICATION, "verification_status")
    _require_choice(raw["lifecycle_state"], _PROVIDER_STATES, "lifecycle_state")
    _require_timestamp(raw["created_at"], "created_at")
    _require_timestamp(raw["updated_at"], "updated_at")
    return deepcopy(raw)


def _validate_consumer(raw: Any) -> dict[str, Any]:
    expected = {
        "edge_id", "consumer", "requirement_id", "provider_id",
        "provider_installation_id", "resource_id", "state"
    }
    if not isinstance(raw, dict) or set(raw) != expected:
        _fail("invalid_consumer", "Consumer edge has missing or unknown fields.")
    _require_id(raw["edge_id"], "edge_id")
    consumer = raw["consumer"]
    if not isinstance(consumer, dict) or set(consumer) != {"plugin_id", "component_id", "instance_id"}:
        _fail("invalid_consumer", "Consumer identity has missing or unknown fields.")
    if not isinstance(consumer["plugin_id"], str) or not _PLUGIN_ID.fullmatch(consumer["plugin_id"]):
        _fail("invalid_consumer", "Consumer plugin_id is invalid.")
    if not isinstance(consumer["component_id"], str) or not _COMPONENT_ID.fullmatch(consumer["component_id"]):
        _fail("invalid_consumer", "Consumer component_id is invalid.")
    instance_id = consumer["instance_id"]
    if instance_id is not None and (
        not isinstance(instance_id, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]{0,63}", instance_id)
    ):
        _fail("invalid_consumer", "Consumer instance_id is invalid.")
    if not isinstance(raw["requirement_id"], str) or not _REQUIREMENT_ID.fullmatch(raw["requirement_id"]):
        _fail("invalid_consumer", "requirement_id is invalid.")
    if not isinstance(raw["provider_id"], str) or not _PROVIDER_ID.fullmatch(raw["provider_id"]):
        _fail("invalid_consumer", "provider_id is invalid.")
    _require_id(raw["provider_installation_id"], "provider_installation_id")
    if raw["resource_id"] is not None:
        _require_id(raw["resource_id"], "resource_id")
    _require_choice(raw["state"], _EDGE_STATES, "state")
    return deepcopy(raw)


def _validate_resource(raw: Any) -> dict[str, Any]:
    expected = {
        "resource_id", "kind", "provider_installation_id", "location_id",
        "data_location_id", "config_location_id", "retention_policy",
        "cleanup_state", "created_at", "updated_at"
    }
    if not isinstance(raw, dict) or set(raw) != expected:
        _fail("invalid_resource", "Managed resource has missing or unknown fields.")
    _require_id(raw["resource_id"], "resource_id")
    _require_choice(raw["kind"], _RESOURCE_KINDS, "kind")
    if raw["provider_installation_id"] is not None:
        _require_id(raw["provider_installation_id"], "provider_installation_id")
    _require_location_id(raw["location_id"], "location_id")
    for field in ("data_location_id", "config_location_id"):
        if raw[field] is not None:
            _require_location_id(raw[field], field)
    _require_choice(raw["retention_policy"], _RETENTION, "retention_policy")
    _require_choice(raw["cleanup_state"], _CLEANUP, "cleanup_state")
    _require_timestamp(raw["created_at"], "created_at")
    _require_timestamp(raw["updated_at"], "updated_at")
    return deepcopy(raw)


def _validate_user_intent(raw: Any) -> dict[str, Any]:
    expected = {"resource_id", "start_override", "retain_data"}
    if not isinstance(raw, dict) or set(raw) != expected:
        _fail("invalid_user_intent", "User intent has missing or unknown fields.")
    _require_id(raw["resource_id"], "resource_id")
    _require_choice(raw["start_override"], _START_OVERRIDE, "start_override")
    if type(raw["retain_data"]) is not bool:
        _fail("invalid_user_intent", "retain_data must be a boolean.")
    return deepcopy(raw)


def _validate_step(raw: Any) -> dict[str, Any]:
    expected = {"step_id", "action", "resource_ids", "status", "result", "compensation"}
    if not isinstance(raw, dict) or set(raw) != expected:
        _fail("invalid_step", "Journal step has missing or unknown fields.")
    _require_id(raw["step_id"], "step_id")
    _require_text(raw["action"], "action", maximum=128)
    if not isinstance(raw["resource_ids"], list) or len(raw["resource_ids"]) > 64:
        _fail("invalid_step", "step resource_ids must be an array of at most 64 identities.")
    for item in raw["resource_ids"]:
        _require_id(item, "step resource_id")
    _require_choice(raw["status"], _STEP_STATES, "step status")
    for field in ("result", "compensation"):
        if raw[field] is not None:
            if not isinstance(raw[field], dict):
                _fail("invalid_step", f"step {field} must be an object or null.")
            _validate_json_value(raw[field])
    return deepcopy(raw)


def _validate_pending_work(raw: Any) -> dict[str, Any]:
    expected = {"kind", "resource_id", "step_id"}
    if not isinstance(raw, dict) or set(raw) != expected:
        _fail("invalid_pending_work", "Pending work item has missing or unknown fields.")
    _require_choice(raw["kind"], _PENDING_KINDS, "pending work kind")
    _require_id(raw["resource_id"], "pending work resource_id")
    if raw["step_id"] is not None:
        _require_id(raw["step_id"], "pending work step_id")
    return deepcopy(raw)


def _validate_operation(raw: Any) -> dict[str, Any]:
    expected = {
        "operation_id", "operation_type", "phase", "plan_version", "plan_digest",
        "plan_snapshot", "steps", "commit_marker", "pending_work", "outcome",
        "created_at", "updated_at"
    }
    if not isinstance(raw, dict) or set(raw) != expected:
        _fail("invalid_operation", "Journal operation has missing or unknown fields.")
    _require_id(raw["operation_id"], "operation_id")
    _require_choice(raw["operation_type"], _OPERATION_TYPES, "operation_type")
    phase = _require_choice(raw["phase"], _PHASES, "phase")
    if type(raw["plan_version"]) is not int or raw["plan_version"] != 1:
        _fail("invalid_operation", "plan_version must be integer 1.")
    if not isinstance(raw["plan_digest"], str) or not _SHA256.fullmatch(raw["plan_digest"]):
        _fail("invalid_operation", "plan_digest must be a lowercase SHA-256 digest.")
    if not isinstance(raw["plan_snapshot"], dict):
        _fail("invalid_operation", "plan_snapshot must be a JSON object.")
    _validate_json_value(raw["plan_snapshot"])
    canonical_plan = json.dumps(
        raw["plan_snapshot"], ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    if len(canonical_plan) > _MAX_PLAN_BYTES:
        _fail("operation_plan_too_large", "Operation plan snapshot exceeds 256 KiB.")
    if hashlib.sha256(canonical_plan).hexdigest() != raw["plan_digest"]:
        _fail("invalid_operation", "plan_digest does not match the canonical plan snapshot.")
    if not isinstance(raw["steps"], list) or len(raw["steps"]) > _MAX_STEPS:
        _fail("invalid_operation", "Operation steps must be an array of at most 256 records.")
    steps = [_validate_step(item) for item in raw["steps"]]
    if len({item["step_id"] for item in steps}) != len(steps):
        _fail("duplicate_step", "Operation contains duplicate step identifiers.")
    if not isinstance(raw["pending_work"], list) or len(raw["pending_work"]) > 64:
        _fail("invalid_operation", "pending_work must be an array of at most 64 records.")
    pending = [_validate_pending_work(item) for item in raw["pending_work"]]
    if type(raw["commit_marker"]) is not bool:
        _fail("invalid_operation", "commit_marker must be a boolean.")
    if phase in {"committed", "activation_pending", "cleanup_pending", "complete"} and not raw["commit_marker"]:
        _fail("invalid_operation", "Committed operation phases require the commit marker.")
    if phase in {"planned", "applying", "compensating", "failed"} and raw["commit_marker"]:
        _fail("invalid_operation", "Pre-commit/failed operation phases cannot carry the commit marker.")
    outcome = raw["outcome"]
    if outcome is not None:
        _require_text(outcome, "outcome", maximum=128)
    _require_timestamp(raw["created_at"], "created_at")
    _require_timestamp(raw["updated_at"], "updated_at")
    result = deepcopy(raw)
    result["steps"] = steps
    result["pending_work"] = pending
    return result


def _validate_state(raw: Any) -> dict[str, Any]:
    expected = {"schema_version", "providers", "consumers", "resources", "user_intents", "operations"}
    if not isinstance(raw, dict) or set(raw) != expected:
        _fail("unsupported_schema", "Installation Manager state has missing or unknown top-level fields.")
    if type(raw["schema_version"]) is not int or raw["schema_version"] != _SCHEMA_VERSION:
        _fail("unsupported_schema", "Installation Manager state schema is unsupported.")
    limits = {
        "providers": (_MAX_PROVIDERS, _validate_provider),
        "consumers": (_MAX_CONSUMERS, _validate_consumer),
        "resources": (_MAX_RESOURCES, _validate_resource),
        "user_intents": (_MAX_USER_INTENTS, _validate_user_intent),
        "operations": (_MAX_OPERATIONS, _validate_operation),
    }
    result: dict[str, Any] = {"schema_version": _SCHEMA_VERSION}
    for collection, (limit, validator) in limits.items():
        values = raw[collection]
        if not isinstance(values, list) or len(values) > limit:
            _fail("state_limit_exceeded", f"{collection} must be an array with at most {limit} records.")
        result[collection] = [validator(item) for item in values]

    unique_fields = {
        "providers": "installation_id",
        "consumers": "edge_id",
        "resources": "resource_id",
        "user_intents": "resource_id",
        "operations": "operation_id",
    }
    for collection, field in unique_fields.items():
        values = result[collection]
        if len({item[field] for item in values}) != len(values):
            _fail("duplicate_identity", f"{collection} contains duplicate {field} values.")

    providers = {item["installation_id"]: item for item in result["providers"]}
    resources = {item["resource_id"]: item for item in result["resources"]}
    consumer_keys: set[tuple[Any, ...]] = set()
    for edge in result["consumers"]:
        provider = providers.get(edge["provider_installation_id"])
        if provider is None or provider["provider_id"] != edge["provider_id"]:
            _fail("dangling_consumer", "Consumer edge references a missing or mismatched provider installation.")
        if edge["resource_id"] is not None and edge["resource_id"] not in resources:
            _fail("dangling_consumer", "Consumer edge references a missing resource.")
        identity = edge["consumer"]
        key = (identity["plugin_id"], identity["component_id"], identity["instance_id"], edge["requirement_id"])
        if key in consumer_keys:
            _fail("duplicate_consumer", "A consumer requirement has more than one provider binding.")
        consumer_keys.add(key)

    for resource in result["resources"]:
        provider_id = resource["provider_installation_id"]
        if provider_id is not None and provider_id not in providers:
            _fail("dangling_resource", "Managed resource references a missing provider installation.")
    for intent in result["user_intents"]:
        if intent["resource_id"] not in resources:
            _fail("dangling_user_intent", "User intent references a missing managed resource.")

    for collection in result.values():
        if isinstance(collection, list):
            collection.sort(key=lambda item: (
                item.get("installation_id") or item.get("edge_id") or item.get("resource_id")
                or item.get("operation_id") or ""
            ))
    return result


def manager_graph_snapshot_digest(snapshot: Mapping[str, Any]) -> str:
    """Digest only the manager-owned dependency graph, excluding journal churn."""
    if not isinstance(snapshot, Mapping):
        _fail("invalid_graph_snapshot", "Manager graph snapshot must be an object.")
    identities = {
        "providers": "installation_id",
        "consumers": "edge_id",
        "resources": "resource_id",
        "user_intents": "resource_id",
    }
    projection: dict[str, list[dict[str, Any]]] = {}
    for collection, identity in identities.items():
        records = snapshot.get(collection)
        if not isinstance(records, list) or any(not isinstance(item, Mapping) for item in records):
            _fail("invalid_graph_snapshot", f"Manager graph {collection} must be an array of objects.")
        normalized = [deepcopy(dict(item)) for item in records]
        normalized.sort(key=lambda item: str(item.get(identity, "")))
        projection[collection] = normalized
    try:
        encoded = json.dumps(
            projection, ensure_ascii=False, sort_keys=True,
            separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise InstallationManagerStateError(
            "invalid_graph_snapshot", "Manager graph snapshot must contain finite JSON data."
        ) from exc
    if len(encoded) > _MAX_PLAN_BYTES:
        _fail("graph_snapshot_too_large", "Manager graph snapshot exceeds 256 KiB.")
    return hashlib.sha256(encoded).hexdigest()


class InstallationManagerStateStore:
    """Strict atomic JSON state store and write-ahead operation journal."""

    def __init__(self, path: str | os.PathLike[str] | None = None) -> None:
        self.path = Path(path).expanduser() if path is not None else default_installation_manager_state_path()
        self._lock = threading.RLock()

    @staticmethod
    def _empty() -> dict[str, Any]:
        return {
            "schema_version": _SCHEMA_VERSION,
            "providers": [],
            "consumers": [],
            "resources": [],
            "user_intents": [],
            "operations": [],
        }

    def _ensure_parent(self, *, create: bool) -> None:
        try:
            if create:
                self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            info = self.path.parent.lstat()
        except FileNotFoundError:
            return
        except OSError as exc:
            raise InstallationManagerStateError("state_unavailable", "Installation Manager state directory is unavailable.") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            _fail("unsafe_state_directory", "Installation Manager state parent must be a real directory.")
        if create and os.name == "posix":
            try:
                os.chmod(self.path.parent, 0o700)
            except OSError as exc:
                raise InstallationManagerStateError("state_unavailable", "Installation Manager state directory permissions could not be secured.") from exc

    def _read(self) -> dict[str, Any]:
        self._ensure_parent(create=False)
        try:
            info = self.path.lstat()
        except FileNotFoundError:
            return self._empty()
        except OSError as exc:
            raise InstallationManagerStateError("state_unavailable", "Installation Manager state file could not be inspected.") from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
            _fail("unsafe_state_file", "Installation Manager state must be a regular, non-linked file.")
        if info.st_size > _MAX_STORE_BYTES:
            _fail("state_too_large", "Installation Manager state exceeds 4 MiB.")
        descriptor = -1
        try:
            flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
            descriptor = os.open(self.path, flags)
            opened = os.fstat(descriptor)
            if not stat.S_ISREG(opened.st_mode) or opened.st_size > _MAX_STORE_BYTES:
                _fail("unsafe_state_file", "Installation Manager state changed or is not a regular file.")
            with os.fdopen(descriptor, "rb") as handle:
                descriptor = -1
                encoded = handle.read(_MAX_STORE_BYTES + 1)
            if len(encoded) > _MAX_STORE_BYTES:
                _fail("state_too_large", "Installation Manager state exceeds 4 MiB.")
            raw = json.loads(
                encoded.decode("utf-8"),
                object_pairs_hook=_reject_duplicate_keys,
                parse_constant=_reject_constant,
            )
        except InstallationManagerStateError:
            raise
        except (OSError, UnicodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
            raise InstallationManagerStateError("state_corrupt", "Installation Manager state JSON is invalid.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
        return _validate_state(raw)

    def _write(self, state: dict[str, Any]) -> None:
        validated = _validate_state(state)
        self._ensure_parent(create=True)
        encoded = (json.dumps(validated, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        if len(encoded) > _MAX_STORE_BYTES:
            _fail("state_too_large", "Installation Manager state exceeds 4 MiB.")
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
            try:
                existing = self.path.lstat()
            except FileNotFoundError:
                existing = None
            if existing is not None and (stat.S_ISLNK(existing.st_mode) or not stat.S_ISREG(existing.st_mode)):
                _fail("unsafe_state_file", "Installation Manager state target is unsafe.")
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
        except InstallationManagerStateError:
            raise
        except OSError as exc:
            raise InstallationManagerStateError("state_write_failed", "Installation Manager state could not be written atomically.") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if temporary is not None:
                try:
                    os.unlink(temporary)
                except OSError:
                    pass

    def read_state(self) -> dict[str, Any]:
        with self._lock:
            return deepcopy(self._read())

    def replace_state(self, state: Mapping[str, Any]) -> dict[str, Any]:
        """Validate and atomically replace the complete manager-owned state."""
        with self._lock:
            candidate = _validate_state(dict(state))
            self._write(candidate)
            return deepcopy(candidate)

    @staticmethod
    def _upsert(records: list[dict[str, Any]], record: dict[str, Any], key: str) -> list[dict[str, Any]]:
        updated = [item for item in records if item[key] != record[key]]
        updated.append(record)
        return updated

    def put_provider(self, record: Mapping[str, Any]) -> dict[str, Any]:
        validated = _validate_provider(dict(record))
        with self._lock:
            state = self._read()
            state["providers"] = self._upsert(state["providers"], validated, "installation_id")
            self._write(state)
            return deepcopy(validated)

    def put_consumer(self, record: Mapping[str, Any]) -> dict[str, Any]:
        validated = _validate_consumer(dict(record))
        with self._lock:
            state = self._read()
            state["consumers"] = self._upsert(state["consumers"], validated, "edge_id")
            self._write(state)
            return deepcopy(validated)

    def put_resource(self, record: Mapping[str, Any]) -> dict[str, Any]:
        validated = _validate_resource(dict(record))
        with self._lock:
            state = self._read()
            state["resources"] = self._upsert(state["resources"], validated, "resource_id")
            self._write(state)
            return deepcopy(validated)

    def put_user_intent(self, record: Mapping[str, Any]) -> dict[str, Any]:
        validated = _validate_user_intent(dict(record))
        with self._lock:
            state = self._read()
            state["user_intents"] = self._upsert(state["user_intents"], validated, "resource_id")
            self._write(state)
            return deepcopy(validated)

    def remove_consumer(self, edge_id: str) -> bool:
        _require_id(edge_id, "edge_id")
        with self._lock:
            state = self._read()
            updated = [item for item in state["consumers"] if item["edge_id"] != edge_id]
            if len(updated) == len(state["consumers"]):
                return False
            state["consumers"] = updated
            self._write(state)
            return True

    def remove_user_intent(self, resource_id: str) -> bool:
        _require_id(resource_id, "resource_id")
        with self._lock:
            state = self._read()
            updated = [item for item in state["user_intents"] if item["resource_id"] != resource_id]
            if len(updated) == len(state["user_intents"]):
                return False
            state["user_intents"] = updated
            self._write(state)
            return True

    def remove_resource(self, resource_id: str) -> bool:
        _require_id(resource_id, "resource_id")
        with self._lock:
            state = self._read()
            if not any(item["resource_id"] == resource_id for item in state["resources"]):
                return False
            if any(item["resource_id"] == resource_id for item in state["user_intents"]):
                _fail("resource_in_use", "Remove explicit user intent before removing its resource record.")
            if any(item["resource_id"] == resource_id for item in state["consumers"]):
                _fail("resource_in_use", "A resource referenced by consumer edges cannot be removed.")
            state["resources"] = [item for item in state["resources"] if item["resource_id"] != resource_id]
            self._write(state)
            return True

    def remove_provider(self, installation_id: str) -> bool:
        _require_id(installation_id, "installation_id")
        with self._lock:
            state = self._read()
            if not any(item["installation_id"] == installation_id for item in state["providers"]):
                return False
            if any(item["provider_installation_id"] == installation_id for item in state["consumers"]):
                _fail("provider_in_use", "A provider installation referenced by consumer edges cannot be removed.")
            if any(item["provider_installation_id"] == installation_id for item in state["resources"]):
                _fail("provider_in_use", "A provider installation referenced by managed resources cannot be removed.")
            state["providers"] = [
                item for item in state["providers"] if item["installation_id"] != installation_id
            ]
            self._write(state)
            return True

    def create_operation(self, record: Mapping[str, Any]) -> dict[str, Any]:
        validated = _validate_operation(dict(record))
        if validated["phase"] != "planned" or validated["commit_marker"]:
            _fail("invalid_operation_transition", "New operations must begin in planned state before commit.")
        with self._lock:
            state = self._read()
            if any(item["operation_id"] == validated["operation_id"] for item in state["operations"]):
                _fail("duplicate_operation", "Operation ID already exists.")
            if len(state["operations"]) >= _MAX_OPERATIONS:
                _fail("journal_full", "Operation journal is full; prune eligible completed records first.")
            state["operations"].append(validated)
            self._write(state)
            return deepcopy(validated)

    def create_operation_from_plan(self, plan: Mapping[str, Any]) -> dict[str, Any]:
        """Persist one intact, executable preview plan as a planned journal operation.

        The exact plan body is stored before any package/provider side effects.
        Its deterministic operation identity is derived using the same
        operation-type plus plan-digest contract as the pure plan builder.
        """
        if not isinstance(plan, Mapping):
            _fail("invalid_operation_plan", "An immutable Installation Manager plan object is required.")
        snapshot = deepcopy(dict(plan))
        supplied_digest = snapshot.pop("plan_digest", None)
        if (
            not isinstance(supplied_digest, str)
            or not _SHA256.fullmatch(supplied_digest)
        ):
            _fail("invalid_operation_plan", "Plan must contain a lowercase SHA-256 plan_digest.")
        try:
            encoded = json.dumps(
                snapshot, ensure_ascii=False, sort_keys=True,
                separators=(",", ":"), allow_nan=False,
            ).encode("utf-8")
        except (TypeError, ValueError, RecursionError) as exc:
            raise InstallationManagerStateError(
                "invalid_operation_plan", "Plan must contain finite JSON data."
            ) from exc
        if len(encoded) > _MAX_PLAN_BYTES:
            _fail("operation_plan_too_large", "Operation plan snapshot exceeds 256 KiB.")
        actual_digest = hashlib.sha256(encoded).hexdigest()
        if actual_digest != supplied_digest:
            _fail("invalid_operation_plan", "Plan digest does not match its canonical snapshot.")
        operation_type = snapshot.get("operation_type")
        if not isinstance(operation_type, str) or operation_type not in _OPERATION_TYPES:
            _fail("invalid_operation_plan", "Plan operation_type is unsupported.")
        if type(snapshot.get("plan_version")) is not int or snapshot.get("plan_version") != 1:
            _fail("invalid_operation_plan", "Plan version must be integer 1.")
        if snapshot.get("executable") is not True:
            _fail("operation_plan_blocked", "A blocked or non-executable plan cannot be journaled for execution.")
        operation_identity = hashlib.sha256(json.dumps(
            {"operation_type": operation_type, "plan_digest": supplied_digest},
            ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
        ).encode("utf-8")).hexdigest()[:20]
        now = datetime.now(timezone.utc).isoformat()
        return self.create_operation({
            "operation_id": f"op_{operation_identity}",
            "operation_type": operation_type,
            "phase": "planned",
            "plan_version": 1,
            "plan_digest": supplied_digest,
            "plan_snapshot": snapshot,
            "steps": [],
            "commit_marker": False,
            "pending_work": [],
            "outcome": None,
            "created_at": now,
            "updated_at": now,
        })

    def record_operation_step_intent(
        self,
        operation_id: str,
        *,
        step_id: str,
        action: str,
        resource_ids: Sequence[str] = (),
        compensation: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Durably record a side-effect intent before executing that side effect."""
        _require_id(operation_id, "operation_id")
        step = _validate_step({
            "step_id": step_id,
            "action": action,
            "resource_ids": list(resource_ids),
            "status": "intent",
            "result": None,
            "compensation": None if compensation is None else dict(compensation),
        })
        with self._lock:
            state = self._read()
            operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
            if operation is None:
                _fail("operation_not_found", "Operation does not exist.")
            if not (
                (operation["phase"] in {"applying", "compensating"} and not operation["commit_marker"])
                or (operation["phase"] in {"committed", "activation_pending", "cleanup_pending"} and operation["commit_marker"])
            ):
                _fail("invalid_operation_transition", "Step intents require an applying/compensating pre-commit operation or a committed follow-up operation.")
            if any(item["step_id"] == step_id for item in operation["steps"]):
                _fail("duplicate_step", "Operation step identifier already exists.")
            if len(operation["steps"]) >= _MAX_STEPS:
                _fail("journal_full", "Operation step journal is full.")
            updated = deepcopy(operation)
            updated["steps"].append(step)
            updated["updated_at"] = datetime.now(timezone.utc).isoformat()
            validated = _validate_operation(updated)
            state["operations"] = self._upsert(state["operations"], validated, "operation_id")
            self._write(state)
            return deepcopy(step)

    def record_operation_step_result(
        self,
        operation_id: str,
        step_id: str,
        *,
        result: Mapping[str, Any],
        status: str = "completed",
    ) -> dict[str, Any]:
        """Persist the outcome of a previously journaled side-effect intent."""
        _require_id(operation_id, "operation_id")
        _require_id(step_id, "step_id")
        if status not in {"completed", "failed", "compensated"}:
            _fail("invalid_step_status", "A step result status must be completed, failed, or compensated.")
        if not isinstance(result, Mapping):
            _fail("invalid_step_result", "A step result must be a JSON object.")
        result_value = dict(result)
        _validate_json_value(result_value)
        with self._lock:
            state = self._read()
            operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
            if operation is None:
                _fail("operation_not_found", "Operation does not exist.")
            if not (
                (operation["phase"] in {"applying", "compensating"} and not operation["commit_marker"])
                or (operation["phase"] in {"committed", "activation_pending", "cleanup_pending"} and operation["commit_marker"])
            ):
                _fail("invalid_operation_transition", "Step results require an applying/compensating pre-commit operation or a committed follow-up operation.")
            updated = deepcopy(operation)
            step = next((item for item in updated["steps"] if item["step_id"] == step_id), None)
            if step is None:
                _fail("step_not_found", "Operation step intent does not exist.")
            if step["status"] != "intent":
                _fail("step_already_resolved", "Operation step intent already has a persisted result.")
            step["status"] = status
            step["result"] = result_value
            updated["updated_at"] = datetime.now(timezone.utc).isoformat()
            validated = _validate_operation(updated)
            state["operations"] = self._upsert(state["operations"], validated, "operation_id")
            self._write(state)
            return deepcopy(step)

    def transition_operation(
        self,
        operation_id: str,
        phase: str,
        *,
        steps: Sequence[Mapping[str, Any]] | None = None,
        pending_work: Sequence[Mapping[str, Any]] | None = None,
        outcome: str | None = None,
    ) -> dict[str, Any]:
        _require_id(operation_id, "operation_id")
        _require_choice(phase, _PHASES, "phase")
        with self._lock:
            state = self._read()
            operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
            if operation is None:
                _fail("operation_not_found", "Operation does not exist.")
            if phase not in _TRANSITIONS[operation["phase"]]:
                _fail("invalid_operation_transition", f"Operation cannot transition from {operation['phase']} to {phase}.")
            if phase == "committed":
                _fail("commit_requires_atomic_graph_update", "Use commit_operation to publish graph state and the commit marker together.")
            updated = deepcopy(operation)
            updated["phase"] = phase
            updated["updated_at"] = datetime.now(timezone.utc).isoformat()
            if steps is not None:
                updated["steps"] = [dict(item) for item in steps]
            if pending_work is not None:
                updated["pending_work"] = [dict(item) for item in pending_work]
            if outcome is not None:
                updated["outcome"] = outcome
            if phase == "complete" and updated["pending_work"]:
                _fail("pending_work_incomplete", "An operation cannot complete while pending work remains.")
            validated = _validate_operation(updated)
            state["operations"] = self._upsert(state["operations"], validated, "operation_id")
            self._write(state)
            return deepcopy(validated)

    def commit_operation(
        self,
        operation_id: str,
        *,
        providers: Sequence[Mapping[str, Any]] = (),
        consumers: Sequence[Mapping[str, Any]] = (),
        resources: Sequence[Mapping[str, Any]] = (),
        expected_graph_digest: str,
        commit_step: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Atomically compare and publish graph records plus the logical commit marker."""
        _require_id(operation_id, "operation_id")
        if not isinstance(expected_graph_digest, str) or not _SHA256.fullmatch(expected_graph_digest):
            _fail("invalid_graph_digest", "expected_graph_digest must be a lowercase SHA-256 digest.")
        new_providers = [_validate_provider(dict(item)) for item in providers]
        new_consumers = [_validate_consumer(dict(item)) for item in consumers]
        new_resources = [_validate_resource(dict(item)) for item in resources]
        validated_commit_step = None
        if commit_step is not None:
            validated_commit_step = _validate_step(dict(commit_step))
            if validated_commit_step["status"] != "completed":
                _fail("invalid_commit_step", "The atomic graph commit journal step must be completed.")
        if any(item["lifecycle_state"] == "staged" for item in new_providers):
            _fail("invalid_commit_graph", "Staged provider records cannot be published as committed installations.")
        with self._lock:
            state = self._read()
            if manager_graph_snapshot_digest(state) != expected_graph_digest:
                _fail("stale_graph_snapshot", "Manager dependency graph changed after this operation was planned.")
            operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
            if operation is None:
                _fail("operation_not_found", "Operation does not exist.")
            if operation["phase"] != "applying" or operation["commit_marker"]:
                _fail("invalid_operation_transition", "Only an applying, uncommitted operation can commit.")
            for record, key, collection in (
                *((item, "installation_id", "providers") for item in new_providers),
                *((item, "resource_id", "resources") for item in new_resources),
                *((item, "edge_id", "consumers") for item in new_consumers),
            ):
                state[collection] = self._upsert(state[collection], record, key)
            updated = deepcopy(operation)
            if validated_commit_step is not None:
                if any(item["step_id"] == validated_commit_step["step_id"] for item in updated["steps"]):
                    _fail("duplicate_step", "The graph commit journal step already exists.")
                updated["steps"].append(validated_commit_step)
            updated["phase"] = "committed"
            updated["commit_marker"] = True
            updated["updated_at"] = datetime.now(timezone.utc).isoformat()
            state["operations"] = self._upsert(state["operations"], _validate_operation(updated), "operation_id")
            self._write(state)
            return deepcopy(updated)

    def commit_remove_operation(
        self,
        operation_id: str,
        *,
        remove_consumer_edge_ids: Sequence[str],
        remove_provider_installation_ids: Sequence[str] = (),
        remove_resource_ids: Sequence[str] = (),
        detach_resource_ids: Sequence[str] = (),
        remove_user_intent_resource_ids: Sequence[str] = (),
        expected_graph_digest: str,
        commit_step: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Atomically release consumer edges and remove only now-unreferenced graph records."""
        _require_id(operation_id, "operation_id")
        if not isinstance(expected_graph_digest, str) or not _SHA256.fullmatch(expected_graph_digest):
            _fail("invalid_graph_digest", "expected_graph_digest must be a lowercase SHA-256 digest.")
        edge_ids = list(remove_consumer_edge_ids)
        provider_ids = list(remove_provider_installation_ids)
        resource_ids = list(remove_resource_ids)
        detach_ids = list(detach_resource_ids)
        intent_ids = list(remove_user_intent_resource_ids)
        for values, field in (
            (edge_ids, "consumer edge"),
            (provider_ids, "provider installation"),
            (resource_ids, "resource"),
            (detach_ids, "detached resource"),
            (intent_ids, "user intent resource"),
        ):
            if any(not isinstance(value, str) for value in values) or len(values) != len(set(values)):
                _fail("invalid_remove_plan", f"Removal {field} identities must be unique strings.")
            for value in values:
                _require_id(value, field)
        validated_commit_step = None
        if commit_step is not None:
            validated_commit_step = _validate_step(dict(commit_step))
            if validated_commit_step["status"] != "completed":
                _fail("invalid_commit_step", "The atomic graph commit journal step must be completed.")

        with self._lock:
            state = self._read()
            if manager_graph_snapshot_digest(state) != expected_graph_digest:
                _fail("stale_graph_snapshot", "Manager dependency graph changed after this removal was planned.")
            operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
            if operation is None:
                _fail("operation_not_found", "Operation does not exist.")
            if operation["operation_type"] != "remove" or operation["phase"] != "applying" or operation["commit_marker"]:
                _fail("invalid_operation_transition", "Only an applying, uncommitted removal operation can commit.")
            existing_edges = {item["edge_id"] for item in state["consumers"]}
            existing_providers = {item["installation_id"] for item in state["providers"]}
            existing_resources = {item["resource_id"] for item in state["resources"]}
            existing_intents = {item["resource_id"] for item in state["user_intents"]}
            if not set(edge_ids).issubset(existing_edges):
                _fail("remove_edge_missing", "A planned consumer edge is no longer present.")
            if not set(provider_ids).issubset(existing_providers):
                _fail("remove_provider_missing", "A planned provider installation is no longer present.")
            if not set(resource_ids).issubset(existing_resources):
                _fail("remove_resource_missing", "A planned resource is no longer present.")
            if not set(detach_ids).issubset(existing_resources) or set(detach_ids) & set(resource_ids):
                _fail("remove_resource_missing", "A planned retained resource cannot be detached.")
            if not set(intent_ids).issubset(existing_intents):
                _fail("remove_intent_missing", "A planned user intent is no longer present.")

            remaining_edges = [
                item for item in state["consumers"] if item["edge_id"] not in set(edge_ids)
            ]
            detached_resources = []
            for item in state["resources"]:
                if item["resource_id"] not in set(detach_ids):
                    continue
                if item["provider_installation_id"] not in set(provider_ids):
                    _fail("resource_provider_mismatch", "A retained resource can only be detached from a provider removed by this operation.")
                if any(edge["resource_id"] == item["resource_id"] for edge in remaining_edges):
                    _fail("resource_in_use", "A retained resource with remaining consumer edges cannot be detached.")
                detached = deepcopy(item)
                detached["provider_installation_id"] = None
                if detached["data_location_id"] is not None:
                    detached["kind"] = "data-directory"
                    detached["location_id"] = detached["data_location_id"]
                elif detached["config_location_id"] is not None:
                    detached["kind"] = "config-directory"
                    detached["location_id"] = detached["config_location_id"]
                else:
                    detached["kind"] = "data-directory"
                detached["updated_at"] = datetime.now(timezone.utc).isoformat()
                detached_resources.append(_validate_resource(detached))
            remaining_resources = [
                item for item in state["resources"] if item["resource_id"] not in set(resource_ids)
            ]
            remaining_resources = [
                *[item for item in remaining_resources if item["resource_id"] not in set(detach_ids)],
                *detached_resources,
            ]
            remaining_intents = [
                item for item in state["user_intents"] if item["resource_id"] not in set(intent_ids)
            ]
            for provider_id in provider_ids:
                if any(item["provider_installation_id"] == provider_id for item in remaining_edges):
                    _fail("provider_in_use", "A provider with remaining consumer edges cannot be removed.")
                if any(item["provider_installation_id"] == provider_id for item in remaining_resources):
                    _fail("provider_in_use", "A provider with remaining managed resources cannot be removed.")
            for resource_id in resource_ids:
                if any(item["resource_id"] == resource_id for item in remaining_edges):
                    _fail("resource_in_use", "A resource with remaining consumer edges cannot be removed.")
                if resource_id in {item["resource_id"] for item in remaining_intents}:
                    _fail("resource_in_use", "Remove explicit user intent before removing its resource record.")

            state["consumers"] = remaining_edges
            state["resources"] = remaining_resources
            state["user_intents"] = remaining_intents
            state["providers"] = [
                item for item in state["providers"]
                if item["installation_id"] not in set(provider_ids)
            ]
            updated = deepcopy(operation)
            if validated_commit_step is not None:
                if any(item["step_id"] == validated_commit_step["step_id"] for item in updated["steps"]):
                    _fail("duplicate_step", "The removal graph commit journal step already exists.")
                updated["steps"].append(validated_commit_step)
            updated["phase"] = "committed"
            updated["commit_marker"] = True
            updated["updated_at"] = datetime.now(timezone.utc).isoformat()
            state["operations"] = self._upsert(
                state["operations"], _validate_operation(updated), "operation_id"
            )
            self._write(state)
            return deepcopy(updated)

    def commit_update_operation(
        self,
        operation_id: str,
        *,
        remove_consumer_edge_ids: Sequence[str],
        remove_provider_installation_ids: Sequence[str] = (),
        remove_resource_ids: Sequence[str] = (),
        detach_resource_ids: Sequence[str] = (),
        remove_user_intent_resource_ids: Sequence[str] = (),
        providers: Sequence[Mapping[str, Any]] = (),
        consumers: Sequence[Mapping[str, Any]] = (),
        resources: Sequence[Mapping[str, Any]] = (),
        expected_graph_digest: str,
        commit_step: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Atomically replace one package's graph edges and publish its new graph.

        Existing providers/resources are removed only when the final graph has no
        references to them. New records and the update commit marker share the
        same state-store replacement.
        """
        _require_id(operation_id, "operation_id")
        if not isinstance(expected_graph_digest, str) or not _SHA256.fullmatch(expected_graph_digest):
            _fail("invalid_graph_digest", "expected_graph_digest must be a lowercase SHA-256 digest.")
        edge_ids = list(remove_consumer_edge_ids)
        provider_ids = list(remove_provider_installation_ids)
        resource_ids = list(remove_resource_ids)
        detach_ids = list(detach_resource_ids)
        intent_ids = list(remove_user_intent_resource_ids)
        for values, field in (
            (edge_ids, "consumer edge"),
            (provider_ids, "provider installation"),
            (resource_ids, "resource"),
            (detach_ids, "detached resource"),
            (intent_ids, "user intent resource"),
        ):
            if any(not isinstance(value, str) for value in values) or len(values) != len(set(values)):
                _fail("invalid_update_plan", f"Update {field} identities must be unique strings.")
            for value in values:
                _require_id(value, field)
        new_providers = [_validate_provider(dict(item)) for item in providers]
        new_consumers = [_validate_consumer(dict(item)) for item in consumers]
        new_resources = [_validate_resource(dict(item)) for item in resources]
        if any(item["lifecycle_state"] == "staged" for item in new_providers):
            _fail("invalid_update_graph", "Staged provider records cannot be committed.")
        if commit_step is not None:
            validated_commit_step = _validate_step(dict(commit_step))
            if validated_commit_step["status"] != "completed":
                _fail("invalid_commit_step", "The atomic graph commit journal step must be completed.")
        else:
            validated_commit_step = None

        with self._lock:
            state = self._read()
            if manager_graph_snapshot_digest(state) != expected_graph_digest:
                _fail("stale_graph_snapshot", "Manager dependency graph changed after this update was planned.")
            operation = next((item for item in state["operations"] if item["operation_id"] == operation_id), None)
            if operation is None:
                _fail("operation_not_found", "Operation does not exist.")
            if operation["operation_type"] != "update" or operation["phase"] != "applying" or operation["commit_marker"]:
                _fail("invalid_operation_transition", "Only an applying, uncommitted update operation can commit.")

            existing_edges = {item["edge_id"] for item in state["consumers"]}
            existing_providers = {item["installation_id"] for item in state["providers"]}
            existing_resources = {item["resource_id"] for item in state["resources"]}
            existing_intents = {item["resource_id"] for item in state["user_intents"]}
            if not set(edge_ids).issubset(existing_edges):
                _fail("update_edge_missing", "A planned consumer edge is no longer present.")
            if not set(provider_ids).issubset(existing_providers):
                _fail("update_provider_missing", "A planned provider installation is no longer present.")
            if not set(resource_ids).issubset(existing_resources):
                _fail("update_resource_missing", "A planned resource is no longer present.")
            if not set(detach_ids).issubset(existing_resources) or set(detach_ids) & set(resource_ids):
                _fail("update_resource_missing", "A planned retained resource cannot be detached.")
            if not set(intent_ids).issubset(existing_intents):
                _fail("update_intent_missing", "A planned user intent is no longer present.")

            removed_edges = set(edge_ids)
            removed_providers = set(provider_ids)
            removed_resources = set(resource_ids)
            detached_resources = []
            remaining_edges = [item for item in state["consumers"] if item["edge_id"] not in removed_edges]
            remaining_edges.extend(new_consumers)
            for item in state["resources"]:
                if item["resource_id"] not in set(detach_ids):
                    continue
                if item["provider_installation_id"] not in removed_providers:
                    _fail("resource_provider_mismatch", "A retained resource can only be detached from a provider removed by this update.")
                if any(edge["resource_id"] == item["resource_id"] for edge in remaining_edges):
                    _fail("resource_in_use", "A retained resource with remaining consumer edges cannot be detached.")
                detached = deepcopy(item)
                detached["provider_installation_id"] = None
                if detached["data_location_id"] is not None:
                    detached["kind"] = "data-directory"
                    detached["location_id"] = detached["data_location_id"]
                elif detached["config_location_id"] is not None:
                    detached["kind"] = "config-directory"
                    detached["location_id"] = detached["config_location_id"]
                else:
                    detached["kind"] = "data-directory"
                detached["updated_at"] = datetime.now(timezone.utc).isoformat()
                detached_resources.append(_validate_resource(detached))

            remaining_resources = [
                item for item in state["resources"]
                if item["resource_id"] not in removed_resources and item["resource_id"] not in set(detach_ids)
            ]
            remaining_resources.extend(detached_resources)
            remaining_resources.extend(new_resources)
            remaining_providers = [
                item for item in state["providers"] if item["installation_id"] not in removed_providers
            ]
            for record in new_providers:
                remaining_providers = self._upsert(remaining_providers, record, "installation_id")
            remaining_intents = [
                item for item in state["user_intents"] if item["resource_id"] not in set(intent_ids)
            ]

            provider_map = {item["installation_id"]: item for item in remaining_providers}
            resource_map = {item["resource_id"]: item for item in remaining_resources}
            edge_ids_after = [item["edge_id"] for item in remaining_edges]
            resource_ids_after = [item["resource_id"] for item in remaining_resources]
            provider_ids_after = [item["installation_id"] for item in remaining_providers]
            if len(edge_ids_after) != len(set(edge_ids_after)) or len(resource_ids_after) != len(set(resource_ids_after)):
                _fail("graph_identity_conflict", "Update graph contains duplicate consumer or resource identities.")
            if len(provider_ids_after) != len(set(provider_ids_after)):
                _fail("graph_identity_conflict", "Update graph contains duplicate provider identities.")
            for edge in remaining_edges:
                provider = provider_map.get(edge["provider_installation_id"])
                if provider is None or provider["provider_id"] != edge["provider_id"]:
                    _fail("consumer_provider_unresolved", "An updated consumer edge references a missing or mismatched provider.")
                if edge["resource_id"] is not None and edge["resource_id"] not in resource_map:
                    _fail("consumer_resource_unresolved", "An updated consumer edge references a missing resource.")
            for resource_record in remaining_resources:
                provider_id = resource_record["provider_installation_id"]
                if provider_id is not None and provider_id not in provider_map:
                    _fail("resource_provider_unresolved", "An updated resource references a missing provider.")
            for intent in remaining_intents:
                if intent["resource_id"] not in resource_map:
                    _fail("resource_intent_unresolved", "An updated user intent references a missing resource.")

            state["providers"] = remaining_providers
            state["consumers"] = remaining_edges
            state["resources"] = remaining_resources
            state["user_intents"] = remaining_intents
            updated = deepcopy(operation)
            if validated_commit_step is not None:
                if any(item["step_id"] == validated_commit_step["step_id"] for item in updated["steps"]):
                    _fail("duplicate_step", "The update graph commit journal step already exists.")
                updated["steps"].append(validated_commit_step)
            updated["phase"] = "committed"
            updated["commit_marker"] = True
            updated["updated_at"] = datetime.now(timezone.utc).isoformat()
            state["operations"] = self._upsert(state["operations"], _validate_operation(updated), "operation_id")
            self._write(state)
            return deepcopy(updated)

    def classify_recovery(self) -> list[dict[str, str]]:
        """Return deterministic recovery classifications without performing work."""
        classifications = {
            "planned": "safe_to_resume",
            "applying": "safe_to_compensate",
            "compensating": "resume_compensation",
            "committed": "committed_needs_follow_up",
            "activation_pending": "committed_needs_follow_up",
            "cleanup_pending": "committed_needs_follow_up",
            "complete": "complete",
            "failed": "manual_or_terminal",
            "blocked": "manual_or_terminal",
        }
        with self._lock:
            operations = self._read()["operations"]
            return [
                {"operation_id": item["operation_id"], "phase": item["phase"], "classification": classifications[item["phase"]]}
                for item in sorted(operations, key=lambda value: value["operation_id"])
            ]

    def prune_completed_operations(self, *, keep: int = 32) -> int:
        """Prune only completed journal entries with no pending work."""
        if type(keep) is not int or not 0 <= keep <= _MAX_OPERATIONS:
            _fail("invalid_prune_limit", "keep must be an integer between 0 and 256.")
        with self._lock:
            state = self._read()
            completed = sorted(
                (item for item in state["operations"] if item["phase"] == "complete" and not item["pending_work"]),
                key=lambda item: item["updated_at"],
                reverse=True,
            )
            retained_ids = {item["operation_id"] for item in completed[:keep]}
            before = len(state["operations"])
            state["operations"] = [
                item for item in state["operations"]
                if item["phase"] != "complete" or item["operation_id"] in retained_ids
            ]
            removed = before - len(state["operations"])
            if removed:
                self._write(state)
            return removed


__all__ = [
    "InstallationManagerStateError",
    "InstallationManagerStateStore",
    "default_installation_manager_state_path",
    "manager_graph_snapshot_digest",
]
