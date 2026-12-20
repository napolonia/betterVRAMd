"""Pure provider compatibility and installed-provider resolution.

Inputs are validated manifest declarations and an Installation Manager state
snapshot. This module deliberately performs no discovery, persistence,
provisioning, filesystem access, or runtime lifecycle work.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
import re
from typing import Any

_VERSION = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)
_CLAUSE = re.compile(r"^(>=|<=|>|<|=)(.+)$")
_PROVIDER_KINDS = frozenset({"integration", "service", "python-runtime"})
_REQUIREMENT_KINDS = _PROVIDER_KINDS | {"application-capability"}
_SCOPES = frozenset({"package", "service-instance", "provider-isolated", "application"})
_ELIGIBLE_VERIFICATION = frozenset({"verified", "not_required"})


class ProviderResolutionError(ValueError):
    """Raised when resolver inputs are not valid snapshots."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _version_parts(value: str) -> tuple[tuple[int, int, int], tuple[str, ...] | None]:
    match = _VERSION.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise ProviderResolutionError("invalid_version", "Provider versions must be valid SemVer values.")
    release = (int(match.group(1)), int(match.group(2)), int(match.group(3)))
    prerelease = tuple(match.group(4).split(".")) if match.group(4) is not None else None
    return release, prerelease


def compare_versions(left: str, right: str) -> int:
    """Compare two SemVer values, ignoring build metadata as SemVer requires."""
    left_release, left_pre = _version_parts(left)
    right_release, right_pre = _version_parts(right)
    if left_release != right_release:
        return (left_release > right_release) - (left_release < right_release)
    if left_pre is None or right_pre is None:
        if left_pre is None and right_pre is None:
            return 0
        return 1 if left_pre is None else -1
    for a, b in zip(left_pre, right_pre):
        if a == b:
            continue
        a_numeric, b_numeric = a.isdigit(), b.isdigit()
        if a_numeric and b_numeric:
            return (int(a) > int(b)) - (int(a) < int(b))
        if a_numeric != b_numeric:
            return -1 if a_numeric else 1
        return (a > b) - (a < b)
    return (len(left_pre) > len(right_pre)) - (len(left_pre) < len(right_pre))


def version_satisfies(version: str, version_range: str) -> bool:
    """Evaluate the manifest's AND-only, one-to-four-clause SemVer range."""
    _version_parts(version)
    if not isinstance(version_range, str) or not version_range or len(version_range) > 256:
        raise ProviderResolutionError("invalid_version_range", "Version range is invalid.")
    clauses = version_range.split(" ")
    if len(clauses) > 4 or any(not clause for clause in clauses) or " ".join(clauses) != version_range:
        raise ProviderResolutionError("invalid_version_range", "Version range is invalid.")
    seen: set[str] = set()
    for clause in clauses:
        match = _CLAUSE.fullmatch(clause)
        if match is None:
            raise ProviderResolutionError("invalid_version_range", "Version range is invalid.")
        operator, expected = match.groups()
        if operator in seen:
            raise ProviderResolutionError("invalid_version_range", "Version range repeats a comparator.")
        seen.add(operator)
        comparison = compare_versions(version, expected)
        if not {
            "=": comparison == 0,
            ">": comparison > 0,
            ">=": comparison >= 0,
            "<": comparison < 0,
            "<=": comparison <= 0,
        }[operator]:
            return False
    return True


def _identity(value: Any) -> dict[str, Any]:
    if not isinstance(value, Mapping) or set(value) != {"plugin_id", "component_id", "instance_id"}:
        raise ProviderResolutionError("invalid_consumer", "Consumer identity must contain plugin_id, component_id, and instance_id.")
    if not isinstance(value["plugin_id"], str) or not value["plugin_id"]:
        raise ProviderResolutionError("invalid_consumer", "Consumer plugin_id is invalid.")
    if not isinstance(value["component_id"], str) or not value["component_id"]:
        raise ProviderResolutionError("invalid_consumer", "Consumer component_id is invalid.")
    if value["instance_id"] is not None and (not isinstance(value["instance_id"], str) or not value["instance_id"]):
        raise ProviderResolutionError("invalid_consumer", "Consumer instance_id is invalid.")
    return dict(value)


def _definition_records(definitions: Sequence[Mapping[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    grouped: dict[str, list[dict[str, Any]]] = {}
    for item in definitions:
        if not isinstance(item, Mapping):
            raise ProviderResolutionError("invalid_provider_definitions", "Provider definitions must be mappings.")
        source_status = item.get("status", "installed")
        if source_status not in {"installed", "proposed"}:
            continue
        plugin_id, component_id = item.get("plugin_id"), item.get("component_id")
        provides = item.get("provides")
        if not isinstance(plugin_id, str) or not isinstance(component_id, str) or not isinstance(provides, list):
            raise ProviderResolutionError("invalid_provider_definitions", "Each provider definition requires plugin_id, component_id, and provides.")
        for provider in provides:
            if not isinstance(provider, Mapping):
                raise ProviderResolutionError("invalid_provider_definitions", "Provider declarations must be mappings.")
            pid = provider.get("id")
            if not isinstance(pid, str):
                raise ProviderResolutionError("invalid_provider_definitions", "Provider declaration has no valid id.")
            grouped.setdefault(pid, []).append({
                "plugin_id": plugin_id,
                "component_id": component_id,
                "source_status": source_status,
                "provider": deepcopy(dict(provider)),
            })
    for values in grouped.values():
        values.sort(key=lambda item: (
            item["provider"]["version"], item["plugin_id"], item["component_id"]
        ))
    return grouped


def _provider_contract_matches(installation: Mapping[str, Any], definition: Mapping[str, Any]) -> bool:
    provider = definition["provider"]
    installed_provisioning = installation.get("provisioning")
    declared_provisioning = provider.get("provisioning")
    if not isinstance(installed_provisioning, Mapping) or not isinstance(declared_provisioning, Mapping):
        return False
    installed_contract = dict(installed_provisioning)
    declared_contract = dict(declared_provisioning)
    # The state schema normalizes an omitted Integration lockfile to null.
    # Drop null optional fields before comparing the actual provisioning
    # contract, while retaining archive pins and generated-file declarations.
    for contract in (installed_contract, declared_contract):
        for key in tuple(contract):
            if contract[key] is None:
                contract.pop(key)
    return (
        installation["provider_id"] == provider["id"]
        and installation["provider_version"] == provider["version"]
        and installation["kind"] == provider["kind"]
        and installation["scope"] == provider["scope"]
        and installation["coexistence"] == provider["coexistence"]
        and installation["instances"] == provider.get("instances")
        # Provisioning is part of the installed provider contract. Comparing
        # only the strategy allowed stale archive sources to be reused after a
        # package update changed its pinned archive or generated source files.
        and installed_contract == declared_contract
    )


def resolve_provider_requirements(
    *,
    requirements: Sequence[Mapping[str, Any]],
    provider_definitions: Sequence[Mapping[str, Any]],
    state_snapshot: Mapping[str, Any],
    consumer: Mapping[str, Any],
    application_capabilities: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Resolve requirements against installed provider definitions and state.

    A candidate is reused only when its manager record is installed, verified
    (or explicitly not requiring verification), and exactly agrees with an
    installed manifest declaration. Multiple viable installations are reported
    as ambiguous rather than selected arbitrarily.
    """
    consumer_identity = _identity(consumer)
    if not isinstance(state_snapshot, Mapping):
        raise ProviderResolutionError("invalid_state_snapshot", "Manager state snapshot must be a mapping.")
    required_collections = {"providers", "consumers", "resources", "user_intents"}
    if not required_collections.issubset(state_snapshot):
        raise ProviderResolutionError("invalid_state_snapshot", "Manager state snapshot is missing required collections.")
    for key in required_collections:
        if not isinstance(state_snapshot[key], list):
            raise ProviderResolutionError("invalid_state_snapshot", f"Manager state collection {key} must be an array.")

    definitions_by_id = _definition_records(provider_definitions)
    installations = list(state_snapshot["providers"])
    edges = [edge for edge in state_snapshot["consumers"] if edge.get("state") == "committed"]
    reference_edges = [
        edge for edge in state_snapshot["consumers"]
        if edge.get("state") in {"staged", "committed", "pending_removal"}
    ]
    results: list[dict[str, Any]] = []

    for requirement in requirements:
        if not isinstance(requirement, Mapping):
            raise ProviderResolutionError("invalid_requirement", "Requirements must be mappings.")
        rid, pid = requirement.get("id"), requirement.get("provider")
        kind, version_range = requirement.get("kind"), requirement.get("version")
        scopes, selection = requirement.get("scopes"), requirement.get("selection")
        optional = requirement.get("optional", False)
        expected_scope = {
            "integration": "package",
            "service": "service-instance",
            "python-runtime": "provider-isolated",
            "application-capability": "application",
        }.get(kind)
        if (
            not isinstance(rid, str) or not rid
            or not isinstance(pid, str) or not pid
            or kind not in _REQUIREMENT_KINDS
            or not isinstance(scopes, list) or not scopes
            or any(scope not in _SCOPES for scope in scopes)
            or expected_scope not in scopes
            or selection not in {"reuse-compatible", "dedicated", "user-selected"}
            or (kind == "application-capability" and selection != "reuse-compatible")
            or type(optional) is not bool
        ):
            raise ProviderResolutionError("invalid_requirement", "Requirement does not match the normalized manifest contract.")
        _version_parts("0.0.0")
        # Validate the range even when no candidates exist.
        version_satisfies("0.0.0", version_range)

        if kind == "application-capability":
            matches = []
            for capability in application_capabilities:
                if not isinstance(capability, Mapping):
                    raise ProviderResolutionError("invalid_application_capabilities", "Application capability entries must be mappings.")
                if (
                    capability.get("id") == pid
                    and capability.get("kind") == kind
                    and capability.get("scope") == "application"
                    and isinstance(capability.get("version"), str)
                    and version_satisfies(capability["version"], version_range)
                ):
                    matches.append(dict(capability))
            if len(matches) == 1:
                status, reason = "matched_external_unbound", "Capability is available, but this slice has no persisted application-capability edge representation."
            elif len(matches) > 1:
                status, reason = "ambiguous", "More than one application capability definition matches this requirement."
            else:
                status, reason = ("optional_missing", "Optional application capability is not registered.") if optional else ("missing", "Required application capability is not registered.")
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": status, "selected_installation_id": None,
                "candidate_installation_ids": [], "optional": optional,
                "blocking": not optional,
                "reason": reason,
                "application_capability": matches[0] if len(matches) == 1 else None,
            })
            continue

        existing_bindings = [
            edge for edge in edges
            if edge.get("consumer") == consumer_identity
            and edge.get("requirement_id") == rid
        ]
        if len(existing_bindings) > 1:
            raise ProviderResolutionError("invalid_state_snapshot", "A consumer requirement has multiple committed provider bindings.")
        if existing_bindings:
            existing_edge = existing_bindings[0]
            existing_installation = next(
                (
                    item for item in installations
                    if item.get("installation_id") == existing_edge.get("provider_installation_id")
                ),
                None,
            )
            if existing_edge.get("provider_id") != pid:
                status = "existing_binding_mismatch"
                reason = "The committed binding uses a different provider ID; automatic rebinding is not permitted."
            elif (
                existing_installation is not None
                and existing_installation.get("provider_id") == pid
                and existing_installation.get("kind") == kind
                and existing_installation.get("scope") in scopes
                and existing_installation.get("lifecycle_state") == "installed"
                and existing_installation.get("verification_status") in _ELIGIBLE_VERIFICATION
                and version_satisfies(existing_installation["provider_version"], version_range)
                and (
                    selection != "dedicated"
                    or (existing_installation.get("instances") or {}).get("sharing") == "dedicated"
                )
            ):
                results.append({
                    "requirement_id": rid, "provider_id": pid, "kind": kind,
                    "status": "reused", "selected_installation_id": existing_installation["installation_id"],
                    "candidate_installation_ids": [existing_installation["installation_id"]],
                    "resource_id": existing_edge.get("resource_id"),
                    "existing_binding": True,
                    "optional": optional, "blocking": False,
                    "reason": "The existing committed consumer binding remains compatible and is preserved.",
                })
                continue
            else:
                status = "existing_binding_unavailable"
                reason = "The existing committed provider binding is no longer available or compatible; it will not be silently replaced."
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": status, "selected_installation_id": None,
                "candidate_installation_ids": [existing_edge.get("provider_installation_id")],
                "existing_binding": True,
                "optional": optional, "blocking": True, "reason": reason,
            })
            continue

        all_definitions = definitions_by_id.get(pid, [])
        kind_definitions = [
            item for item in all_definitions if item["provider"]["kind"] == kind
        ]
        version_definitions = [
            item for item in kind_definitions
            if version_satisfies(item["provider"]["version"], version_range)
        ]
        definitions = [
            item for item in version_definitions
            if item["provider"]["scope"] in scopes
        ]
        contracts_by_version: dict[str, set[tuple[Any, ...]]] = {}
        suppliers_by_version: dict[str, set[tuple[str, str]]] = {}
        for item in version_definitions:
            provider = item["provider"]
            contract = (
                provider["kind"], provider["scope"], provider["coexistence"],
                repr(provider.get("instances")), repr(provider.get("provisioning")),
            )
            contracts_by_version.setdefault(provider["version"], set()).add(contract)
            suppliers_by_version.setdefault(provider["version"], set()).add(
                (item["plugin_id"], item["component_id"])
            )
        if (
            any(len(contracts) > 1 for contracts in contracts_by_version.values())
            or any(len(suppliers) > 1 for suppliers in suppliers_by_version.values())
        ):
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": "definition_conflict", "selected_installation_id": None,
                "candidate_installation_ids": [], "optional": optional,
                "blocking": not optional,
                "reason": "Provider declarations conflict or their supplying package ownership is ambiguous for the same provider identity and version.",
            })
            continue

        expected_strategies = {
            "integration": {"package-payload"},
            "service": {"managed-service", "managed-service-archive"},
            "python-runtime": {"python-wheel-set"},
        }
        unsupported_definitions = [
            item for item in definitions
            if not isinstance(item["provider"].get("provisioning"), Mapping)
            or item["provider"]["provisioning"].get("strategy") not in expected_strategies[kind]
        ]
        if unsupported_definitions:
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": "unsupported_strategy", "selected_installation_id": None,
                "candidate_installation_ids": [], "optional": optional,
                "blocking": not optional,
                "reason": "The provider declares a provisioning strategy unsupported for its provider kind.",
            })
            continue

        matching_definitions = [
            definition for definition in definitions
            if definition["source_status"] == "installed"
            and any(
                installation.get("provider_id") == pid
                and installation.get("lifecycle_state") == "installed"
                and installation.get("verification_status") in _ELIGIBLE_VERIFICATION
                and _provider_contract_matches(installation, definition)
                for installation in installations
            )
        ]
        eligible: list[tuple[Mapping[str, Any], Mapping[str, Any]]] = []
        for installation in installations:
            if installation.get("provider_id") != pid:
                continue
            if installation.get("lifecycle_state") != "installed" or installation.get("verification_status") not in _ELIGIBLE_VERIFICATION:
                continue
            for definition in matching_definitions:
                provider = definition["provider"]
                if not _provider_contract_matches(installation, definition):
                    continue
                if provider["kind"] != kind or provider["scope"] not in scopes:
                    continue
                if not version_satisfies(installation["provider_version"], version_range):
                    continue
                instance_policy = provider.get("instances") or {}
                if selection == "dedicated" and instance_policy.get("sharing") != "dedicated":
                    continue
                existing_edges = [
                    edge for edge in reference_edges
                    if edge.get("provider_installation_id") == installation["installation_id"]
                ]
                same_consumer = [
                    edge for edge in existing_edges
                    if edge.get("state") == "committed"
                    and edge.get("consumer") == consumer_identity
                    and edge.get("requirement_id") == rid
                ]
                if same_consumer:
                    eligible.append((installation, definition))
                    continue
                if instance_policy.get("sharing") == "dedicated" and existing_edges:
                    continue
                eligible.append((installation, definition))
        eligible_by_id: dict[str, tuple[Mapping[str, Any], Mapping[str, Any]]] = {
            item[0]["installation_id"]: item for item in eligible
        }
        eligible = [eligible_by_id[key] for key in sorted(eligible_by_id)]

        singleton_definitions = [
            item for item in definitions
            if item["provider"]["coexistence"] == "singleton"
        ]
        active_installations = [
            item for item in installations
            if item.get("provider_id") == pid
            and item.get("lifecycle_state") in {"installed", "staged", "removing", "cleanup_pending"}
        ]
        singleton_present = (
            bool(singleton_definitions)
            or any(item.get("coexistence") == "singleton" for item in active_installations)
        )
        requested_singleton_versions = {
            item["provider"]["version"] for item in singleton_definitions
            if version_satisfies(item["provider"]["version"], version_range)
        }
        active_singleton_versions = {
            item.get("provider_version") for item in active_installations
        }
        singleton_conflicts = (
            active_installations
            if singleton_present and (
                len(active_installations) > 1
                or not eligible
                or len(active_singleton_versions) > 1
                or any(version not in requested_singleton_versions for version in active_singleton_versions)
            )
            else []
        )
        if singleton_conflicts:
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": "singleton_conflict", "selected_installation_id": None,
                "candidate_installation_ids": sorted(item["installation_id"] for item in singleton_conflicts),
                "optional": optional, "blocking": not optional,
                "reason": "A singleton provider identity already has an incompatible installation; replacement is not automatic.",
            })
            continue

        if selection == "user-selected" and eligible:
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": "selection_required", "selected_installation_id": None,
                "candidate_installation_ids": sorted(item[0]["installation_id"] for item in eligible),
                "optional": optional, "blocking": not optional,
                "reason": "The requirement explicitly requests user-selected provider installation.",
            })
        elif len(eligible) == 1:
            installation, definition = eligible[0]
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": "reused", "selected_installation_id": installation["installation_id"],
                "candidate_installation_ids": [installation["installation_id"]],
                "provider_definition": {
                    "plugin_id": definition["plugin_id"],
                    "component_id": definition["component_id"],
                    "source_status": definition["source_status"],
                    "provider": deepcopy(definition["provider"]),
                },
                "optional": optional, "blocking": False,
                "reason": "One installed, verified compatible provider installation is available.",
            })
        elif len(eligible) > 1:
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": "ambiguous", "selected_installation_id": None,
                "candidate_installation_ids": [item[0]["installation_id"] for item in eligible],
                "optional": optional, "blocking": not optional,
                "reason": "Multiple compatible provider installations exist; an explicit selection is required.",
            })
        elif not definitions:
            if not all_definitions:
                status, reason = ("optional_missing", "No installed package declares this provider.") if optional else ("missing", "No installed package declares this provider.")
            elif not kind_definitions:
                status, reason = "incompatible_kind", "Provider ID is declared, but no declaration has the required provider kind."
            elif not version_definitions:
                status, reason = "incompatible_version", "Provider ID and kind are declared, but no provider version satisfies the requested range."
            else:
                status, reason = "incompatible_scope", "Provider ID, kind, and version match, but none of the declared scopes are allowed."
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": status, "selected_installation_id": None,
                "candidate_installation_ids": [],
                "optional": optional, "blocking": not optional,
                "reason": reason,
            })
        else:
            results.append({
                "requirement_id": rid, "provider_id": pid, "kind": kind,
                "status": "provisioning_required",
                "selected_installation_id": None, "candidate_installation_ids": [],
                "optional": optional, "blocking": not optional,
                "reason": "A compatible provider definition exists, but no reusable installed provider installation is available.",
                "provider_definitions": [
                    {
                        "plugin_id": item["plugin_id"],
                        "component_id": item["component_id"],
                        "source_status": item["source_status"],
                        "provider": deepcopy(item["provider"]),
                    }
                    for item in definitions
                ],
            })

    results.sort(key=lambda item: (item["requirement_id"], item["provider_id"]))
    blocking = any(item["blocking"] for item in results)
    return {
        "resolutions": results,
        "executable": not blocking,
        "blocking_count": sum(1 for item in results if item["blocking"]),
    }


__all__ = [
    "ProviderResolutionError",
    "compare_versions",
    "version_satisfies",
    "resolve_provider_requirements",
]
