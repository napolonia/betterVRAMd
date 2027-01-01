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
from .installation_manager_state import manager_graph_snapshot_digest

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

def operation_id_for_plan(plan: Mapping[str, Any]) -> str:
    """Return the stable journal operation identity for one immutable plan.

    The plan digest includes the package target, source pin, component inventory,
    provider proposals, and input manager-state snapshot. Repeating the same
    logical plan therefore resolves to the same operation identity.
    """
    if not isinstance(plan, Mapping):
        raise InstallationPlanError("invalid_plan_input", "Operation identity requires a plan object.")
    body = dict(plan)
    supplied_digest = body.pop("plan_digest", None)
    if (
        not isinstance(supplied_digest, str)
        or len(supplied_digest) != 64
        or any(char not in "0123456789abcdef" for char in supplied_digest)
        or canonical_json_digest(body) != supplied_digest
    ):
        raise InstallationPlanError("invalid_plan_digest", "Operation identity requires an intact canonical plan digest.")
    operation_type = body.get("operation_type")
    if operation_type not in {"install", "update", "remove", "repair", "create_instance", "remove_instance", "start", "stop"}:
        raise InstallationPlanError("invalid_operation_type", "Plan operation type is unsupported.")
    return _stable_id("op_", {"operation_type": operation_type, "plan_digest": supplied_digest})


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
            if strategy not in {"package-payload", "managed-service", "managed-service-archive", "python-wheel-set"}:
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
                "archive_sha256": (
                    provisioning.get("archive", {}).get("sha256")
                    if isinstance(provisioning.get("archive"), dict) else None
                ),
            }
            installation_id = _stable_id("prv_", provider_seed)
            if strategy == "package-payload":
                location_id = f"packages/{package_id}"
            elif strategy in {"managed-service", "managed-service-archive"}:
                location_id = f"services/{installation_id}"
            else:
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
                "provisioning": deepcopy(provisioning),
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
            elif provider["kind"] == "service":
                resource_id = _stable_id("res_", {"installation_id": installation_id, "kind": "service-instance"})
                proposed_resources.append({
                    "resource_id": resource_id,
                    "provider_installation_id": installation_id,
                    "kind": "service-instance",
                    "location_id": location_id,
                    "data_location_id": f"service-data/{installation_id}",
                    "config_location_id": f"service-config/{installation_id}",
                    "retention_policy": "retain",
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



def build_package_install_preview_plan(
    *,
    package_id: str,
    package_version: str,
    components: Sequence[Mapping[str, Any]],
    provider_definitions: Sequence[Mapping[str, Any]],
    state_snapshot: Mapping[str, Any],
    package_source: Mapping[str, Any],
    application_capabilities: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build one deterministic install plan covering every package component.

    Component plans share one manager-state snapshot. Proposed provider
    installations and resources are deduplicated across the package, while
    each component requirement retains its own staged consumer edge.
    """
    if not isinstance(components, Sequence) or isinstance(components, (str, bytes)) or not components:
        raise InstallationPlanError("invalid_components", "At least one package component is required.")
    normalized_components: list[dict[str, Any]] = []
    seen_components: set[str] = set()
    for raw in components:
        if not isinstance(raw, Mapping):
            raise InstallationPlanError("invalid_components", "Package components must be mappings.")
        component_id = raw.get("component_id")
        requirements = raw.get("requirements")
        instance_id = raw.get("instance_id")
        if not isinstance(component_id, str) or not component_id or component_id in seen_components:
            raise InstallationPlanError("invalid_components", "Package component identities must be unique non-empty strings.")
        if not isinstance(requirements, Sequence) or isinstance(requirements, (str, bytes)):
            raise InstallationPlanError("invalid_components", "Each component must provide a requirements sequence.")
        if instance_id is not None and (not isinstance(instance_id, str) or not instance_id):
            raise InstallationPlanError("invalid_components", "Component instance_id must be null or non-empty text.")
        seen_components.add(component_id)
        normalized_components.append({
            "component_id": component_id,
            "instance_id": instance_id,
            "requirements": deepcopy(list(requirements)),
        })
    normalized_components.sort(key=lambda item: item["component_id"])

    _reject_secrets({
        "package_id": package_id,
        "package_version": package_version,
        "components": normalized_components,
        "provider_definitions": provider_definitions,
        "state_snapshot": state_snapshot,
        "package_source": package_source,
        "application_capabilities": application_capabilities,
    })
    source_pin = _package_source(package_source)
    component_plans: list[dict[str, Any]] = []
    for component in normalized_components:
        consumer = {
            "plugin_id": package_id,
            "component_id": component["component_id"],
            "instance_id": component["instance_id"],
        }
        component_plans.append(build_install_preview_plan(
            package_id=package_id,
            package_version=package_version,
            component_id=component["component_id"],
            requirements=component["requirements"],
            provider_definitions=provider_definitions,
            state_snapshot=state_snapshot,
            consumer=consumer,
            package_source=source_pin,
            application_capabilities=application_capabilities,
        ))

    def merge_unique(plans: Sequence[Mapping[str, Any]], field: str, identity: str) -> list[dict[str, Any]]:
        merged: dict[str, dict[str, Any]] = {}
        for plan in plans:
            for record in plan[field]:
                key = record[identity]
                previous = merged.get(key)
                if previous is not None and previous != record:
                    raise InstallationPlanError(
                        "aggregate_plan_conflict",
                        f"Component plans disagree about shared {field} identity {key}.",
                    )
                merged[key] = deepcopy(record)
        return [merged[key] for key in sorted(merged)]

    proposed_providers = merge_unique(component_plans, "proposed_provider_installations", "installation_id")
    proposed_resources = merge_unique(component_plans, "proposed_resources", "resource_id")
    proposed_edges = merge_unique(component_plans, "proposed_consumer_edges", "edge_id")
    resolutions = [
        {
            "component_id": plan["component_id"],
            "consumer": deepcopy(plan["target_consumer"]),
            "requirements": deepcopy(plan["resolutions"]),
        }
        for plan in component_plans
    ]
    warnings = [
        {"component_id": plan["component_id"], **deepcopy(item)}
        for plan in component_plans for item in plan["warnings"]
    ]
    confirmations = [
        {"component_id": plan["component_id"], **deepcopy(item)}
        for plan in component_plans for item in plan["confirmations"]
    ]
    blocking_issues = [
        {"component_id": plan["component_id"], **deepcopy(item)}
        for plan in component_plans for item in plan["blocking_issues"]
    ]
    warnings.sort(key=lambda item: (item["component_id"], item["code"], item.get("requirement_id", "")))
    confirmations.sort(key=lambda item: (item["component_id"], item["code"], item.get("requirement_id", "")))
    blocking_issues.sort(key=lambda item: (item["component_id"], item["code"], item.get("requirement_id", "")))

    body = {
        "plan_version": 1,
        "operation_type": "install",
        "package": {"plugin_id": package_id, "version": package_version},
        "package_source": deepcopy(source_pin),
        "input_snapshot_digest": canonical_json_digest({
            "package": {"plugin_id": package_id, "version": package_version},
            "components": normalized_components,
            "provider_definitions": deepcopy(list(provider_definitions)),
            "state_snapshot": deepcopy(dict(state_snapshot)),
            "package_source": source_pin,
            "application_capabilities": deepcopy(list(application_capabilities)),
        }),
        "manager_graph_snapshot_digest": manager_graph_snapshot_digest(state_snapshot),
        "components": [
            {"component_id": item["component_id"], "instance_id": item["instance_id"]}
            for item in normalized_components
        ],
        "component_resolutions": resolutions,
        "proposed_provider_installations": proposed_providers,
        "proposed_resources": proposed_resources,
        "proposed_consumer_edges": proposed_edges,
        "warnings": warnings,
        "blocking_issues": blocking_issues,
        "confirmations": confirmations,
        "executable": all(plan["executable"] for plan in component_plans),
    }
    result = {**body, "plan_digest": canonical_json_digest(body)}
    _json_bytes(result)
    return result

def _active_reference_records(values: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for value in values:
        expected = {"reference_id", "provider_installation_id", "resource_id"}
        if not isinstance(value, Mapping) or set(value) != expected:
            raise InstallationPlanError(
                "invalid_active_reference",
                "Active references require reference_id, provider_installation_id, and resource_id.",
            )
        reference_id = value["reference_id"]
        provider_id = value["provider_installation_id"]
        resource_id = value["resource_id"]
        if not isinstance(reference_id, str) or not reference_id or len(reference_id) > 160:
            raise InstallationPlanError("invalid_active_reference", "Active reference identity is invalid.")
        if provider_id is None and resource_id is None:
            raise InstallationPlanError("invalid_active_reference", "An active reference must identify a provider or resource.")
        if provider_id is not None and (not isinstance(provider_id, str) or not provider_id):
            raise InstallationPlanError("invalid_active_reference", "Active provider installation identity is invalid.")
        if resource_id is not None and (not isinstance(resource_id, str) or not resource_id):
            raise InstallationPlanError("invalid_active_reference", "Active resource identity is invalid.")
        records.append(dict(value))
    records.sort(key=lambda item: (item["reference_id"], item["provider_installation_id"] or "", item["resource_id"] or ""))
    return records


def _provider_ownership_records(values: Sequence[Mapping[str, Any]]) -> dict[str, dict[str, Any]]:
    records: dict[str, dict[str, Any]] = {}
    for value in values:
        expected = {
            "provider_installation_id", "supplier_plugin_id",
            "supplier_component_id", "ownership",
        }
        if not isinstance(value, Mapping) or set(value) != expected:
            raise InstallationPlanError(
                "invalid_provider_ownership",
                "Provider ownership records require installation, supplier, and ownership fields.",
            )
        installation_id = value["provider_installation_id"]
        plugin_id = value["supplier_plugin_id"]
        component_id = value["supplier_component_id"]
        ownership = value["ownership"]
        if not isinstance(installation_id, str) or not installation_id:
            raise InstallationPlanError("invalid_provider_ownership", "Provider installation identity is invalid.")
        if not isinstance(plugin_id, str) or not plugin_id or not isinstance(component_id, str) or not component_id:
            raise InstallationPlanError("invalid_provider_ownership", "Provider supplier identity is invalid.")
        if ownership not in {"manager-owned", "package-owned", "unknown"}:
            raise InstallationPlanError("invalid_provider_ownership", "Provider ownership must be manager-owned, package-owned, or unknown.")
        if installation_id in records:
            raise InstallationPlanError("duplicate_provider_ownership", "Provider ownership contains duplicate installation identities.")
        records[installation_id] = dict(value)
    return records


def build_uninstall_preview_plan(
    *,
    package_id: str,
    state_snapshot: Mapping[str, Any],
    component_id: str | None = None,
    active_references: Sequence[Mapping[str, Any]] = (),
    provider_ownership: Sequence[Mapping[str, Any]] = (),
    data_policy: str = "retain",
) -> dict[str, Any]:
    """Preview removal of one package or component without changing manager state.

    Ownership and active-use facts are explicit caller snapshots. Missing
    supplier ownership is treated as unknown, never inferred from provider IDs
    or location tokens.
    """
    if not isinstance(package_id, str) or not package_id:
        raise InstallationPlanError("invalid_package_identity", "Package ID is required.")
    if component_id is not None and (not isinstance(component_id, str) or not component_id):
        raise InstallationPlanError("invalid_component_identity", "Component ID must be null or a non-empty string.")
    if not isinstance(data_policy, str) or data_policy not in {"retain", "delete"}:
        raise InstallationPlanError("invalid_data_policy", "Removal data policy must be 'retain' or 'delete'.")
    if not isinstance(state_snapshot, Mapping):
        raise InstallationPlanError("invalid_state_snapshot", "Manager state snapshot must be an object.")
    required = {"providers", "consumers", "resources", "user_intents"}
    if not required.issubset(state_snapshot) or any(not isinstance(state_snapshot[key], list) for key in required):
        raise InstallationPlanError("invalid_state_snapshot", "Manager state snapshot is missing required arrays.")
    active = _active_reference_records(active_references)
    ownership = _provider_ownership_records(provider_ownership)
    inputs = {
        "package_id": package_id,
        "component_id": component_id,
        "data_policy": data_policy,
        "state_snapshot": deepcopy(dict(state_snapshot)),
        "active_references": active,
        "provider_ownership": sorted(
            ownership.values(), key=lambda item: item["provider_installation_id"]
        ),
    }
    _reject_secrets(inputs)
    input_digest = canonical_json_digest(inputs)

    providers = {item["installation_id"]: item for item in state_snapshot["providers"]}
    resources = {item["resource_id"]: item for item in state_snapshot["resources"]}
    intents = {item["resource_id"]: item for item in state_snapshot["user_intents"]}
    edges = list(state_snapshot["consumers"])

    def targets_package(edge: Mapping[str, Any]) -> bool:
        identity = edge.get("consumer", {})
        return (
            identity.get("plugin_id") == package_id
            and (component_id is None or identity.get("component_id") == component_id)
        )

    released = [
        edge for edge in edges
        if targets_package(edge) and edge.get("state") == "committed"
    ]
    released_ids = {edge["edge_id"] for edge in released}
    remaining_edges = [edge for edge in edges if edge["edge_id"] not in released_ids]
    # Include providers implemented by the package even when the package
    # does not itself consume them. Removing a supplier package must account
    # for every remaining consumer of its package-owned provider payload.
    supplied_provider_ids = {
        provider_id
        for provider_id, record in ownership.items()
        if record["supplier_plugin_id"] == package_id
        and (component_id is None or record["supplier_component_id"] == component_id)
    }
    affected_provider_ids = sorted(
        {edge["provider_installation_id"] for edge in released} | supplied_provider_ids
    )
    released_edges = [
        {
            "edge_id": edge["edge_id"],
            "consumer": deepcopy(edge["consumer"]),
            "requirement_id": edge["requirement_id"],
            "provider_installation_id": edge["provider_installation_id"],
            "resource_id": edge["resource_id"],
            "action": "release",
        }
        for edge in sorted(released, key=lambda item: item["edge_id"])
    ]
    outstanding_edges = [
        {
            "edge_id": edge["edge_id"],
            "state": edge["state"],
            "consumer": deepcopy(edge["consumer"]),
            "action": "unchanged",
        }
        for edge in sorted(edges, key=lambda item: item["edge_id"])
        if targets_package(edge) and edge["state"] != "committed"
    ]

    active_provider_ids = {item["provider_installation_id"] for item in active if item["provider_installation_id"]}
    active_resource_ids = {item["resource_id"] for item in active if item["resource_id"]}
    provider_plans: list[dict[str, Any]] = []
    resource_plans: list[dict[str, Any]] = []
    blocking_issues: list[dict[str, Any]] = []
    warnings: list[dict[str, Any]] = []
    if outstanding_edges:
        warnings.append({
            "code": "target_edges_not_committed",
            "edge_ids": sorted(item["edge_id"] for item in outstanding_edges),
            "message": "Staged or pending-removal edges are not released by this preview and remain unchanged.",
        })

    for provider_id in affected_provider_ids:
        provider = providers.get(provider_id)
        if provider is None:
            blocking_issues.append({
                "code": "provider_missing",
                "provider_installation_id": provider_id,
                "message": "A released consumer edge references a missing provider installation.",
            })
            continue
        remaining = [
            edge for edge in remaining_edges
            if edge["provider_installation_id"] == provider_id
        ]
        ownership_record = ownership.get(provider_id)
        supplier_is_target = bool(
            ownership_record and ownership_record["supplier_plugin_id"] == package_id
            and (component_id is None or ownership_record["supplier_component_id"] == component_id)
        )
        ownership_status = ownership_record["ownership"] if ownership_record else "unknown"
        active_use = provider_id in active_provider_ids
        active_target_use = any(
            item["provider_installation_id"] == provider_id
            and item["reference_id"].startswith(f"integration:{package_id}/")
            and (
                component_id is None
                or item["reference_id"].startswith(f"integration:{package_id}/{component_id}:")
            )
            for item in active
        )
        if active_target_use:
            blocking_issues.append({
                "code": "consumer_active_use",
                "provider_installation_id": provider_id,
                "message": "An Integration component from the package is actively using a Service; finish that operation before uninstalling its package.",
            })
        if remaining:
            action = "retain_shared"
            if ownership_record is None or ownership_status == "unknown" or (
                supplier_is_target and ownership_status != "manager-owned"
            ):
                ownership_unknown = ownership_record is None or ownership_status == "unknown"
                blocking_issues.append({
                    "code": "supplier_ownership_unproven" if ownership_unknown else "provider_payload_package_owned",
                    "provider_installation_id": provider_id,
                    "remaining_consumer_edge_ids": sorted(edge["edge_id"] for edge in remaining),
                    "message": (
                        "Other consumers still require this provider, but its supplying package and independent ownership cannot be proven from the supplied snapshot."
                        if ownership_unknown
                        else "Other consumers still require a provider implementation owned by the package being removed."
                    ),
                })
                action = "blocked_supplier_ownership"
        elif active_use:
            action = "defer_active_use"
            if supplier_is_target or ownership_status == "unknown":
                blocking_issues.append({
                    "code": "supplier_provider_active_use",
                    "provider_installation_id": provider_id,
                    "message": "The package may supply a provider that is still in active use; stop the consumer before removing its package payload.",
                })
        elif provider["lifecycle_state"] in {"removing", "cleanup_pending"}:
            action = "defer_existing_lifecycle"
        elif provider["lifecycle_state"] != "installed":
            action = "blocked_provider_state"
            blocking_issues.append({
                "code": "provider_not_installed",
                "provider_installation_id": provider_id,
                "message": "The provider installation is not in an installed state and cannot be treated as ordinary uninstall cleanup.",
            })
        elif (
            ownership_record is not None
            and ownership_status == "package-owned"
            and not supplier_is_target
        ):
            # Releasing the last consumer edge does not transfer ownership of
            # another installed package's provider to this consumer package.
            # Keep the provider declaration available for future consumers.
            action = "retain_supplier_package"
        else:
            action = "cleanup_eligible"

        provider_resource_ids = sorted(
            resource_id for resource_id, resource in resources.items()
            if resource["provider_installation_id"] == provider_id
        )
        provider_plans.append({
            "provider_installation_id": provider_id,
            "provider_id": provider["provider_id"],
            "provider_version": provider["provider_version"],
            "lifecycle_state": provider["lifecycle_state"],
            "remaining_consumer_edge_ids": sorted(edge["edge_id"] for edge in remaining),
            "shared": bool(remaining),
            "supplier_plugin_id": ownership_record["supplier_plugin_id"] if ownership_record else None,
            "supplier_component_id": ownership_record["supplier_component_id"] if ownership_record else None,
            "supplier_ownership": ownership_status,
            "active_use": active_use,
            "resource_ids": provider_resource_ids,
            "action": action,
        })

    # Include resources directly bound to released edges, even if they do not
    # carry a provider_installation_id in a future state representation.
    affected_resource_ids = {
        resource_id for resource_id, resource in resources.items()
        if resource["provider_installation_id"] in affected_provider_ids
    }
    affected_resource_ids.update(edge["resource_id"] for edge in released if edge["resource_id"])
    for resource_id in sorted(affected_resource_ids):
        resource = resources.get(resource_id)
        if resource is None:
            blocking_issues.append({
                "code": "resource_missing",
                "resource_id": resource_id,
                "message": "A released consumer edge references a missing managed resource.",
            })
            continue
        remaining = [
            edge for edge in remaining_edges
            if edge.get("resource_id") == resource_id
            or edge["provider_installation_id"] == resource["provider_installation_id"]
        ]
        active_use = resource_id in active_resource_ids or (
            resource["provider_installation_id"] is not None
            and resource["provider_installation_id"] in active_provider_ids
        )
        intent = intents.get(resource_id)
        retention = resource["retention_policy"]
        reason = None
        if remaining:
            action, reason = "retain_shared", "remaining_consumer_reference"
        elif active_use:
            action, reason = "defer_cleanup", "active_use"
        elif resource["cleanup_state"] == "blocked":
            action, reason = "cleanup_blocked", "existing_cleanup_block"
        elif resource["cleanup_state"] == "pending":
            action, reason = "cleanup_deferred", "cleanup_already_pending"
        elif retention == "retain":
            action, reason = "retain", "retention_policy"
        elif retention == "user_choice" and intent is None:
            action, reason = "cleanup_blocked", "retention_choice_missing"
            blocking_issues.append({
                "code": "retention_choice_missing",
                "resource_id": resource_id,
                "message": "The resource requires an explicit user retention choice; no intent record exists.",
            })
        elif retention == "user_choice" and intent["retain_data"]:
            action, reason = "retain", "user_retained"
        else:
            action, reason = "cleanup_eligible", "unreferenced_and_not_retained"

        resource_plans.append({
            "resource_id": resource_id,
            "kind": resource["kind"],
            "provider_installation_id": resource["provider_installation_id"],
            "location_id": resource["location_id"],
            "data_location_id": resource["data_location_id"],
            "config_location_id": resource["config_location_id"],
            "retention_policy": retention,
            "user_retain_data": intent["retain_data"] if intent else None,
            "remaining_consumer_edge_ids": sorted(edge["edge_id"] for edge in remaining),
            "active_use": active_use,
            "action": action,
            "reason": reason,
        })

    # A provider record cannot be removed while a retained manager resource
    # still points to it; keep the ownership record until a later cleanup plan.
    resource_actions = {item["resource_id"]: item["action"] for item in resource_plans}
    for item in provider_plans:
        ownership_record = ownership.get(item["provider_installation_id"])
        package_owned_supplier = bool(
            ownership_record
            and ownership_record["supplier_plugin_id"] == package_id
            and ownership_record["ownership"] in {"package-owned", "unknown"}
            and (component_id is None or ownership_record["supplier_component_id"] == component_id)
        )
        if (
            item["action"] == "cleanup_eligible"
            and not package_owned_supplier
            and any(
                resource_actions.get(resource_id) in {"retain", "retain_shared", "defer_cleanup", "cleanup_deferred", "cleanup_blocked"}
                for resource_id in item["resource_ids"]
            )
        ):
            item["action"] = "retain_for_resource"

    package_content = {
        "package_payload": "remove_with_package",
        "package_configuration": "delegate_to_existing_configuration_store_lifecycle",
        "manager_owned_provider_resources": "apply_individual_resource_decisions",
    }
    released_edges.sort(key=lambda item: item["edge_id"])
    provider_plans.sort(key=lambda item: item["provider_installation_id"])
    resource_plans.sort(key=lambda item: item["resource_id"])
    blocking_issues.sort(key=lambda item: (item.get("provider_installation_id", ""), item.get("resource_id", ""), item["code"]))
    warnings.sort(key=lambda item: item["code"])

    body = {
        "plan_version": 1,
        "operation_type": "remove",
        "target": {"plugin_id": package_id, "component_id": component_id},
        "data_policy": data_policy,
        "input_snapshot_digest": input_digest,
        "released_consumer_edges": released_edges,
        "unchanged_target_edges": outstanding_edges,
        "provider_decisions": provider_plans,
        "resource_decisions": resource_plans,
        "package_owned_content": package_content,
        "blocking_issues": blocking_issues,
        "warnings": warnings,
        "executable": not blocking_issues,
    }
    plan_digest = canonical_json_digest(body)
    result = {**body, "plan_digest": plan_digest}
    _json_bytes(result)
    return result



def build_package_update_preview_plan(
    *,
    package_id: str,
    state_snapshot: Mapping[str, Any],
    removal_plan: Mapping[str, Any],
    replacement_install_plan: Mapping[str, Any],
) -> dict[str, Any]:
    """Combine removal and replacement previews into one immutable update plan.

    The replacement install preview must be built against a graph snapshot in
    which the target package's old consumer edges have been excluded. Shared
    providers remain in that snapshot and are therefore reused by the new plan.
    """
    if not isinstance(package_id, str) or not package_id:
        raise InstallationPlanError("invalid_package_identity", "Package ID is required.")
    if not isinstance(state_snapshot, Mapping):
        raise InstallationPlanError("invalid_state_snapshot", "Manager state snapshot must be an object.")
    required = {"providers", "consumers", "resources", "user_intents"}
    if not required.issubset(state_snapshot) or any(not isinstance(state_snapshot[key], list) for key in required):
        raise InstallationPlanError("invalid_state_snapshot", "Manager state snapshot is missing required arrays.")
    if not isinstance(removal_plan, Mapping) or not isinstance(replacement_install_plan, Mapping):
        raise InstallationPlanError("invalid_update_inputs", "Update requires removal and replacement install previews.")
    if (
        removal_plan.get("operation_type") != "remove"
        or removal_plan.get("target") != {"plugin_id": package_id, "component_id": None}
    ):
        raise InstallationPlanError("update_removal_mismatch", "Removal preview must target the complete package being updated.")
    replacement_package = replacement_install_plan.get("package")
    if (
        replacement_install_plan.get("operation_type") != "install"
        or not isinstance(replacement_package, Mapping)
        or replacement_package.get("plugin_id") != package_id
    ):
        raise InstallationPlanError("update_replacement_mismatch", "Replacement install preview must target the same package.")
    if removal_plan.get("executable") is not True or replacement_install_plan.get("executable") is not True:
        details = []
        for label, preview in (
            ("removal", removal_plan),
            ("replacement", replacement_install_plan),
        ):
            if preview.get("executable") is True:
                continue
            issues = preview.get("blocking_issues", [])
            for issue in issues[:8]:
                if not isinstance(issue, Mapping):
                    continue
                parts = [str(issue.get("code", "unknown_blocker"))]
                for field in ("component_id", "requirement_id", "provider_id", "provider_installation_id", "resource_id"):
                    value = issue.get(field)
                    if isinstance(value, str) and value:
                        parts.append(f"{field}={value}")
                message = issue.get("message")
                if isinstance(message, str) and message:
                    parts.append(message)
                details.append(f"{label}: " + "; ".join(parts)[:384])
        suffix = "; ".join(details) if details else (
            "The preview did not provide structured blocker details."
        )
        if len(details) > 8:
            suffix += f"; and {len(details) - 8} more"
        raise InstallationPlanError(
            "update_plan_blocked",
            "Package update preview is not executable: " + suffix,
        )

    providers = {item["installation_id"]: item for item in state_snapshot["providers"]}
    resources = {item["resource_id"]: item for item in state_snapshot["resources"]}
    intents = {item["resource_id"]: item for item in state_snapshot["user_intents"]}
    remove_edges = sorted(
        item["edge_id"] for item in removal_plan.get("released_consumer_edges", [])
    )
    released_edge_ids = set(remove_edges)
    released_edges = {
        item["edge_id"]: item
        for item in state_snapshot["consumers"]
        if isinstance(item, Mapping) and item.get("edge_id") in released_edge_ids
    }
    remove_providers = sorted(
        item["provider_installation_id"]
        for item in removal_plan.get("provider_decisions", [])
        if item.get("action") == "cleanup_eligible"
        and item.get("supplier_plugin_id") != package_id
    )
    # A provider implemented by the package itself is removed with its old
    # package payload when no remaining consumers or resources need it.
    for decision in removal_plan.get("provider_decisions", []):
        provider_id = decision["provider_installation_id"]
        ownership = decision.get("supplier_plugin_id") == package_id
        if ownership and decision.get("action") == "cleanup_eligible":
            remove_providers.append(provider_id)
    remove_providers = sorted(set(remove_providers))
    detach_resources = sorted(
        item["resource_id"] for item in removal_plan.get("resource_decisions", [])
        if item.get("action") == "retain"
        and item.get("provider_installation_id") in remove_providers
    )
    remove_resources = sorted(
        item["resource_id"] for item in removal_plan.get("resource_decisions", [])
        if item.get("action") == "cleanup_eligible"
    )
    remove_intents = sorted(
        resource_id for resource_id in set(remove_resources) | set(detach_resources)
        if resource_id in intents
    )

    replacement_providers = deepcopy(replacement_install_plan.get("proposed_provider_installations", []))
    replacement_resources = deepcopy(replacement_install_plan.get("proposed_resources", []))
    replacement_edges = deepcopy(replacement_install_plan.get("proposed_consumer_edges", []))
    if not all(isinstance(value, list) for value in (replacement_providers, replacement_resources, replacement_edges)):
        raise InstallationPlanError("invalid_update_replacement", "Replacement graph proposals are malformed.")
    old_edge_ids = set(remove_edges)
    old_provider_ids = set(remove_providers)
    old_resource_ids = set(remove_resources) | set(detach_resources)

    # Consumer-edge IDs describe a logical binding, not a package version.
    # When the replacement resolves an unchanged requirement to the same
    # provider/resource, retain the committed edge rather than removing it and
    # staging a duplicate with the same deterministic identity.
    retained_edge_ids = set()
    replacement_edges_to_stage = []
    for replacement_edge in replacement_edges:
        edge_id = replacement_edge.get("edge_id")
        previous_edge = released_edges.get(edge_id)
        if previous_edge is None:
            replacement_edges_to_stage.append(replacement_edge)
            continue
        identity_fields = (
            "consumer",
            "requirement_id",
            "provider_id",
            "provider_installation_id",
            "resource_id",
        )
        if any(previous_edge.get(field) != replacement_edge.get(field) for field in identity_fields):
            raise InstallationPlanError(
                "update_identity_conflict",
                "Replacement consumer edge identity collides with a released edge that has different binding details.",
            )
        retained_edge_ids.add(edge_id)
    remove_edges = sorted(old_edge_ids - retained_edge_ids)
    replacement_edges = replacement_edges_to_stage
    if any(item.get("installation_id") in old_provider_ids for item in replacement_providers):
        raise InstallationPlanError("update_identity_conflict", "Replacement provider identities collide with removed providers.")
    if any(item.get("resource_id") in old_resource_ids for item in replacement_resources):
        raise InstallationPlanError("update_identity_conflict", "Replacement resource identities collide with removed resources.")

    input_snapshot_digest = canonical_json_digest({
        "package_id": package_id,
        "state_snapshot": deepcopy(dict(state_snapshot)),
        "removal_plan_digest": removal_plan.get("plan_digest"),
        "replacement_plan_digest": replacement_install_plan.get("plan_digest"),
    })
    body = {
        "plan_version": 1,
        "operation_type": "update",
        "package": deepcopy(dict(replacement_package)),
        "package_source": deepcopy(replacement_install_plan.get("package_source")),
        "manager_graph_snapshot_digest": manager_graph_snapshot_digest(state_snapshot),
        "input_snapshot_digest": input_snapshot_digest,
        "remove_consumer_edge_ids": remove_edges,
        "remove_provider_installation_ids": remove_providers,
        "remove_resource_ids": remove_resources,
        "detach_resource_ids": detach_resources,
        "remove_user_intent_resource_ids": remove_intents,
        "proposed_provider_installations": replacement_providers,
        "proposed_resources": replacement_resources,
        "proposed_consumer_edges": replacement_edges,
        "component_resolutions": deepcopy(replacement_install_plan.get("component_resolutions", [])),
        "warnings": deepcopy(removal_plan.get("warnings", [])) + deepcopy(replacement_install_plan.get("warnings", [])),
        "blocking_issues": [],
        "executable": True,
    }
    result = {**body, "plan_digest": canonical_json_digest(body)}
    _reject_secrets(result)
    _json_bytes(result)
    return result


__all__ = [
    "InstallationPlanError",
    "build_install_preview_plan",
    "build_package_install_preview_plan",
    "build_package_update_preview_plan",
    "build_uninstall_preview_plan",
    "canonical_json_digest",
]
