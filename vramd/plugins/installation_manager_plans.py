"""Pure, deterministic Installation Manager preview-plan builders.

Preview construction consumes explicit validated snapshots. It never writes
manager state, creates journal entries, accesses package files, or performs
provisioning or lifecycle actions.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from typing import Any, Mapping, Sequence

from .installation_manager_resolver import (
    ProviderResolutionError,
    resolve_provider_requirements,
)

_MAX_PLAN_BYTES = 256 * 1024
_SECRET_PARTS = ("password", "passwd", "secret", "api_key", "access_token", "refresh_token")
_SECRET_NAMES = {"token", "credentials", "authorization", "client_secret"}


class InstallationPlanError(ValueError):
    """An install preview cannot be constructed from the supplied snapshots."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _json_bytes(value: Any) -> bytes:
    try:
        encoded = json.dumps(
            value,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    except (TypeError, ValueError, RecursionError) as exc:
        raise InstallationPlanError("invalid_plan_input", "Preview inputs must be finite JSON data.") from exc
    if len(encoded) > _MAX_PLAN_BYTES:
        raise InstallationPlanError("plan_too_large", "Preview input or output exceeds 256 KiB.")
    return encoded


def canonical_json_digest(value: Mapping[str, Any]) -> str:
    """Return the state journal's canonical SHA-256 digest for a JSON object."""
    if not isinstance(value, Mapping):
        raise InstallationPlanError("invalid_plan_input", "Digest input must be a JSON object.")
    return hashlib.sha256(_json_bytes(dict(value))).hexdigest()


def _reject_secrets(value: Any, *, depth: int = 0) -> None:
    if depth > 32:
        raise InstallationPlanError("plan_too_deep", "Preview data exceeds the maximum nesting depth.")
    if isinstance(value, Mapping):
        for key, child in value.items():
            if not isinstance(key, str):
                raise InstallationPlanError("invalid_plan_input", "Preview object keys must be strings.")
            normalized = key.casefold().replace("-", "_")
            if any(part in normalized for part in _SECRET_PARTS) or normalized in _SECRET_NAMES:
                raise InstallationPlanError("secret_in_plan", "Preview data must not contain credentials or secret values.")
            _reject_secrets(child, depth=depth + 1)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _reject_secrets(child, depth=depth + 1)


def _stable_id(prefix: str, value: Mapping[str, Any]) -> str:
    return prefix + hashlib.sha256(_json_bytes(dict(value))).hexdigest()[:20]


def _consumer_identity(value: Mapping[str, Any]) -> dict[str, Any]:
    expected = {"plugin_id", "component_id", "instance_id"}
    if not isinstance(value, Mapping) or set(value) != expected:
        raise InstallationPlanError(
            "invalid_consumer",
            "Consumer identity must contain plugin_id, component_id, and instance_id.",
        )
    if (
        not isinstance(value["plugin_id"], str)
        or not value["plugin_id"]
        or not isinstance(value["component_id"], str)
        or not value["component_id"]
        or (value["instance_id"] is not None and (
            not isinstance(value["instance_id"], str) or not value["instance_id"]
        ))
    ):
        raise InstallationPlanError("invalid_consumer", "Consumer identity is invalid.")
    return dict(value)


def _package_source(value: Mapping[str, Any]) -> dict[str, Any]:
    expected = {"source_type", "canonical_source", "artifact", "sha256", "lock_reference"}
    if not isinstance(value, Mapping) or set(value) != expected:
        raise InstallationPlanError(
            "invalid_source_pin",
            "Package source pin must contain source_type, canonical_source, artifact, sha256, and lock_reference.",
        )
    source = dict(value)
    if source["source_type"] not in {"package-payload", "python-index", "upstream-release", "source-archive", "application"}:
        raise InstallationPlanError("invalid_source_pin", "Package source type is unsupported.")
    for key in ("canonical_source", "artifact", "lock_reference"):
        if source[key] is not None and (not isinstance(source[key], str) or not source[key] or len(source[key]) > 2048):
            raise InstallationPlanError("invalid_source_pin", f"{key} must be null or a non-empty bounded string.")
    digest = source["sha256"]
    if digest is not None and (
        not isinstance(digest, str) or len(digest) != 64
        or any(char not in "0123456789abcdef" for char in digest)
    ):
        raise InstallationPlanError("invalid_source_pin", "sha256 must be a lowercase SHA-256 digest or null.")
    if source["source_type"] in {"python-index", "upstream-release", "source-archive"} and any(
        source[key] is None for key in ("canonical_source", "artifact", "sha256")
    ):
        raise InstallationPlanError("invalid_source_pin", "Upstream sources require canonical source, artifact, and SHA-256.")
    return source


def build_install_preview_plan(
    *,
    package_id: str,
    package_version: str,
    component_id: str,
    requirements: Sequence[Mapping[str, Any]],
    provider_definitions: Sequence[Mapping[str, Any]],
    state_snapshot: Mapping[str, Any],
    consumer: Mapping[str, Any],
    package_source: Mapping[str, Any],
    application_capabilities: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build a deterministic install plan without changing any supplied state."""
    if not isinstance(package_id, str) or not package_id or not isinstance(package_version, str) or not package_version:
        raise InstallationPlanError("invalid_package_identity", "Package ID and version are required.")
    if not isinstance(component_id, str) or not component_id:
        raise InstallationPlanError("invalid_component_identity", "Component ID is required.")
    consumer_identity = _consumer_identity(consumer)
    if consumer_identity["plugin_id"] != package_id or consumer_identity["component_id"] != component_id:
        raise InstallationPlanError("consumer_target_mismatch", "Consumer identity must match the package and component being installed.")
    # Inspect untrusted source metadata for secret-bearing keys before enforcing
    # the exact source-pin shape, so the more important secret rejection is not
    # hidden by a generic unexpected-field error.
    _reject_secrets(package_source)
    source_pin = _package_source(package_source)

    inputs = {
        "package": {"plugin_id": package_id, "version": package_version, "component_id": component_id},
        "consumer": consumer_identity,
        "requirements": deepcopy(list(requirements)),
        "provider_definitions": deepcopy(list(provider_definitions)),
        "state_snapshot": deepcopy(dict(state_snapshot)),
        "package_source": source_pin,
        "application_capabilities": deepcopy(list(application_capabilities)),
    }
    _reject_secrets(inputs)
    input_digest = canonical_json_digest(inputs)

    try:
        resolution = resolve_provider_requirements(
            requirements=inputs["requirements"],
            provider_definitions=inputs["provider_definitions"],
            state_snapshot=inputs["state_snapshot"],
            consumer=consumer_identity,
            application_capabilities=inputs["application_capabilities"],
        )
    except ProviderResolutionError as exc:
        raise InstallationPlanError("resolution_failed", str(exc)) from exc

    proposed_providers: list[dict[str, Any]] = []
    proposed_resources: list[dict[str, Any]] = []
    proposed_edges: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    confirmations: list[dict[str, Any]] = []
    blocking_issues: list[dict[str, Any]] = []

    for item in resolution["resolutions"]:
        status = item["status"]
        if status in {"optional_missing"}:
            warnings.append({"code": status, "requirement_id": item["requirement_id"], "message": item["reason"]})
            continue
        if status == "reused":
            installation_id = item["selected_installation_id"]
            edge_seed = {
                "consumer": consumer_identity,
                "requirement_id": item["requirement_id"],
                "provider_installation_id": installation_id,
            }
            proposed_edges.append({
                "edge_id": _stable_id("edg_", edge_seed),
                "consumer": consumer_identity,
                "requirement_id": item["requirement_id"],
                "provider_id": item["provider_id"],
                "provider_installation_id": installation_id,
                "resource_id": None,
                "state": "staged",
                "action": "reuse",
            })
            continue
        if status == "provisioning_required":
            candidates = [
                definition for definition in item.get("provider_definitions", [])
                if definition.get("source_status") == "proposed"
            ]
            if len(candidates) != 1:
                blocking_issues.append({
                    "code": "provider_source_ambiguous" if candidates else "provider_source_unavailable",
                    "requirement_id": item["requirement_id"],
                    "provider_id": item["provider_id"],
                    "message": "A unique provider declaration from the package being installed is required to plan provisioning.",
                })
                continue
            definition = candidates[0]
            provider = definition["provider"]
            provisioning = provider["provisioning"]
            strategy = provisioning["strategy"]
            if strategy not in {"package-payload", "managed-service", "python-wheel-set"}:
                blocking_issues.append({
                    "code": "unsupported_strategy",
                    "requirement_id": item["requirement_id"],
                    "provider_id": item["provider_id"],
                    "message": "The declared provider provisioning strategy is not supported.",
                })
                continue
            provider_seed = {
                "package_id": package_id,
                "package_version": package_version,
                "component_id": definition["component_id"],
                "provider_id": provider["id"],
                "provider_version": provider["version"],
                "strategy": strategy,
            }
            installation_id = _stable_id("prv_", provider_seed)
            location_id = "providers/" + installation_id
            provider_source = deepcopy(source_pin)
            provider_source["artifact"] = provider_source["artifact"] or f"{package_id}@{package_version}"
            provider_source["lock_reference"] = provisioning.get("lockfile") or provider_source["lock_reference"]
            provider_plan = {
                "installation_id": installation_id,
                "provider_id": provider["id"],
                "provider_version": provider["version"],
                "kind": provider["kind"],
                "scope": provider["scope"],
                "coexistence": provider["coexistence"],
                "instances": deepcopy(provider.get("instances")),
                "provisioning": {
                    "strategy": strategy,
                    "lockfile": provisioning.get("lockfile"),
                },
                "location_id": location_id,
                "source": provider_source,
                "action": "provision",
                "supplier": {
                    "plugin_id": definition["plugin_id"],
                    "component_id": definition["component_id"],
                },
            }
            proposed_providers.append(provider_plan)
            resource_id = None
            if provider["kind"] == "python-runtime":
                resource_id = _stable_id("res_", {"installation_id": installation_id, "kind": "python-environment"})
                proposed_resources.append({
                    "resource_id": resource_id,
                    "provider_installation_id": installation_id,
                    "kind": "python-environment",
                    "location_id": location_id + "/environment",
                    "action": "create",
                })
            edge_seed = {
                "consumer": consumer_identity,
                "requirement_id": item["requirement_id"],
                "provider_installation_id": installation_id,
            }
            proposed_edges.append({
                "edge_id": _stable_id("edg_", edge_seed),
                "consumer": consumer_identity,
                "requirement_id": item["requirement_id"],
                "provider_id": item["provider_id"],
                "provider_installation_id": installation_id,
                "resource_id": resource_id,
                "state": "staged",
                "action": "provision",
            })
            confirmations.append({
                "code": "provision_provider",
                "requirement_id": item["requirement_id"],
                "provider_id": item["provider_id"],
                "message": "Provisioning this provider installs or creates a managed dependency resource.",
            })
            continue
        if item.get("blocking", False):
            blocking_issues.append({
                "code": status,
                "requirement_id": item["requirement_id"],
                "provider_id": item["provider_id"],
                "message": item["reason"],
            })
        else:
            warnings.append({"code": status, "requirement_id": item["requirement_id"], "message": item["reason"]})

    # Multiple requirements may share one newly provisioned provider.
    proposed_providers = list({
        value["installation_id"]: value for value in proposed_providers
    }.values())
    proposed_resources = list({
        value["resource_id"]: value for value in proposed_resources
    }.values())
    proposed_edges = list({
        value["edge_id"]: value for value in proposed_edges
    }.values())
    proposed_providers.sort(key=lambda value: value["installation_id"])
    proposed_resources.sort(key=lambda value: value["resource_id"])
    proposed_edges.sort(key=lambda value: value["edge_id"])
    warnings.sort(key=lambda value: (value["requirement_id"], value["code"]))
    confirmations.sort(key=lambda value: (value["requirement_id"], value["code"]))
    blocking_issues.sort(key=lambda value: (value["requirement_id"], value["code"]))

    body = {
        "plan_version": 1,
        "operation_type": "install",
        "package": {"plugin_id": package_id, "version": package_version},
        "target_consumer": consumer_identity,
        "component_id": component_id,
        "input_snapshot_digest": input_digest,
        "resolutions": deepcopy(resolution["resolutions"]),
        "proposed_provider_installations": proposed_providers,
        "proposed_resources": proposed_resources,
        "proposed_consumer_edges": proposed_edges,
        "warnings": warnings,
        "blocking_issues": blocking_issues,
        "confirmations": confirmations,
        "executable": not blocking_issues,
    }
    plan_digest = canonical_json_digest(body)
    result = {**body, "plan_digest": plan_digest}
    _json_bytes(result)
    return result


__all__ = [
    "InstallationPlanError",
    "build_install_preview_plan",
    "canonical_json_digest",
]
