"""Read-only resolution of an Integration component's committed Python provider."""
from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass
from typing import Any

from .installation_manager_resolver import ProviderResolutionError, version_satisfies
from .python_provider_environment import (
    PythonProviderEnvironmentManager,
    ResolvedPythonProviderEnvironment,
)


@dataclass(frozen=True, slots=True)
class ResolvedIntegrationPythonProvider:
    """The committed provider binding and its verified isolated environment."""

    requirement: dict[str, Any]
    consumer_edge: dict[str, Any]
    provider_installation: dict[str, Any]
    environment: ResolvedPythonProviderEnvironment


def resolve_integration_python_provider(
    *,
    plugin_id: str,
    component: Mapping[str, Any],
    state_snapshot: Mapping[str, Any],
    environment_manager: PythonProviderEnvironmentManager,
) -> ResolvedIntegrationPythonProvider:
    """Resolve exactly one committed component-level Python runtime provider.

    This is used by Integration and managed Service launchers. The caller must
    supply a normalized, validated installed manifest component
    and a validated Installation Manager state snapshot. No discovery,
    persistence, provisioning, repair, or cleanup is performed here.
    """
    if not isinstance(plugin_id, str) or not plugin_id:
        raise ProviderResolutionError("invalid_consumer", "An installed plugin identity is required.")
    if not isinstance(component, Mapping) or component.get("type") not in {"integration", "service"}:
        raise ProviderResolutionError("invalid_component", "A validated Integration or Service component is required.")
    component_id = component.get("id")
    if not isinstance(component_id, str) or not component_id:
        raise ProviderResolutionError("invalid_component", "The Integration component has no valid identity.")
    requirements = component.get("requires")
    if not isinstance(requirements, list):
        raise ProviderResolutionError("invalid_requirements", "The Integration component has no normalized provider requirements.")
    runtime_requirements = [
        item for item in requirements
        if isinstance(item, Mapping) and item.get("kind") == "python-runtime"
    ]
    if len(runtime_requirements) != 1:
        raise ProviderResolutionError(
            "python_runtime_requirement_ambiguous" if runtime_requirements else "python_runtime_requirement_missing",
            "The Integration component must declare exactly one Python runtime provider requirement.",
        )
    requirement = dict(runtime_requirements[0])
    requirement_id = requirement.get("id")
    provider_id = requirement.get("provider")
    version_range = requirement.get("version")
    if (
        not isinstance(requirement_id, str) or not requirement_id
        or not isinstance(provider_id, str) or not provider_id
        or not isinstance(version_range, str) or not version_range
        or requirement.get("optional") is not False
        or not isinstance(requirement.get("scopes"), list)
        or "provider-isolated" not in requirement["scopes"]
    ):
        raise ProviderResolutionError("invalid_python_runtime_requirement", "The Python runtime requirement does not match the provider-isolated launch contract.")

    if not isinstance(state_snapshot, Mapping):
        raise ProviderResolutionError("invalid_state_snapshot", "Installation Manager state must be a validated snapshot.")
    consumers = state_snapshot.get("consumers")
    providers = state_snapshot.get("providers")
    if not isinstance(consumers, list) or not isinstance(providers, list):
        raise ProviderResolutionError("invalid_state_snapshot", "Installation Manager state is missing provider or consumer records.")

    consumer_identity = {
        "plugin_id": plugin_id,
        "component_id": component_id,
        "instance_id": None,
    }
    matching_edges = [
        edge for edge in consumers
        if isinstance(edge, Mapping)
        and edge.get("consumer") == consumer_identity
        and edge.get("requirement_id") == requirement_id
    ]
    if not matching_edges:
        raise ProviderResolutionError("python_runtime_binding_missing", "No Installation Manager binding exists for this Integration component's Python runtime.")
    if len(matching_edges) != 1:
        raise ProviderResolutionError("python_runtime_binding_ambiguous", "More than one Installation Manager binding exists for this Integration component's Python runtime.")
    edge = dict(matching_edges[0])
    if edge.get("state") != "committed":
        raise ProviderResolutionError("python_runtime_binding_uncommitted", "The Python runtime provider binding has not been committed.")
    if edge.get("provider_id") != provider_id:
        raise ProviderResolutionError("python_runtime_provider_mismatch", "The committed provider binding does not match the Integration manifest.")

    installation_id = edge.get("provider_installation_id")
    installations = [
        item for item in providers
        if isinstance(item, Mapping) and item.get("installation_id") == installation_id
    ]
    if len(installations) != 1:
        raise ProviderResolutionError("python_runtime_installation_missing", "The committed provider installation record is missing or ambiguous.")
    provider = dict(installations[0])
    if (
        provider.get("provider_id") != provider_id
        or provider.get("kind") != "python-runtime"
        or provider.get("scope") != "provider-isolated"
        or provider.get("verification_status") != "verified"
        or provider.get("lifecycle_state") != "installed"
        or not isinstance(provider.get("provisioning"), Mapping)
        or provider["provisioning"].get("strategy") != "python-wheel-set"
        or not isinstance(provider["provisioning"].get("lockfile"), str)
        or not provider["provisioning"]["lockfile"]
    ):
        raise ProviderResolutionError("python_runtime_provider_ineligible", "The committed Python provider is not verified and installed with the supported wheel-set strategy.")
    try:
        compatible = version_satisfies(provider.get("provider_version"), version_range)
    except ProviderResolutionError as exc:
        raise ProviderResolutionError("invalid_python_runtime_version", "The Python provider version or requirement range is invalid.") from exc
    if not compatible:
        raise ProviderResolutionError("python_runtime_version_incompatible", "The installed Python provider version does not satisfy the Integration requirement.")

    environment = environment_manager.resolve_published(provider)
    return ResolvedIntegrationPythonProvider(
        requirement=deepcopy(requirement),
        consumer_edge=deepcopy(edge),
        provider_installation=deepcopy(provider),
        environment=environment,
    )


__all__ = [
    "ResolvedIntegrationPythonProvider",
    "resolve_integration_python_provider",
]
