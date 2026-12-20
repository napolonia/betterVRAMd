from copy import deepcopy

import pytest

from vramd.plugins.installation_manager_resolver import (
    ProviderResolutionError,
    compare_versions,
    resolve_provider_requirements,
    version_satisfies,
)


def provider_definition(**changes):
    provider = {
        "id": "com.example.database",
        "version": "1.2.3",
        "kind": "integration",
        "coexistence": "side-by-side",
        "scope": "package",
        "instances": {"cardinality": "single", "sharing": "shared"},
        "provisioning": {"strategy": "package-payload"},
    }
    provider.update(changes)
    return {
        "plugin_id": "database.provider",
        "component_id": "database",
        "status": "installed",
        "provides": [provider],
    }


def installation(**changes):
    record = {
        "installation_id": "prv_001",
        "provider_id": "com.example.database",
        "provider_version": "1.2.3",
        "kind": "integration",
        "scope": "package",
        "coexistence": "side-by-side",
        "instances": {"cardinality": "single", "sharing": "shared"},
        "provisioning": {"strategy": "package-payload", "lockfile": None},
        "location_id": "providers/prv_001",
        "source": {
            "source_type": "package-payload",
            "canonical_source": None,
            "artifact": "database.provider",
            "sha256": None,
            "lock_reference": None,
        },
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "created_at": "2026-12-19T00:00:00+00:00",
        "updated_at": "2026-12-19T00:00:00+00:00",
    }
    record.update(changes)
    return record


def requirement(**changes):
    value = {
        "id": "database",
        "provider": "com.example.database",
        "version": ">=1.0.0 <2.0.0",
        "kind": "integration",
        "scopes": ["package"],
        "selection": "reuse-compatible",
        "optional": False,
    }
    value.update(changes)
    return value


def state(providers=None, consumers=None):
    return {
        "providers": [installation()] if providers is None else providers,
        "consumers": [] if consumers is None else consumers,
        "resources": [],
        "user_intents": [],
    }


CONSUMER = {"plugin_id": "consumer.plugin", "component_id": "search", "instance_id": None}


def resolve(req=None, definitions=None, snapshot=None, **kwargs):
    return resolve_provider_requirements(
        requirements=[requirement() if req is None else req],
        provider_definitions=[provider_definition()] if definitions is None else definitions,
        state_snapshot=state() if snapshot is None else snapshot,
        consumer=CONSUMER,
        **kwargs,
    )


def test_semver_comparison_observes_prerelease_precedence_and_ignores_build_metadata():
    assert compare_versions("1.0.0-alpha.2", "1.0.0-alpha.10") < 0
    assert compare_versions("1.0.0-alpha", "1.0.0") < 0
    assert compare_versions("1.0.0+build.1", "1.0.0+build.2") == 0
    assert compare_versions("2.0.0", "1.99.99") > 0


@pytest.mark.parametrize(
    ("version", "constraint", "expected"),
    [
        ("1.2.3", ">=1.0.0 <2.0.0", True),
        ("2.0.0", ">=1.0.0 <2.0.0", False),
        ("1.2.3", "=1.2.3", True),
        ("1.2.4", "<=1.2.3", False),
        ("1.2.3-beta.1", "<1.2.3", True),
    ],
)
def test_version_range_comparators(version, constraint, expected):
    assert version_satisfies(version, constraint) is expected


@pytest.mark.parametrize("constraint", ["", "^1.2.3", "~1.2.3", "1.2.3", ">=1.0.0, <2.0.0", ">=1.0.0 >=1.1.0"])
def test_rejects_ranges_outside_manifest_grammar(constraint):
    with pytest.raises(ProviderResolutionError):
        version_satisfies("1.2.3", constraint)


def test_reuses_one_installed_verified_provider_that_matches_its_manifest_definition():
    result = resolve()
    assert result["executable"] is True
    assert len(result["resolutions"]) == 1
    assert result["resolutions"][0]["status"] == "reused"
    assert result["resolutions"][0]["selected_installation_id"] == "prv_001"


def test_proposed_package_provider_is_a_provisioning_candidate_not_an_installed_reuse():
    proposed = provider_definition()
    proposed["status"] = "proposed"
    result = resolve(definitions=[proposed], snapshot=state(providers=[]))
    assert result["resolutions"][0]["status"] == "provisioning_required"
    assert result["resolutions"][0]["provider_definitions"][0]["source_status"] == "proposed"


def test_does_not_reuse_unverified_or_non_installed_provider():
    for changes in (
        {"verification_status": "pending"},
        {"verification_status": "failed"},
        {"lifecycle_state": "staged"},
        {"lifecycle_state": "removing"},
    ):
        result = resolve(snapshot=state(providers=[installation(**changes)]))
        assert result["resolutions"][0]["status"] == "provisioning_required"
        assert result["executable"] is False


def test_reports_missing_and_optional_missing_provider_differently():
    missing = resolve(definitions=[], snapshot=state(providers=[]))
    assert missing["resolutions"][0]["status"] == "missing"
    assert missing["executable"] is False

    optional = resolve(
        req=requirement(optional=True),
        definitions=[],
        snapshot=state(providers=[]),
    )
    assert optional["resolutions"][0]["status"] == "optional_missing"
    assert optional["executable"] is True


def test_reports_incompatible_kind_and_version_and_rejects_invalid_scope_contract():
    wrong_kind = provider_definition(kind="service", scope="service-instance", instances={"cardinality": "single", "sharing": "shared"}, provisioning={"strategy": "managed-service"})
    result = resolve(definitions=[wrong_kind], snapshot=state(providers=[]))
    assert result["resolutions"][0]["status"] == "incompatible_kind"

    wrong_version = provider_definition(version="2.0.0")
    result = resolve(definitions=[wrong_version], snapshot=state(providers=[]))
    assert result["resolutions"][0]["status"] == "incompatible_version"

    with pytest.raises(ProviderResolutionError):
        resolve(req=requirement(scopes=["provider-isolated"]))


def test_reports_singleton_conflict_without_replacing_existing_version():
    definition = provider_definition(coexistence="singleton")
    existing = installation(coexistence="singleton", provider_version="1.0.0")
    result = resolve(
        req=requirement(version=">=1.2.0"),
        definitions=[definition],
        snapshot=state(providers=[existing]),
    )
    assert result["resolutions"][0]["status"] == "singleton_conflict"
    assert result["resolutions"][0]["candidate_installation_ids"] == ["prv_001"]


def test_reports_multiple_compatible_installations_as_ambiguous():
    second = installation(
        installation_id="prv_002",
        location_id="providers/prv_002",
    )
    result = resolve(snapshot=state(providers=[installation(), second]))
    assert result["resolutions"][0]["status"] == "ambiguous"
    assert result["resolutions"][0]["candidate_installation_ids"] == ["prv_001", "prv_002"]


def test_user_selected_policy_never_auto_selects_even_one_candidate():
    result = resolve(req=requirement(selection="user-selected"))
    assert result["resolutions"][0]["status"] == "selection_required"
    assert result["resolutions"][0]["selected_installation_id"] is None
    assert len(result["resolutions"]) == 1


def test_dedicated_policy_does_not_reuse_shared_provider():
    result = resolve(req=requirement(selection="dedicated"))
    assert result["resolutions"][0]["status"] == "provisioning_required"


def test_dedicated_provider_is_not_shared_between_different_consumers():
    definition = provider_definition(instances={"cardinality": "single", "sharing": "dedicated"})
    installed = installation(instances={"cardinality": "single", "sharing": "dedicated"})
    edge = {
        "edge_id": "edge_001",
        "consumer": {"plugin_id": "another.plugin", "component_id": "tool", "instance_id": None},
        "requirement_id": "database",
        "provider_id": "com.example.database",
        "provider_installation_id": "prv_001",
        "resource_id": None,
        "state": "committed",
    }
    result = resolve(
        req=requirement(selection="dedicated"),
        definitions=[definition],
        snapshot=state(providers=[installed], consumers=[edge]),
    )
    assert result["resolutions"][0]["status"] == "provisioning_required"


def test_pending_removal_edge_still_reserves_dedicated_provider():
    definition = provider_definition(instances={"cardinality": "single", "sharing": "dedicated"})
    installed = installation(instances={"cardinality": "single", "sharing": "dedicated"})
    edge = {
        "edge_id": "edge_001",
        "consumer": {"plugin_id": "another.plugin", "component_id": "tool", "instance_id": None},
        "requirement_id": "database",
        "provider_id": "com.example.database",
        "provider_installation_id": "prv_001",
        "resource_id": None,
        "state": "pending_removal",
    }
    result = resolve(
        req=requirement(selection="dedicated"),
        definitions=[definition],
        snapshot=state(providers=[installed], consumers=[edge]),
    )
    assert result["resolutions"][0]["status"] == "provisioning_required"


def test_unsupported_provider_strategy_is_reported_without_fallback():
    unsupported = provider_definition(provisioning={"strategy": "generic-installer"})
    result = resolve(definitions=[unsupported], snapshot=state(providers=[]))
    assert result["resolutions"][0]["status"] == "unsupported_strategy"
    assert result["executable"] is False


@pytest.mark.parametrize("strategy", ["managed-service", "managed-service-archive"])
def test_service_provider_strategies_are_provisionable(strategy):
    definition = provider_definition(
        kind="service",
        scope="service-instance",
        provisioning={"strategy": strategy},
    )
    result = resolve(
        req=requirement(
            kind="service",
            scopes=["service-instance"],
        ),
        definitions=[definition],
        snapshot=state(providers=[]),
    )
    resolution = result["resolutions"][0]
    assert resolution["status"] == "provisioning_required"
    assert resolution["provider_definitions"][0]["provider"]["provisioning"]["strategy"] == strategy
    # The required dependency remains blocking until installation completes.
    assert resolution["blocking"] is True
    assert result["executable"] is False


def test_existing_binding_for_same_consumer_is_preserved_over_new_candidates():
    edge = {
        "edge_id": "edge_001",
        "consumer": CONSUMER,
        "requirement_id": "database",
        "provider_id": "com.example.database",
        "provider_installation_id": "prv_001",
        "resource_id": None,
        "state": "committed",
    }
    second = installation(installation_id="prv_002", location_id="providers/prv_002")
    result = resolve(snapshot=state(providers=[installation(), second], consumers=[edge]))
    assert result["resolutions"][0]["selected_installation_id"] == "prv_001"
    assert result["resolutions"][0]["existing_binding"] is True


def test_incompatible_existing_binding_is_not_silently_replaced():
    edge = {
        "edge_id": "edge_001",
        "consumer": CONSUMER,
        "requirement_id": "database",
        "provider_id": "com.example.database",
        "provider_installation_id": "prv_001",
        "resource_id": None,
        "state": "committed",
    }
    old = installation(provider_version="0.9.0")
    newer = installation(installation_id="prv_002", location_id="providers/prv_002")
    result = resolve(snapshot=state(providers=[old, newer], consumers=[edge]))
    assert result["resolutions"][0]["status"] == "existing_binding_unavailable"
    assert result["resolutions"][0]["selected_installation_id"] is None
    assert result["executable"] is False


def test_duplicate_provider_declarations_from_different_packages_are_not_arbitrarily_selected():
    second = provider_definition()
    second["plugin_id"] = "another.provider"
    result = resolve(definitions=[provider_definition(), second])
    assert result["resolutions"][0]["status"] == "definition_conflict"
    assert result["executable"] is False


def test_application_capability_is_reported_but_remains_unbound_and_blocking():
    req = requirement(
        provider="com.example.application",
        kind="application-capability",
        scopes=["application"],
    )
    result = resolve(
        req=req,
        definitions=[],
        snapshot=state(providers=[]),
        application_capabilities=[{
            "id": "com.example.application",
            "version": "1.0.0",
            "kind": "application-capability",
            "scope": "application",
        }],
    )
    assert result["resolutions"][0]["status"] == "matched_external_unbound"
    assert result["resolutions"][0]["blocking"] is True
    assert result["executable"] is False


def test_resolution_does_not_mutate_input_snapshots():
    definitions = [provider_definition()]
    snapshot = state()
    before_definitions = deepcopy(definitions)
    before_snapshot = deepcopy(snapshot)
    resolve(definitions=definitions, snapshot=snapshot)
    assert definitions == before_definitions
    assert snapshot == before_snapshot


def test_invalid_consumer_identity_is_rejected():
    with pytest.raises(ProviderResolutionError):
        resolve_provider_requirements(
            requirements=[requirement()],
            provider_definitions=[provider_definition()],
            state_snapshot=state(),
            consumer={"plugin_id": "consumer.plugin"},
        )


def test_changed_service_archive_generated_file_contract_is_not_reused():
    content = 'VERSION_STRING = "2026.12.18\\n"'
    digest = __import__("hashlib").sha256(content.encode("utf-8")).hexdigest()
    archive = {
        "url": "https://example.com/searxng.tar.gz",
        "sha256": "a" * 64,
        "revision": "abcdef1234567",
        "strip_prefix": "searxng",
        "generated_files": [{"path": "searx/version_frozen.py", "content": content, "sha256": digest}],
    }
    definition = provider_definition(
        kind="service",
        scope="service-instance",
        provisioning={"strategy": "managed-service-archive", "archive": archive},
    )
    old_installation = installation(
        kind="service",
        scope="service-instance",
        provisioning={
            "strategy": "managed-service-archive",
            "archive": {
                "url": archive["url"],
                "sha256": archive["sha256"],
                "revision": archive["revision"],
                "strip_prefix": archive["strip_prefix"],
            },
        },
    )
    result = resolve(
        req=requirement(kind="service", scopes=["service-instance"]),
        definitions=[definition],
        snapshot=state(providers=[old_installation]),
    )
    assert result["resolutions"][0]["status"] == "provisioning_required"
    assert result["resolutions"][0]["selected_installation_id"] is None
