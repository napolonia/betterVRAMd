"""API-facing adapters for deterministic Installation Manager planning.

These helpers translate already-inspected package manifests and already-
discovered installed manifests into the pure preview-plan contract. They do
not mutate manager state, publish files, or activate plugin components.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
from pathlib import Path
from typing import Any

from .installation_manager_plans import (
    InstallationPlanError,
    build_package_install_preview_plan,
    build_package_update_preview_plan,
    canonical_json_digest,
)
from .installation_manager_resolver import resolve_provider_requirements
from .installation_manager_state import InstallationManagerStateStore


def _provider_definition_records(
    manifests: Sequence[tuple[str, Mapping[str, Any], str]],
) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    for plugin_id, manifest, status in manifests:
        if status not in {"installed", "proposed"}:
            raise InstallationPlanError(
                "invalid_provider_definition_status",
                "Provider definition status must be installed or proposed.",
            )
        components = manifest.get("components")
        if not isinstance(components, list):
            raise InstallationPlanError(
                "invalid_provider_manifest",
                "Provider manifest components must be an array.",
            )
        for component in components:
            if not isinstance(component, Mapping):
                raise InstallationPlanError(
                    "invalid_provider_manifest",
                    "Provider manifest components must be objects.",
                )
            component_id = component.get("id")
            provides = component.get("provides", [])
            if not isinstance(component_id, str) or not component_id:
                raise InstallationPlanError(
                    "invalid_provider_manifest",
                    "Provider manifest component identity is invalid.",
                )
            if not isinstance(provides, list):
                raise InstallationPlanError(
                    "invalid_provider_manifest",
                    "Provider declarations must be an array.",
                )
            records.append({
                "plugin_id": plugin_id,
                "component_id": component_id,
                "status": status,
                "provides": [dict(item) for item in provides],
            })
    records.sort(key=lambda item: (item["plugin_id"], item["component_id"], item["status"]))
    return records


def build_inspected_package_install_plan(
    *,
    package_path: str | Path,
    package_manifest: Mapping[str, Any],
    package_sha256: str,
    installed_manifests: Sequence[tuple[str, Mapping[str, Any], str]],
    state_snapshot: Mapping[str, Any],
    application_capabilities: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build the aggregate plan for every component in an inspected package.

    Each installed-manifest tuple is (plugin_id, manifest, discovery_status).
    Only entries with status 'installed' contribute provider definitions.
    The candidate package contributes proposed definitions. The caller must
    supply the authoritative manager-state snapshot; this helper never
    synthesizes or backfills graph records.
    """
    if not isinstance(package_manifest, Mapping):
        raise InstallationPlanError("invalid_package_manifest", "Inspected package manifest must be an object.")
    plugin = package_manifest.get("plugin")
    components = package_manifest.get("components")
    if not isinstance(plugin, Mapping) or not isinstance(components, list):
        raise InstallationPlanError("invalid_package_manifest", "Inspected package manifest is incomplete.")
    package_id, package_version = plugin.get("id"), plugin.get("version")
    if not isinstance(package_id, str) or not package_id or not isinstance(package_version, str) or not package_version:
        raise InstallationPlanError("invalid_package_manifest", "Inspected package identity is invalid.")

    candidate = (package_id, package_manifest, "proposed")
    existing = [
        (plugin_id, manifest, status)
        for plugin_id, manifest, status in installed_manifests
        if status == "installed"
    ]
    definitions = _provider_definition_records([*existing, candidate])
    component_plans: list[dict[str, Any]] = []
    for component in components:
        if not isinstance(component, Mapping):
            raise InstallationPlanError("invalid_package_manifest", "Inspected package components must be objects.")
        component_id = component.get("id")
        requirements = component.get("requires", [])
        if not isinstance(component_id, str) or not component_id or not isinstance(requirements, list):
            raise InstallationPlanError("invalid_package_manifest", "Inspected package component identity or requirements are invalid.")
        component_plans.append({
            "component_id": component_id,
            "instance_id": None,
            "requirements": [dict(item) for item in requirements],
        })

    source = {
        "source_type": "package-payload",
        "canonical_source": None,
        "artifact": Path(package_path).name,
        "sha256": package_sha256,
        "lock_reference": None,
    }
    return build_package_install_preview_plan(
        package_id=package_id,
        package_version=package_version,
        components=component_plans,
        provider_definitions=definitions,
        state_snapshot=state_snapshot,
        package_source=source,
        application_capabilities=application_capabilities,
    )


def build_inspected_package_update_plan(
    *,
    package_path: str | Path,
    package_manifest: Mapping[str, Any],
    package_sha256: str,
    installed_manifests: Sequence[tuple[str, Mapping[str, Any], str]],
    state_snapshot: Mapping[str, Any],
    removal_plan: Mapping[str, Any],
    application_capabilities: Sequence[Mapping[str, Any]] = (),
) -> dict[str, Any]:
    """Build one immutable update plan from an inspected replacement package.

    The existing package's consumer edges and providers scheduled for removal
    are excluded while resolving the replacement. Shared providers remain
    available for reuse. The combined update plan retains the original graph
    snapshot so its eventual commit can compare-and-swap the complete graph.
    """
    if not isinstance(package_manifest, Mapping):
        raise InstallationPlanError("invalid_package_manifest", "Inspected package manifest must be an object.")
    plugin = package_manifest.get("plugin")
    if not isinstance(plugin, Mapping):
        raise InstallationPlanError("invalid_package_manifest", "Inspected package identity is missing.")
    package_id = plugin.get("id")
    if not isinstance(package_id, str) or not package_id:
        raise InstallationPlanError("invalid_package_manifest", "Inspected package identity is invalid.")
    if not isinstance(state_snapshot, Mapping):
        raise InstallationPlanError("invalid_state_snapshot", "Manager state snapshot must be an object.")
    required = {"providers", "consumers", "resources", "user_intents"}
    if not required.issubset(state_snapshot) or any(
        not isinstance(state_snapshot[key], list) for key in required
    ):
        raise InstallationPlanError("invalid_state_snapshot", "Manager state snapshot is missing required arrays.")
    if not isinstance(removal_plan, Mapping) or (
        removal_plan.get("operation_type") != "remove"
        or removal_plan.get("target") != {"plugin_id": package_id, "component_id": None}
        or removal_plan.get("executable") is not True
    ):
        raise InstallationPlanError("update_removal_mismatch", "An executable full-package removal preview is required.")

    removed_edges = {
        item.get("edge_id") for item in removal_plan.get("released_consumer_edges", [])
        if isinstance(item, Mapping)
    }
    removed_providers = {
        item.get("provider_installation_id")
        for item in removal_plan.get("provider_decisions", [])
        if isinstance(item, Mapping) and item.get("action") == "cleanup_eligible"
    }
    removed_resources = {
        item.get("resource_id")
        for item in removal_plan.get("resource_decisions", [])
        if isinstance(item, Mapping) and (
            item.get("action") == "cleanup_eligible"
            or (
                item.get("action") == "retain"
                and item.get("provider_installation_id") in removed_providers
            )
        )
    }
    replacement_snapshot = {
        "providers": [
            deepcopy(item) for item in state_snapshot["providers"]
            if item.get("installation_id") not in removed_providers
        ],
        "consumers": [
            deepcopy(item) for item in state_snapshot["consumers"]
            if item.get("edge_id") not in removed_edges
        ],
        "resources": [
            deepcopy(item) for item in state_snapshot["resources"]
            if item.get("resource_id") not in removed_resources
        ],
        "user_intents": [
            deepcopy(item) for item in state_snapshot["user_intents"]
            if item.get("resource_id") not in removed_resources
        ],
    }
    other_installed_manifests = [
        item for item in installed_manifests
        if isinstance(item, Sequence) and len(item) == 3 and item[0] != package_id
    ]
    replacement_plan = build_inspected_package_install_plan(
        package_path=package_path,
        package_manifest=package_manifest,
        package_sha256=package_sha256,
        installed_manifests=other_installed_manifests,
        state_snapshot=replacement_snapshot,
        application_capabilities=application_capabilities,
    )
    update_plan = build_package_update_preview_plan(
        package_id=package_id,
        state_snapshot=state_snapshot,
        removal_plan=removal_plan,
        replacement_install_plan=replacement_plan,
    )

    # Generated files declared for an already-installed shared archive-backed
    # Service need a separate, journalled reconciliation after graph commit.
    # New archive providers receive these files during their own staging path.
    generated_reconciliations = []
    removed_provider_ids = set(update_plan["remove_provider_installation_ids"])
    for component in package_manifest.get("components", []):
        if not isinstance(component, Mapping):
            continue
        for definition in component.get("provides", []):
            if not isinstance(definition, Mapping) or definition.get("kind") != "service":
                continue
            provisioning = definition.get("provisioning")
            if not isinstance(provisioning, Mapping) or provisioning.get("strategy") != "managed-service-archive":
                continue
            archive = provisioning.get("archive")
            if not isinstance(archive, Mapping) or not archive.get("generated_files"):
                continue
            matches = [
                record for record in state_snapshot["providers"]
                if record.get("installation_id") not in removed_provider_ids
                and record.get("provider_id") == definition.get("id")
                and record.get("provider_version") == definition.get("version")
                and record.get("kind") == "service"
                and record.get("scope") == definition.get("scope")
                and record.get("lifecycle_state") == "installed"
                and isinstance(record.get("provisioning"), Mapping)
                and record["provisioning"].get("strategy") == "managed-service-archive"
            ]
            if len(matches) != 1:
                raise InstallationPlanError(
                    "service_generated_file_provider_ambiguous",
                    "Generated files for an existing archive-backed Service require exactly one retained provider installation.",
                )
            record = matches[0]
            installed_archive = record["provisioning"].get("archive", {})
            pin_fields = ("url", "sha256", "revision", "strip_prefix")
            if any(installed_archive.get(key) != archive.get(key) for key in pin_fields):
                raise InstallationPlanError(
                    "service_generated_file_source_changed",
                    "Generated files cannot be reconciled in place when the managed Service archive source pin changes.",
                )
            generated_reconciliations.append({
                "provider_installation_id": record["installation_id"],
                "provider_record_digest": canonical_json_digest(record),
                "provisioning": deepcopy(provisioning),
                "generated_files": deepcopy(archive["generated_files"]),
            })

    body = dict(update_plan)
    body.pop("plan_digest")
    body["generated_service_file_reconciliations"] = sorted(
        generated_reconciliations,
        key=lambda item: item["provider_installation_id"],
    )
    return {**body, "plan_digest": canonical_json_digest(body)}


def audit_registered_provider_graph(
    *,
    installed_manifests: Sequence[tuple[str, Mapping[str, Any], str]],
    state_snapshot: Mapping[str, Any],
) -> dict[str, Any]:
    """Classify whether registered installations are represented in manager state.

    This is deliberately an audit, not a migration. A manifest declaration
    cannot prove provider installation identity, verification, ownership, or
    historical consumer bindings. Missing graph records therefore block
    automatic route adoption instead of being synthesized from package files.
    """
    required = {"providers", "consumers", "resources", "user_intents"}
    if not isinstance(state_snapshot, Mapping) or not required.issubset(state_snapshot):
        raise InstallationPlanError(
            "invalid_state_snapshot",
            "Manager state snapshot is missing required collections.",
        )
    if any(not isinstance(state_snapshot[key], list) for key in required):
        raise InstallationPlanError(
            "invalid_state_snapshot",
            "Manager state collections must be arrays.",
        )

    declared: list[dict[str, Any]] = []
    requirements: list[dict[str, Any]] = []
    for plugin_id, manifest, status in installed_manifests:
        if status != "installed":
            continue
        if not isinstance(manifest, Mapping) or not isinstance(manifest.get("components"), list):
            raise InstallationPlanError(
                "invalid_provider_manifest",
                "Installed manifest components must be an array.",
            )
        for component in manifest["components"]:
            if not isinstance(component, Mapping):
                raise InstallationPlanError(
                    "invalid_provider_manifest",
                    "Installed manifest components must be objects.",
                )
            component_id = component.get("id")
            if not isinstance(component_id, str) or not component_id:
                raise InstallationPlanError(
                    "invalid_provider_manifest",
                    "Installed component identity is invalid.",
                )
            provides = component.get("provides", [])
            requires = component.get("requires", [])
            if not isinstance(provides, list) or not isinstance(requires, list):
                raise InstallationPlanError(
                    "invalid_provider_manifest",
                    "Installed provider declarations and requirements must be arrays.",
                )
            for provider in provides:
                if not isinstance(provider, Mapping):
                    raise InstallationPlanError(
                        "invalid_provider_manifest",
                        "Installed provider declarations must be objects.",
                    )
                declared.append({
                    "plugin_id": plugin_id,
                    "component_id": component_id,
                    "provider_id": provider.get("id"),
                    "provider_version": provider.get("version"),
                    "kind": provider.get("kind"),
                    "scope": provider.get("scope"),
                })
            for requirement in requires:
                if not isinstance(requirement, Mapping):
                    raise InstallationPlanError(
                        "invalid_provider_manifest",
                        "Installed requirements must be objects.",
                    )
                if requirement.get("kind") == "application-capability":
                    continue
                requirements.append({
                    "plugin_id": plugin_id,
                    "component_id": component_id,
                    "requirement_id": requirement.get("id"),
                    "provider_id": requirement.get("provider"),
                    "kind": requirement.get("kind"),
                    "optional": requirement.get("optional", False),
                })

    providers = list(state_snapshot["providers"])
    untracked: list[dict[str, Any]] = []
    for declaration in declared:
        matches = [
            record for record in providers
            if record.get("provider_id") == declaration["provider_id"]
            and record.get("provider_version") == declaration["provider_version"]
            and record.get("kind") == declaration["kind"]
            and record.get("scope") == declaration["scope"]
            and record.get("lifecycle_state") == "installed"
            and record.get("verification_status") in {"verified", "not_required"}
        ]
        if len(matches) != 1:
            untracked.append({
                **declaration,
                "matching_installation_count": len(matches),
                "status": "missing" if not matches else "ambiguous",
            })

    missing_bindings: list[dict[str, Any]] = []
    edges = list(state_snapshot["consumers"])
    for requirement in requirements:
        matches = [
            edge for edge in edges
            if edge.get("state") == "committed"
            and edge.get("consumer") == {
                "plugin_id": requirement["plugin_id"],
                "component_id": requirement["component_id"],
                "instance_id": None,
            }
            and edge.get("requirement_id") == requirement["requirement_id"]
            and edge.get("provider_id") == requirement["provider_id"]
        ]
        if len(matches) != 1:
            if len(matches) == 0 and requirement["optional"] is True:
                continue
            missing_bindings.append({
                **requirement,
                "matching_edge_count": len(matches),
                "status": "missing" if not matches else "ambiguous",
            })

    blockers = []
    if untracked:
        blockers.append("registered_provider_declarations_unreconciled")
    if missing_bindings:
        blockers.append("registered_consumer_bindings_unreconciled")
    return {
        "ready": not blockers,
        "status": "ready" if not blockers else "migration_required",
        "blockers": blockers,
        "untracked_provider_declarations": untracked,
        "unreconciled_consumer_requirements": missing_bindings,
        "registered_provider_declaration_count": len(declared),
        "registered_consumer_requirement_count": len(requirements),
    }



def bootstrap_registered_provider_graph(
    *,
    installed_manifests: Sequence[tuple[str, Mapping[str, Any], str]],
    store: InstallationManagerStateStore,
) -> dict[str, Any]:
    """Adopt provider declarations and uniquely resolvable dependencies.

    This is a one-time compatibility bridge for already-installed packages.
    Provider identities are deterministic, package-payload providers are
    represented directly, and consumer edges are created when the existing
    resolver finds exactly one compatible provider. Python runtime providers
    are left out because their environments need separate provisioning.
    """
    if not isinstance(store, InstallationManagerStateStore):
        raise InstallationPlanError("invalid_state_store", "An InstallationManagerStateStore is required.")

    manifests = [
        (plugin_id, manifest, status)
        for plugin_id, manifest, status in installed_manifests
        if status == "installed"
    ]
    state = store.read_state()
    providers = list(state["providers"])
    consumers = list(state["consumers"])
    provider_definitions = _provider_definition_records(manifests)
    known_installations = {item["installation_id"] for item in providers}
    adopted_providers: list[str] = []
    migration_timestamp = datetime.now(timezone.utc).isoformat()

    for plugin_id, manifest, _status in manifests:
        components = manifest.get("components", [])
        for component in components:
            for declaration in component.get("provides", []):
                if declaration.get("kind") == "python-runtime":
                    continue
                existing_matches = [
                    item for item in providers
                    if item.get("provider_id") == declaration["id"]
                    and item.get("provider_version") == declaration["version"]
                    and item.get("kind") == declaration["kind"]
                    and item.get("scope") == declaration["scope"]
                    and item.get("coexistence") == declaration["coexistence"]
                    and item.get("instances") == declaration.get("instances")
                    and item.get("provisioning") == declaration["provisioning"]
                    and item.get("lifecycle_state") == "installed"
                    and item.get("verification_status") in {"verified", "not_required"}
                ]
                if existing_matches:
                    continue
                seed = f"{plugin_id}:{component['id']}:{declaration['id']}:{declaration['version']}"
                installation_id = "prv_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:20]
                if installation_id in known_installations:
                    continue
                provider = {
                    "installation_id": installation_id,
                    "provider_id": declaration["id"],
                    "provider_version": declaration["version"],
                    "kind": declaration["kind"],
                    "scope": declaration["scope"],
                    "coexistence": declaration["coexistence"],
                    "instances": declaration.get("instances"),
                    "provisioning": dict(declaration["provisioning"]),
                    "location_id": f"packages/{plugin_id}",
                    "source": {
                        "source_type": "package-payload",
                        "canonical_source": None,
                        "artifact": plugin_id,
                        "sha256": None,
                        "lock_reference": None,
                    },
                    "verification_status": "verified",
                    "lifecycle_state": "installed",
                    "created_at": migration_timestamp,
                    "updated_at": migration_timestamp,
                }
                providers.append(provider)
                known_installations.add(installation_id)
                adopted_providers.append(installation_id)

    graph_snapshot = {**state, "providers": providers, "consumers": consumers}
    added_edges: list[str] = []
    unresolved: list[dict[str, Any]] = []
    for plugin_id, manifest, _status in manifests:
        for component in manifest.get("components", []):
            requirements = [
                item for item in component.get("requires", [])
                if item.get("kind") != "application-capability"
            ]
            if not requirements:
                continue
            resolution = resolve_provider_requirements(
                requirements=requirements,
                provider_definitions=provider_definitions,
                state_snapshot=graph_snapshot,
                consumer={"plugin_id": plugin_id, "component_id": component["id"], "instance_id": None},
            )
            for item in resolution["resolutions"]:
                if item["status"] == "reused":
                    # The resolver reports an existing committed edge as reused.
                    # It is already part of the graph; do not create a second edge
                    # with the bootstrap-generated identity for the same requirement.
                    if item.get("existing_binding") is True:
                        continue
                    seed = f"{plugin_id}:{component['id']}:{item['requirement_id']}:{item['selected_installation_id']}"
                    edge_id = "edg_" + hashlib.sha256(seed.encode("utf-8")).hexdigest()[:20]
                    if not any(edge["edge_id"] == edge_id for edge in consumers):
                        edge = {
                            "edge_id": edge_id,
                            "consumer": {"plugin_id": plugin_id, "component_id": component["id"], "instance_id": None},
                            "requirement_id": item["requirement_id"],
                            "provider_id": item["provider_id"],
                            "provider_installation_id": item["selected_installation_id"],
                            "resource_id": None,
                            "state": "committed",
                        }
                        consumers.append(edge)
                        graph_snapshot["consumers"] = consumers
                        added_edges.append(edge_id)
                elif item["blocking"]:
                    unresolved.append({
                        "plugin_id": plugin_id,
                        "component_id": component["id"],
                        "requirement_id": item["requirement_id"],
                        "status": item["status"],
                    })

    if adopted_providers or added_edges:
        store.replace_state({**state, "providers": providers, "consumers": consumers})
    return {
        "adopted_provider_installation_ids": adopted_providers,
        "created_consumer_edge_ids": added_edges,
        "unresolved_requirements": unresolved,
    }



__all__ = [
    "build_inspected_package_install_plan",
    "build_inspected_package_update_plan",
    "audit_registered_provider_graph",
    "bootstrap_registered_provider_graph",
]

