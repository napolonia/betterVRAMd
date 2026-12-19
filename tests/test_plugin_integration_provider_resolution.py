from __future__ import annotations

from dataclasses import dataclass

import pytest

from vramd.plugins.installation_manager_resolver import ProviderResolutionError
from vramd.plugins.integration_provider_resolution import resolve_integration_python_provider


COMPONENT = {
    "id": "search",
    "type": "integration",
    "requires": [{
        "id": "python_runtime",
        "provider": "com.example.python",
        "version": ">=3.14.0 <4.0.0",
        "kind": "python-runtime",
        "scopes": ["provider-isolated"],
        "selection": "reuse-compatible",
        "optional": False,
    }],
}

PROVIDER = {
    "installation_id": "prv_001",
    "provider_id": "com.example.python",
    "provider_version": "3.14.2",
    "kind": "python-runtime",
    "scope": "provider-isolated",
    "provisioning": {
        "strategy": "python-wheel-set",
        "lockfile": "runtime.lock.json",
    },
    "verification_status": "verified",
    "lifecycle_state": "installed",
    "location_id": "providers/prv_001",
}

EDGE = {
    "edge_id": "edge_001",
    "consumer": {
        "plugin_id": "example.plugin",
        "component_id": "search",
        "instance_id": None,
    },
    "requirement_id": "python_runtime",
    "provider_id": "com.example.python",
    "provider_installation_id": "prv_001",
    "resource_id": None,
    "state": "committed",
}


@dataclass(frozen=True)
class Environment:
    provider_installation_id: str = "prv_001"


class FakeEnvironmentManager:
    def __init__(self):
        self.received = None

    def resolve_published(self, provider_installation):
        self.received = provider_installation
        return Environment()


def state(*, edges=None, providers=None):
    return {
        "schema_version": 1,
        "providers": [dict(PROVIDER)] if providers is None else providers,
        "consumers": [dict(EDGE)] if edges is None else edges,
        "resources": [],
        "user_intents": [],
        "operations": [],
    }


def resolve(snapshot=None, *, component=None, manager=None):
    environment_manager = manager or FakeEnvironmentManager()
    result = resolve_integration_python_provider(
        plugin_id="example.plugin",
        component=COMPONENT if component is None else component,
        state_snapshot=state() if snapshot is None else snapshot,
        environment_manager=environment_manager,
    )
    return result, environment_manager


def test_resolves_exact_committed_component_runtime_binding():
    result, manager = resolve()

    assert result.requirement["id"] == "python_runtime"
    assert result.consumer_edge == EDGE
    assert result.provider_installation == PROVIDER
    assert result.environment == Environment()
    assert manager.received == PROVIDER


def test_missing_binding_is_not_guessed_from_installed_provider():
    with pytest.raises(ProviderResolutionError) as error:
        resolve(state(edges=[]))
    assert error.value.code == "python_runtime_binding_missing"


def test_staged_or_pending_removal_binding_is_not_launchable():
    for edge_state in ("staged", "pending_removal"):
        edge = {**EDGE, "state": edge_state}
        with pytest.raises(ProviderResolutionError) as error:
            resolve(state(edges=[edge]))
        assert error.value.code == "python_runtime_binding_uncommitted"


def test_duplicate_binding_is_rejected():
    duplicate = {**EDGE, "edge_id": "edge_002"}
    with pytest.raises(ProviderResolutionError) as error:
        resolve(state(edges=[EDGE, duplicate]))
    assert error.value.code == "python_runtime_binding_ambiguous"


def test_instance_specific_edge_does_not_satisfy_component_runtime():
    edge = {
        **EDGE,
        "consumer": {**EDGE["consumer"], "instance_id": "instance-a"},
    }
    with pytest.raises(ProviderResolutionError) as error:
        resolve(state(edges=[edge]))
    assert error.value.code == "python_runtime_binding_missing"


def test_edge_must_match_declared_provider_identity():
    edge = {**EDGE, "provider_id": "com.other.python"}
    with pytest.raises(ProviderResolutionError) as error:
        resolve(state(edges=[edge]))
    assert error.value.code == "python_runtime_provider_mismatch"


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("kind", "integration"),
        ("scope", "package"),
        ("verification_status", "not_required"),
        ("verification_status", "pending"),
        ("lifecycle_state", "staged"),
        ("lifecycle_state", "removing"),
        ("lifecycle_state", "cleanup_pending"),
    ],
)
def test_provider_must_be_verified_installed_python_runtime(field, value):
    provider = {**PROVIDER, field: value}
    with pytest.raises(ProviderResolutionError) as error:
        resolve(state(providers=[provider]))
    assert error.value.code == "python_runtime_provider_ineligible"


def test_provider_must_use_wheel_set_and_lock_reference():
    provider = {
        **PROVIDER,
        "provisioning": {"strategy": "package-payload", "lockfile": None},
    }
    with pytest.raises(ProviderResolutionError) as error:
        resolve(state(providers=[provider]))
    assert error.value.code == "python_runtime_provider_ineligible"


def test_provider_version_must_satisfy_component_requirement():
    provider = {**PROVIDER, "provider_version": "4.1.0"}
    with pytest.raises(ProviderResolutionError) as error:
        resolve(state(providers=[provider]))
    assert error.value.code == "python_runtime_version_incompatible"


def test_missing_provider_record_is_rejected():
    with pytest.raises(ProviderResolutionError) as error:
        resolve(state(providers=[]))
    assert error.value.code == "python_runtime_installation_missing"


def test_component_must_declare_exactly_one_python_runtime_requirement():
    with pytest.raises(ProviderResolutionError) as error:
        resolve(component={**COMPONENT, "requires": []})
    assert error.value.code == "python_runtime_requirement_missing"

    duplicate = {**COMPONENT, "requires": COMPONENT["requires"] * 2}
    with pytest.raises(ProviderResolutionError) as error:
        resolve(component=duplicate)
    assert error.value.code == "python_runtime_requirement_ambiguous"


def test_service_components_can_resolve_their_python_runtime_binding():
    component = {**COMPONENT, "type": "service"}
    result, manager = resolve(component=component)
    assert result.requirement["id"] == "python_runtime"
    assert result.provider_installation == PROVIDER
    assert manager.received == PROVIDER


def test_non_executable_components_cannot_resolve_this_launch_binding():
    with pytest.raises(ProviderResolutionError) as error:
        resolve(component={**COMPONENT, "type": "tool"})
    assert error.value.code == "invalid_component"
