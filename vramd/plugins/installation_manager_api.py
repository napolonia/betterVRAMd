"""API-facing adapters for deterministic Installation Manager planning.

These helpers translate already-inspected package manifests and already-
discovered installed manifests into the pure preview-plan contract. They do
not mutate manager state, publish files, or activate plugin components.
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from .installation_manager_plans import (
    InstallationPlanError,
    build_package_install_preview_plan,
)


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


__all__ = ["build_inspected_package_install_plan"]
