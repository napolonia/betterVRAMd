from copy import deepcopy
import json
from pathlib import Path

import pytest

from vramd.plugins.installation_manager_state import InstallationManagerStateStore, manager_graph_snapshot_digest
from vramd.plugins.installation_manager_plans import (
    InstallationPlanError,
    build_install_preview_plan,
    build_package_install_preview_plan,
    build_package_update_preview_plan,
    build_uninstall_preview_plan,
    canonical_json_digest,
    operation_id_for_plan,
)
from vramd.plugins.installation_manager_api import (
    audit_registered_provider_graph,
    bootstrap_registered_provider_graph,
    build_inspected_package_install_plan,
    build_inspected_package_update_plan,
)


CONSUMER = {
    "plugin_id": "consumer.plugin",
    "component_id": "search",
    "instance_id": None,
}


def provider_definition(*, status="installed", kind="integration", scope="package", provisioning=None):
    provider = {
        "id": "com.example.database",
        "version": "1.2.3",
        "kind": kind,
        "coexistence": "side-by-side",
        "scope": scope,
        "instances": {"cardinality": "single", "sharing": "shared"} if kind in {"integration", "service"} else None,
        "provisioning": provisioning or {
            "strategy": "package-payload" if kind == "integration" else (
                "managed-service" if kind == "service" else "python-wheel-set"
            ),
            "lockfile": "locks/runtime.json" if kind == "python-runtime" else None,
        },
    }
    return {
        "plugin_id": "consumer.plugin" if status == "proposed" else "database.provider",
        "component_id": "search" if status == "proposed" else "database",
        "status": status,
        "provides": [provider],
    }


def provider_installation():
    return {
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


def requirement(**changes):
    result = {
        "id": "database",
        "provider": "com.example.database",
        "version": ">=1.0.0 <2.0.0",
        "kind": "integration",
        "scopes": ["package"],
        "selection": "reuse-compatible",
        "optional": False,
    }
    result.update(changes)
    return result


def snapshot(*, providers=None):
    return {
        "providers": [provider_installation()] if providers is None else providers,
        "consumers": [],
        "resources": [],
        "user_intents": [],
    }


def source_pin(**changes):
    result = {
        "source_type": "package-payload",
        "canonical_source": None,
        "artifact": "consumer.plugin-1.0.0.bvrplugin",
        "sha256": "a" * 64,
        "lock_reference": None,
    }
    result.update(changes)
    return result


def build(**changes):
    args = {
        "package_id": "consumer.plugin",
        "package_version": "1.0.0",
        "component_id": "search",
        "requirements": [requirement()],
        "provider_definitions": [provider_definition()],
        "state_snapshot": snapshot(),
        "consumer": CONSUMER,
        "package_source": source_pin(),
    }
    args.update(changes)
    return build_install_preview_plan(**args)


def test_web_search_manifest_builds_complete_provider_consumer_graph():
    manifest_path = (
        Path(__file__).resolve().parents[1]
        / "packages" / "web-search" / "manifest.json"
    )
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    plan = build_inspected_package_install_plan(
        package_path="web-search-0.2.5.bvrplugin",
        package_manifest=manifest,
        package_sha256="a" * 64,
        installed_manifests=[],
        state_snapshot={
            "providers": [],
            "consumers": [],
            "resources": [],
            "user_intents": [],
        },
    )

    expected_provider_ids = {
        "org.bettervramd.web-search.integration",
        "org.bettervramd.web-search.integration-python",
        "org.bettervramd.web-search.engine",
        "org.bettervramd.web-search.engine-python",
    }
    assert plan["executable"] is True
    assert {
        item["provider_id"]
        for item in plan["proposed_provider_installations"]
    } == expected_provider_ids
    assert len(plan["proposed_consumer_edges"]) == 4

    edge_bindings = {
        (item["consumer"]["component_id"], item["provider_id"])
        for item in plan["proposed_consumer_edges"]
    }
    assert edge_bindings == {
        ("web-search", "org.bettervramd.web-search.integration"),
        ("searxng-mcp", "org.bettervramd.web-search.engine"),
        ("searxng-mcp", "org.bettervramd.web-search.integration-python"),
        ("searxng-engine", "org.bettervramd.web-search.engine-python"),
    }


def test_package_update_preview_releases_old_edge_and_reuses_shared_provider():
    state = snapshot()
    state["consumers"] = [
        {
            "edge_id": "old_edge",
            "consumer": CONSUMER,
            "requirement_id": "database",
            "provider_id": "com.example.database",
            "provider_installation_id": "prv_001",
            "resource_id": None,
            "state": "committed",
        },
        {
            "edge_id": "other_edge",
            "consumer": {"plugin_id": "other.plugin", "component_id": "search", "instance_id": None},
            "requirement_id": "database",
            "provider_id": "com.example.database",
            "provider_installation_id": "prv_001",
            "resource_id": None,
            "state": "committed",
        },
    ]
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "consumer.plugin", "component_id": None},
        "released_consumer_edges": [{"edge_id": "old_edge"}],
        "provider_decisions": [{
            "provider_installation_id": "prv_001",
            "supplier_plugin_id": None,
            "action": "retain_shared",
        }],
        "resource_decisions": [],
        "warnings": [],
        "executable": True,
        "plan_digest": "b" * 64,
    }
    replacement = build(state_snapshot=snapshot())
    plan = build_package_update_preview_plan(
        package_id="consumer.plugin",
        state_snapshot=state,
        removal_plan=removal,
        replacement_install_plan=replacement,
    )

    assert plan["operation_type"] == "update"
    assert plan["executable"] is True
    assert plan["remove_consumer_edge_ids"] == ["old_edge"]
    assert plan["remove_provider_installation_ids"] == []
    assert plan["proposed_consumer_edges"][0]["provider_installation_id"] == "prv_001"
    assert plan["manager_graph_snapshot_digest"] == manager_graph_snapshot_digest(state)



def test_inspected_package_update_plan_pins_source_and_excludes_old_package_edges():
    state = snapshot()
    old_edge = {
        "edge_id": "old_edge",
        "consumer": CONSUMER,
        "requirement_id": "legacy",
        "provider_id": "com.example.database",
        "provider_installation_id": "prv_001",
        "resource_id": None,
        "state": "committed",
    }
    state["consumers"] = [old_edge]
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "consumer.plugin", "component_id": None},
        "released_consumer_edges": [{"edge_id": "old_edge"}],
        "provider_decisions": [],
        "resource_decisions": [],
        "warnings": [],
        "executable": True,
        "plan_digest": "b" * 64,
    }
    manifest = {
        "plugin": {"id": "consumer.plugin", "version": "2.0.0"},
        "components": [{"id": "search", "requires": [], "provides": []}],
    }
    plan = build_inspected_package_update_plan(
        package_path="/tmp/consumer.plugin-2.0.0.bvrplugin",
        package_manifest=manifest,
        package_sha256="c" * 64,
        installed_manifests=[
            ("consumer.plugin", {"components": []}, "installed"),
            ("other.plugin", {"components": []}, "installed"),
        ],
        state_snapshot=state,
        removal_plan=removal,
    )

    assert plan["operation_type"] == "update"
    assert plan["package"] == {"plugin_id": "consumer.plugin", "version": "2.0.0"}
    assert plan["package_source"]["sha256"] == "c" * 64
    assert plan["remove_consumer_edge_ids"] == ["old_edge"]
    assert plan["proposed_consumer_edges"] == []
    assert plan["manager_graph_snapshot_digest"] == manager_graph_snapshot_digest(state)

def test_inspected_package_update_plan_records_shared_service_generated_files():
    archive = {
        "url": "https://example.invalid/service.tar.gz",
        "sha256": "a" * 64,
        "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
        "strip_prefix": "service-source",
        "generated_files": [{
            "path": "config/generated.json",
            "content": '{"enabled":true}',
            "sha256": __import__("hashlib").sha256(b'{"enabled":true}').hexdigest(),
        }],
    }
    installed_provider = {
        "installation_id": "prv_shared_service",
        "provider_id": "example.search-service",
        "provider_version": "1.2.3",
        "kind": "service",
        "scope": "service-instance",
        "provisioning": {"strategy": "managed-service-archive", "archive": {
            key: value for key, value in archive.items() if key != "generated_files"
        }},
        "lifecycle_state": "installed",
        "verification_status": "verified",
    }
    state = snapshot(providers=[installed_provider])
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "consumer.plugin", "component_id": None},
        "released_consumer_edges": [],
        "provider_decisions": [{
            "provider_installation_id": "prv_shared_service",
            "supplier_plugin_id": "other.plugin",
            "action": "retain_shared",
        }],
        "resource_decisions": [],
        "warnings": [],
        "executable": True,
        "plan_digest": "b" * 64,
    }
    manifest = {
        "plugin": {"id": "consumer.plugin", "version": "2.0.0"},
        "components": [{
            "id": "search",
            "requires": [],
            "provides": [{
                "id": "example.search-service",
                "version": "1.2.3",
                "kind": "service",
                "scope": "service-instance",
                "provisioning": {"strategy": "managed-service-archive", "archive": archive},
            }],
        }],
    }

    plan = build_inspected_package_update_plan(
        package_path="/tmp/consumer.plugin-2.0.0.bvrplugin",
        package_manifest=manifest,
        package_sha256="c" * 64,
        installed_manifests=[("other.plugin", {"components": []}, "installed")],
        state_snapshot=state,
        removal_plan=removal,
    )

    assert plan["generated_service_file_reconciliations"] == [{
        "provider_installation_id": "prv_shared_service",
        "provider_record_digest": canonical_json_digest(installed_provider),
        "provisioning": {
            "strategy": "managed-service-archive",
            "archive": archive,
        },
        "generated_files": archive["generated_files"],
    }]
    assert plan["plan_digest"] == canonical_json_digest({
        key: value for key, value in plan.items() if key != "plan_digest"
    })


def test_package_update_retains_unchanged_consumer_edge_to_reused_provider():
    state = snapshot()
    replacement = build(state_snapshot=state)
    old_edge = {
        **replacement["proposed_consumer_edges"][0],
        "state": "committed",
    }
    state["consumers"] = [old_edge]
    replacement = build(state_snapshot=state)
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "consumer.plugin", "component_id": None},
        "released_consumer_edges": [old_edge],
        "provider_decisions": [],
        "resource_decisions": [],
        "warnings": [],
        "executable": True,
        "plan_digest": "b" * 64,
    }

    plan = build_package_update_preview_plan(
        package_id="consumer.plugin",
        state_snapshot=state,
        removal_plan=removal,
        replacement_install_plan=replacement,
    )

    assert plan["executable"] is True
    assert plan["remove_consumer_edge_ids"] == []
    assert plan["proposed_consumer_edges"] == []


def test_package_update_rejects_same_edge_id_with_changed_binding_details():
    state = snapshot()
    replacement = build(state_snapshot=state)
    old_edge = {
        **replacement["proposed_consumer_edges"][0],
        "state": "committed",
    }
    state["consumers"] = [old_edge]
    replacement = build(state_snapshot=state)
    replacement["proposed_consumer_edges"][0]["resource_id"] = "res_changed"
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "consumer.plugin", "component_id": None},
        "released_consumer_edges": [old_edge],
        "provider_decisions": [],
        "resource_decisions": [],
        "warnings": [],
        "executable": True,
        "plan_digest": "b" * 64,
    }

    with pytest.raises(InstallationPlanError) as error:
        build_package_update_preview_plan(
            package_id="consumer.plugin",
            state_snapshot=state,
            removal_plan=removal,
            replacement_install_plan=replacement,
        )

    assert error.value.code == "update_identity_conflict"
    assert "different binding details" in str(error.value)


def test_package_update_preview_rejects_blocked_removal_or_replacement():
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "consumer.plugin", "component_id": None},
        "executable": False,
    }
    with pytest.raises(InstallationPlanError) as error:
        build_package_update_preview_plan(
            package_id="consumer.plugin",
            state_snapshot=snapshot(),
            removal_plan=removal,
            replacement_install_plan=build(),
        )
    assert error.value.code == "update_plan_blocked"


def test_package_update_preview_reports_replacement_blocker_details():
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "consumer.plugin", "component_id": None},
        "executable": True,
    }
    replacement = build()
    replacement["executable"] = False
    replacement["blocking_issues"] = [{
        "code": "missing",
        "component_id": "search",
        "requirement_id": "database",
        "provider_id": "com.example.database",
        "message": "No compatible installed provider was found.",
    }]

    with pytest.raises(InstallationPlanError) as error:
        build_package_update_preview_plan(
            package_id="consumer.plugin",
            state_snapshot=snapshot(),
            removal_plan=removal,
            replacement_install_plan=replacement,
        )

    assert error.value.code == "update_plan_blocked"
    assert "replacement: missing" in str(error.value)
    assert "component_id=search" in str(error.value)
    assert "requirement_id=database" in str(error.value)
    assert "No compatible installed provider was found." in str(error.value)


def test_reused_provider_creates_only_a_staged_consumer_edge():
    plan = build()
    assert plan["executable"] is True
    assert plan["proposed_provider_installations"] == []
    assert plan["proposed_resources"] == []
    assert len(plan["proposed_consumer_edges"]) == 1
    edge = plan["proposed_consumer_edges"][0]
    assert edge["provider_installation_id"] == "prv_001"
    assert edge["state"] == "staged"
    assert edge["action"] == "reuse"


def test_proposed_provider_creates_deterministic_provisioning_intent_and_source_pin():
    proposed = provider_definition(status="proposed")
    plan = build(
        provider_definitions=[proposed],
        state_snapshot=snapshot(providers=[]),
    )
    assert plan["executable"] is True
    assert len(plan["proposed_provider_installations"]) == 1
    provider = plan["proposed_provider_installations"][0]
    assert provider["action"] == "provision"
    assert provider["source"]["artifact"] == "consumer.plugin-1.0.0.bvrplugin"
    assert provider["source"]["sha256"] == "a" * 64
    assert provider["location_id"] == "packages/consumer.plugin"
    assert plan["proposed_consumer_edges"][0]["provider_installation_id"] == provider["installation_id"]
    assert plan["confirmations"][0]["code"] == "provision_provider"
    assert build(
        provider_definitions=[proposed],
        state_snapshot=snapshot(providers=[]),
    )["plan_digest"] == plan["plan_digest"]


def test_multiple_requirements_reuse_one_proposed_provider_installation():
    proposed = provider_definition(status="proposed")
    second_requirement = requirement(id="database_secondary")
    plan = build(
        requirements=[requirement(), second_requirement],
        provider_definitions=[proposed],
        state_snapshot=snapshot(providers=[]),
    )
    assert len(plan["proposed_provider_installations"]) == 1
    assert len(plan["proposed_consumer_edges"]) == 2
    assert len({edge["provider_installation_id"] for edge in plan["proposed_consumer_edges"]}) == 1


def test_python_runtime_proposal_includes_provider_isolated_environment_resource():
    proposed = provider_definition(
        status="proposed",
        kind="python-runtime",
        scope="provider-isolated",
    )
    req = requirement(kind="python-runtime", scopes=["provider-isolated"])
    plan = build(
        requirements=[req],
        provider_definitions=[proposed],
        state_snapshot=snapshot(providers=[]),
    )
    assert plan["executable"] is True
    assert len(plan["proposed_resources"]) == 1
    resource = plan["proposed_resources"][0]
    assert resource["kind"] == "python-environment"
    assert resource["provider_installation_id"] == plan["proposed_provider_installations"][0]["installation_id"]
    assert plan["proposed_consumer_edges"][0]["resource_id"] == resource["resource_id"]


def test_missing_required_provider_blocks_plan_but_optional_missing_is_warning():
    blocked = build(provider_definitions=[], state_snapshot=snapshot(providers=[]))
    assert blocked["executable"] is False
    assert blocked["blocking_issues"][0]["code"] == "missing"

    optional = build(
        requirements=[requirement(optional=True)],
        provider_definitions=[],
        state_snapshot=snapshot(providers=[]),
    )
    assert optional["executable"] is True
    assert optional["warnings"][0]["code"] == "optional_missing"


def test_ambiguous_or_unbound_resolution_cannot_be_executable():
    second = deepcopy(provider_installation())
    second["installation_id"] = "prv_002"
    second["location_id"] = "providers/prv_002"
    plan = build(state_snapshot=snapshot(providers=[provider_installation(), second]))
    assert plan["executable"] is False
    assert plan["blocking_issues"][0]["code"] == "ambiguous"


def test_snapshot_and_plan_digests_use_canonical_json():
    assert canonical_json_digest({"b": 2, "a": 1}) == canonical_json_digest({"a": 1, "b": 2})
    first = build()
    second = build()
    assert first["input_snapshot_digest"] == second["input_snapshot_digest"]
    assert first["plan_digest"] == second["plan_digest"]
    digest_input = {key: value for key, value in first.items() if key != "plan_digest"}
    assert canonical_json_digest(digest_input) == first["plan_digest"]


def test_preview_is_read_only_and_does_not_mutate_any_input():
    args = {
        "package_id": "consumer.plugin",
        "package_version": "1.0.0",
        "component_id": "search",
        "requirements": [requirement()],
        "provider_definitions": [provider_definition()],
        "state_snapshot": snapshot(),
        "consumer": deepcopy(CONSUMER),
        "package_source": source_pin(),
    }
    before = deepcopy(args)
    build_install_preview_plan(**args)
    assert args == before


def test_consumer_target_must_match_package_and_component():
    with pytest.raises(InstallationPlanError) as error:
        build(consumer={"plugin_id": "other.plugin", "component_id": "search", "instance_id": None})
    assert error.value.code == "consumer_target_mismatch"


def test_invalid_upstream_source_pin_is_rejected():
    with pytest.raises(InstallationPlanError) as error:
        build(package_source=source_pin(source_type="python-index", canonical_source="https://pypi.org/simple", sha256=None))
    assert error.value.code == "invalid_source_pin"



def uninstall_edge(edge_id, plugin_id, component_id, *, resource_id=None, state="committed"):
    return {
        "edge_id": edge_id,
        "consumer": {"plugin_id": plugin_id, "component_id": component_id, "instance_id": None},
        "requirement_id": "database",
        "provider_id": "com.example.database",
        "provider_installation_id": "prv_001",
        "resource_id": resource_id,
        "state": state,
    }


def managed_resource(*, retention="remove_with_provider", cleanup="none"):
    return {
        "resource_id": "res_001",
        "kind": "service-instance",
        "provider_installation_id": "prv_001",
        "location_id": "resources/res_001",
        "data_location_id": "resources/res_001/data",
        "config_location_id": "resources/res_001/config",
        "retention_policy": retention,
        "cleanup_state": cleanup,
        "created_at": "2026-12-19T00:00:00+00:00",
        "updated_at": "2026-12-19T00:00:00+00:00",
    }


def uninstall_snapshot(*, edges=None, resources=None, intents=None):
    return {
        "providers": [provider_installation()],
        "consumers": [uninstall_edge("edge_a", "consumer.plugin", "search", resource_id="res_001")] if edges is None else edges,
        "resources": [managed_resource()] if resources is None else resources,
        "user_intents": [] if intents is None else intents,
    }


def uninstall(**changes):
    args = {
        "package_id": "consumer.plugin",
        "state_snapshot": uninstall_snapshot(),
    }
    args.update(changes)
    return build_uninstall_preview_plan(**args)


def test_uninstall_releases_only_target_edges_and_retains_shared_provider():
    edges = [
        uninstall_edge("edge_a", "consumer.plugin", "search", resource_id="res_001"),
        uninstall_edge("edge_b", "second.consumer", "tool", resource_id="res_001"),
    ]
    plan = uninstall(
        state_snapshot=uninstall_snapshot(edges=edges),
        provider_ownership=[{
            "provider_installation_id": "prv_001",
            "supplier_plugin_id": "database.provider",
            "supplier_component_id": "database",
            "ownership": "package-owned",
        }],
    )
    assert plan["executable"] is True
    assert [edge["edge_id"] for edge in plan["released_consumer_edges"]] == ["edge_a"]
    assert plan["unchanged_target_edges"] == []
    provider = plan["provider_decisions"][0]
    assert provider["action"] == "retain_shared"
    assert provider["remaining_consumer_edge_ids"] == ["edge_b"]
    resource = plan["resource_decisions"][0]
    assert resource["action"] == "retain_shared"
    assert resource["remaining_consumer_edge_ids"] == ["edge_b"]


def test_package_update_reuses_provider_owned_by_another_installed_package():
    state = snapshot()
    state["consumers"] = [{
        "edge_id": "old_edge",
        "consumer": CONSUMER,
        "requirement_id": "database",
        "provider_id": "com.example.database",
        "provider_installation_id": "prv_001",
        "resource_id": None,
        "state": "committed",
    }]
    ownership = [{
        "provider_installation_id": "prv_001",
        "supplier_plugin_id": "database.provider",
        "supplier_component_id": "database",
        "ownership": "package-owned",
    }]
    removal = build_uninstall_preview_plan(
        package_id="consumer.plugin",
        state_snapshot=state,
        provider_ownership=ownership,
    )
    assert removal["executable"] is True
    assert removal["provider_decisions"][0]["action"] == "retain_supplier_package"

    provider_manifest = {
        "components": [{
            "id": "database",
            "provides": provider_definition(status="installed")["provides"],
        }],
    }
    replacement_manifest = {
        "plugin": {"id": "consumer.plugin", "version": "2.0.0"},
        "components": [{
            "id": "search",
            "requires": [requirement()],
            "provides": [],
        }],
    }
    plan = build_inspected_package_update_plan(
        package_path="/tmp/consumer.plugin-2.0.0.bvrplugin",
        package_manifest=replacement_manifest,
        package_sha256="c" * 64,
        installed_manifests=[
            ("consumer.plugin", {"components": []}, "installed"),
            ("database.provider", provider_manifest, "installed"),
        ],
        state_snapshot=state,
        removal_plan=removal,
    )

    assert plan["executable"] is True
    assert plan["remove_consumer_edge_ids"] == ["old_edge"]
    assert plan["remove_provider_installation_ids"] == []
    assert plan["proposed_provider_installations"] == []
    assert plan["proposed_consumer_edges"][0]["provider_installation_id"] == "prv_001"


def test_uninstall_retains_explicitly_retained_resource_and_its_provider_record():
    plan = uninstall(state_snapshot=uninstall_snapshot(resources=[managed_resource(retention="retain")]))
    assert plan["executable"] is True
    assert plan["resource_decisions"][0]["action"] == "retain"
    assert plan["provider_decisions"][0]["action"] == "retain_for_resource"


def test_user_choice_retention_requires_intent_and_honors_both_choices():
    missing = uninstall(state_snapshot=uninstall_snapshot(resources=[managed_resource(retention="user_choice")]))
    assert missing["executable"] is False
    assert missing["blocking_issues"][0]["code"] == "retention_choice_missing"

    retained = uninstall(state_snapshot=uninstall_snapshot(
        resources=[managed_resource(retention="user_choice")],
        intents=[{"resource_id": "res_001", "start_override": "automatic", "retain_data": True}],
    ))
    assert retained["executable"] is True
    assert retained["resource_decisions"][0]["action"] == "retain"

    cleanup = uninstall(state_snapshot=uninstall_snapshot(
        resources=[managed_resource(retention="user_choice")],
        intents=[{"resource_id": "res_001", "start_override": "automatic", "retain_data": False}],
    ))
    assert cleanup["executable"] is True
    assert cleanup["resource_decisions"][0]["action"] == "cleanup_eligible"


def test_active_use_defers_manager_owned_provider_and_resource_cleanup():
    plan = uninstall(
        active_references=[{
            "reference_id": "lease_01",
            "provider_installation_id": "prv_001",
            "resource_id": "res_001",
        }],
        provider_ownership=[{
            "provider_installation_id": "prv_001",
            "supplier_plugin_id": "database.provider",
            "supplier_component_id": "database",
            "ownership": "manager-owned",
        }],
    )
    assert plan["executable"] is True
    assert plan["provider_decisions"][0]["action"] == "defer_active_use"
    assert plan["resource_decisions"][0]["action"] == "defer_cleanup"
    assert plan["resource_decisions"][0]["reason"] == "active_use"


def test_supplier_package_removal_requires_proven_manager_owned_provider_for_remaining_consumers():
    # This case isolates provider supplier-ownership decisions. Do not attach
    # a resource ID because the fixture intentionally has no resource record.
    edges = [
        uninstall_edge("edge_a", "consumer.plugin", "search"),
        uninstall_edge("edge_b", "second.consumer", "tool"),
    ]
    state = uninstall_snapshot(edges=edges, resources=[])
    ownership = [{
        "provider_installation_id": "prv_001",
        "supplier_plugin_id": "consumer.plugin",
        "supplier_component_id": "search",
        "ownership": "manager-owned",
    }]
    safe = uninstall(state_snapshot=state, provider_ownership=ownership)
    assert safe["executable"] is True
    assert safe["provider_decisions"][0]["action"] == "retain_shared"

    package_owned = [dict(ownership[0], ownership="package-owned")]
    blocked = uninstall(state_snapshot=state, provider_ownership=package_owned)
    assert blocked["executable"] is False
    assert blocked["provider_decisions"][0]["action"] == "blocked_supplier_ownership"
    assert blocked["blocking_issues"][0]["code"] == "provider_payload_package_owned"

    unknown = uninstall(state_snapshot=state)
    assert unknown["executable"] is False
    assert unknown["blocking_issues"][0]["code"] == "supplier_ownership_unproven"


def test_uninstall_leaves_noncommitted_target_edges_unchanged():
    edges = [
        uninstall_edge("edge_a", "consumer.plugin", "search", state="staged"),
        uninstall_edge("edge_b", "consumer.plugin", "search", state="pending_removal"),
    ]
    plan = uninstall(state_snapshot=uninstall_snapshot(edges=edges, resources=[]))
    assert plan["released_consumer_edges"] == []
    assert [edge["edge_id"] for edge in plan["unchanged_target_edges"]] == ["edge_a", "edge_b"]
    assert plan["provider_decisions"] == []



def test_uninstall_does_not_treat_staged_provider_as_installed_cleanup():
    staged = provider_installation()
    staged["lifecycle_state"] = "staged"
    state = uninstall_snapshot()
    state["providers"] = [staged]
    plan = uninstall(state_snapshot=state)
    assert plan["executable"] is False
    assert plan["provider_decisions"][0]["action"] == "blocked_provider_state"
    assert plan["blocking_issues"][0]["code"] == "provider_not_installed"


def test_uninstall_preview_is_deterministic_and_does_not_mutate_snapshots():
    state = uninstall_snapshot()
    active = [{
        "reference_id": "lease_01",
        "provider_installation_id": "prv_001",
        "resource_id": "res_001",
    }]
    before_state = deepcopy(state)
    before_active = deepcopy(active)
    first = uninstall(state_snapshot=state, active_references=active)
    second = uninstall(state_snapshot=state, active_references=active)
    assert first["plan_digest"] == second["plan_digest"]
    assert state == before_state
    assert active == before_active
    digest_input = {key: value for key, value in first.items() if key != "plan_digest"}
    assert canonical_json_digest(digest_input) == first["plan_digest"]


def test_component_uninstall_only_releases_edges_for_that_component():
    edges = [
        uninstall_edge("edge_a", "consumer.plugin", "search"),
        uninstall_edge("edge_b", "consumer.plugin", "other"),
    ]
    plan = uninstall(
        component_id="search",
        state_snapshot=uninstall_snapshot(edges=edges, resources=[]),
        provider_ownership=[{
            "provider_installation_id": "prv_001",
            "supplier_plugin_id": "database.provider",
            "supplier_component_id": "database",
            "ownership": "package-owned",
        }],
    )
    assert [edge["edge_id"] for edge in plan["released_consumer_edges"]] == ["edge_a"]
    assert plan["provider_decisions"][0]["remaining_consumer_edge_ids"] == ["edge_b"]



def test_secret_bearing_inputs_are_rejected():
    secret = source_pin()
    secret["api_key"] = "do-not-store"
    with pytest.raises(InstallationPlanError) as error:
        build(package_source=secret)
    assert error.value.code == "secret_in_plan"



def package_plan(**changes):
    args = {
        "package_id": "consumer.plugin",
        "package_version": "1.0.0",
        "components": [
            {"component_id": "search", "requirements": [requirement()]},
            {"component_id": "mcp", "requirements": [requirement(id="database-mcp")]},
        ],
        "provider_definitions": [provider_definition()],
        "state_snapshot": snapshot(),
        "package_source": source_pin(),
    }
    args.update(changes)
    return build_package_install_preview_plan(**args)


def test_package_plan_captures_manager_graph_digest_separately_from_input_digest():
    state = snapshot()
    plan = package_plan(state_snapshot=state)
    assert plan["manager_graph_snapshot_digest"] == manager_graph_snapshot_digest(state)
    assert plan["manager_graph_snapshot_digest"] != plan["input_snapshot_digest"]


def test_package_plan_reuses_one_provider_for_distinct_component_consumers():
    plan = package_plan()
    assert plan["executable"] is True
    assert len(plan["components"]) == 2
    assert plan["proposed_provider_installations"] == []
    assert plan["proposed_resources"] == []
    assert len(plan["proposed_consumer_edges"]) == 2
    assert {
        edge["consumer"]["component_id"]
        for edge in plan["proposed_consumer_edges"]
    } == {"search", "mcp"}
    assert {
        edge["provider_installation_id"]
        for edge in plan["proposed_consumer_edges"]
    } == {"prv_001"}


def test_package_plan_deduplicates_one_proposed_python_provider_across_components():
    proposed = provider_definition(
        status="proposed",
        kind="python-runtime",
        scope="provider-isolated",
    )
    proposed["component_id"] = "shared_runtime"
    requirements = [
        requirement(kind="python-runtime", scopes=["provider-isolated"]),
        requirement(id="database-mcp", kind="python-runtime", scopes=["provider-isolated"]),
    ]
    plan = package_plan(
        components=[
            {"component_id": "search", "requirements": [requirements[0]]},
            {"component_id": "mcp", "requirements": [requirements[1]]},
        ],
        provider_definitions=[proposed],
        state_snapshot=snapshot(providers=[]),
    )
    assert plan["executable"] is True
    assert len(plan["proposed_provider_installations"]) == 1
    assert len(plan["proposed_resources"]) == 1
    assert len(plan["proposed_consumer_edges"]) == 2
    assert {
        edge["provider_installation_id"]
        for edge in plan["proposed_consumer_edges"]
    } == {plan["proposed_provider_installations"][0]["installation_id"]}
    assert {
        edge["consumer"]["component_id"]
        for edge in plan["proposed_consumer_edges"]
    } == {"search", "mcp"}


def test_package_plan_keeps_blocked_component_visible_and_non_executable():
    optional_missing = requirement(
        id="missing-runtime",
        provider="com.example.missing",
        kind="python-runtime",
        scopes=["provider-isolated"],
    )
    plan = package_plan(
        components=[
            {"component_id": "search", "requirements": [requirement()]},
            {"component_id": "mcp", "requirements": [optional_missing]},
        ],
        provider_definitions=[provider_definition()],
        state_snapshot=snapshot(),
    )
    assert plan["executable"] is False
    assert len(plan["proposed_consumer_edges"]) == 1
    assert plan["blocking_issues"][0]["component_id"] == "mcp"
    assert plan["blocking_issues"][0]["requirement_id"] == "missing-runtime"


@pytest.mark.parametrize(
    "components",
    [
        [
            {"component_id": "search", "requirements": []},
            {"component_id": "search", "requirements": []},
        ],
        [{"component_id": "", "requirements": []}],
        [{"component_id": "search", "requirements": "not-a-sequence"}],
        [],
    ],
)
def test_package_plan_rejects_invalid_component_inventory(components):
    with pytest.raises(InstallationPlanError):
        package_plan(components=components)


def test_package_plan_is_deterministic_and_does_not_mutate_snapshot():
    state = snapshot()
    original = deepcopy(state)
    first = package_plan(state_snapshot=state)
    second = package_plan(
        state_snapshot=state,
        components=[
            {"component_id": "mcp", "requirements": [requirement(id="database-mcp")]},
            {"component_id": "search", "requirements": [requirement()]},
        ],
    )
    assert first == second
    assert state == original



def test_package_plan_persists_exact_package_source_pin_and_target_identity():
    source = source_pin(sha256="b" * 64)
    plan = package_plan(package_id="consumer.plugin", package_version="1.0.0", package_source=source)
    assert plan["package"] == {"plugin_id": "consumer.plugin", "version": "1.0.0"}
    assert plan["package_source"] == source
    digest_input = {key: value for key, value in plan.items() if key != "plan_digest"}
    assert canonical_json_digest(digest_input) == plan["plan_digest"]


def test_operation_id_is_stable_for_the_exact_plan_and_changes_with_source_identity():
    first = package_plan()
    repeated = package_plan()
    changed_source = package_plan(package_source=source_pin(sha256="b" * 64))
    first_id = operation_id_for_plan(first)
    assert first_id.startswith("op_")
    assert first_id == operation_id_for_plan(repeated)
    assert first_id != operation_id_for_plan(changed_source)


def test_operation_id_rejects_a_modified_or_undigested_plan():
    plan = package_plan()
    plan["package_source"]["sha256"] = "b" * 64
    with pytest.raises(InstallationPlanError) as error:
        operation_id_for_plan(plan)
    assert error.value.code == "invalid_plan_digest"

    with pytest.raises(InstallationPlanError) as error:
        operation_id_for_plan({"operation_type": "install"})
    assert error.value.code == "invalid_plan_digest"

def test_inspected_package_plan_aggregates_all_components_and_provider_definitions(tmp_path):
    package_manifest = {
        "plugin": {"id": "consumer.plugin", "version": "1.0.0"},
        "components": [
            {"id": "search", "requires": [requirement()]},
            {"id": "report", "requires": [requirement(id="database_report")]},
        ],
    }
    installed_manifest = {
        "plugin": {"id": "database.provider", "version": "1.2.3"},
        "components": [{
            "id": "database",
            "provides": [provider_definition()["provides"][0]],
        }],
    }
    plan = build_inspected_package_install_plan(
        package_path=tmp_path / "consumer.plugin-1.0.0.bvrplugin",
        package_manifest=package_manifest,
        package_sha256="b" * 64,
        installed_manifests=[
            ("database.provider", installed_manifest, "installed"),
            ("broken.plugin", {"components": []}, "broken"),
        ],
        state_snapshot=snapshot(),
    )

    assert plan["executable"] is True
    assert [item["component_id"] for item in plan["components"]] == ["report", "search"]
    assert plan["proposed_provider_installations"] == []
    assert len(plan["proposed_consumer_edges"]) == 2
    assert {edge["provider_installation_id"] for edge in plan["proposed_consumer_edges"]} == {"prv_001"}
    assert plan["package_source"]["sha256"] == "b" * 64


def test_inspected_package_plan_marks_candidate_providers_as_proposed(tmp_path):
    candidate_provider = provider_definition(status="proposed")
    package_manifest = {
        "plugin": {"id": "consumer.plugin", "version": "1.0.0"},
        "components": [{
            "id": "search",
            "requires": [requirement()],
            "provides": candidate_provider["provides"],
        }],
    }
    plan = build_inspected_package_install_plan(
        package_path=tmp_path / "consumer.plugin-1.0.0.bvrplugin",
        package_manifest=package_manifest,
        package_sha256="c" * 64,
        installed_manifests=[],
        state_snapshot=snapshot(providers=[]),
    )

    assert plan["executable"] is True
    assert len(plan["proposed_provider_installations"]) == 1
    assert plan["proposed_provider_installations"][0]["action"] == "provision"

def test_registered_graph_audit_flags_legacy_provider_and_consumer_records_as_unreconciled():
    manifest = {
        "components": [{
            "id": "search",
            "provides": [provider_definition()["provides"][0]],
            "requires": [requirement()],
        }],
    }
    result = audit_registered_provider_graph(
        installed_manifests=[("database.provider", manifest, "installed")],
        state_snapshot=snapshot(providers=[]),
    )

    assert result["ready"] is False
    assert result["status"] == "migration_required"
    assert result["blockers"] == [
        "registered_provider_declarations_unreconciled",
        "registered_consumer_bindings_unreconciled",
    ]
    assert result["untracked_provider_declarations"][0]["status"] == "missing"
    assert result["unreconciled_consumer_requirements"][0]["status"] == "missing"


def test_registered_graph_audit_accepts_exactly_one_verified_provider_and_committed_edge():
    manifest = {
        "components": [{
            "id": "search",
            "provides": [provider_definition()["provides"][0]],
            "requires": [requirement()],
        }],
    }
    edge = {
        "edge_id": "edg_001",
        "consumer": {"plugin_id": "database.provider", "component_id": "search", "instance_id": None},
        "requirement_id": "database",
        "provider_id": "com.example.database",
        "provider_installation_id": "prv_001",
        "resource_id": None,
        "state": "committed",
    }
    result = audit_registered_provider_graph(
        installed_manifests=[("database.provider", manifest, "installed")],
        state_snapshot={
            **snapshot(),
            "consumers": [edge],
        },
    )

    assert result["ready"] is True
    assert result["status"] == "ready"
    assert result["blockers"] == []
    assert result["untracked_provider_declarations"] == []
    assert result["unreconciled_consumer_requirements"] == []


def test_registered_graph_audit_ignores_broken_packages_and_external_capabilities():
    manifest = {
        "components": [{
            "id": "search",
            "provides": [],
            "requires": [{
                "id": "host_api",
                "provider": "com.example.host",
                "version": ">=1.0.0",
                "kind": "application-capability",
                "scopes": ["application"],
                "selection": "reuse-compatible",
                "optional": False,
            }],
        }],
    }
    result = audit_registered_provider_graph(
        installed_manifests=[("broken.plugin", manifest, "broken")],
        state_snapshot=snapshot(providers=[]),
    )

    assert result["ready"] is True
    assert result["registered_provider_declaration_count"] == 0
    assert result["registered_consumer_requirement_count"] == 0

def test_registered_graph_audit_does_not_require_unbound_optional_dependency():
    manifest = {
        "components": [{
            "id": "search",
            "provides": [],
            "requires": [{
                **requirement(),
                "optional": True,
            }],
        }],
    }
    result = audit_registered_provider_graph(
        installed_manifests=[("consumer.plugin", manifest, "installed")],
        state_snapshot=snapshot(providers=[]),
    )

    assert result["ready"] is True
    assert result["status"] == "ready"
    assert result["registered_consumer_requirement_count"] == 1
    assert result["unreconciled_consumer_requirements"] == []


def test_registered_graph_audit_still_rejects_multiple_bindings_for_optional_dependency():
    manifest = {
        "components": [{
            "id": "search",
            "provides": [],
            "requires": [{
                **requirement(),
                "optional": True,
            }],
        }],
    }
    first = {
        "edge_id": "edg_001",
        "consumer": {"plugin_id": "consumer.plugin", "component_id": "search", "instance_id": None},
        "requirement_id": "database",
        "provider_id": "com.example.database",
        "provider_installation_id": "prv_001",
        "resource_id": None,
        "state": "committed",
    }
    second = {**first, "edge_id": "edg_002", "provider_installation_id": "prv_002"}
    result = audit_registered_provider_graph(
        installed_manifests=[("consumer.plugin", manifest, "installed")],
        state_snapshot={**snapshot(), "consumers": [first, second]},
    )

    assert result["ready"] is False
    assert result["unreconciled_consumer_requirements"][0]["status"] == "ambiguous"
    assert result["unreconciled_consumer_requirements"][0]["matching_edge_count"] == 2

def test_bootstrap_registered_provider_graph_adopts_providers_and_unique_consumer_bindings(tmp_path):
    store = InstallationManagerStateStore(tmp_path / "manager.json")
    provider = provider_definition()["provides"][0]
    manifests = [
        ("database.provider", {
            "components": [{"id": "database", "provides": [provider], "requires": []}],
        }, "installed"),
        ("consumer.plugin", {
            "components": [{"id": "search", "provides": [], "requires": [requirement()]}],
        }, "installed"),
    ]

    result = bootstrap_registered_provider_graph(installed_manifests=manifests, store=store)

    state = store.read_state()
    assert len(result["adopted_provider_installation_ids"]) == 1
    assert len(result["created_consumer_edge_ids"]) == 1
    assert result["unresolved_requirements"] == []
    assert len(state["providers"]) == 1
    assert len(state["consumers"]) == 1
    assert state["consumers"][0]["provider_installation_id"] == state["providers"][0]["installation_id"]
    assert audit_registered_provider_graph(
        installed_manifests=manifests,
        state_snapshot=state,
    )["ready"] is True


def test_bootstrap_registered_provider_graph_is_idempotent(tmp_path):
    store = InstallationManagerStateStore(tmp_path / "manager.json")
    provider = provider_definition()["provides"][0]
    manifests = [
        ("database.provider", {
            "components": [{"id": "database", "provides": [provider], "requires": []}],
        }, "installed"),
        ("consumer.plugin", {
            "components": [{"id": "search", "provides": [], "requires": [requirement()]}],
        }, "installed"),
    ]

    first = bootstrap_registered_provider_graph(installed_manifests=manifests, store=store)
    second = bootstrap_registered_provider_graph(installed_manifests=manifests, store=store)

    assert len(first["adopted_provider_installation_ids"]) == 1
    assert second["adopted_provider_installation_ids"] == []
    assert second["created_consumer_edge_ids"] == []
    assert len(store.read_state()["providers"]) == 1
    assert len(store.read_state()["consumers"]) == 1


def test_bootstrap_registered_provider_graph_leaves_python_runtime_for_provisioning(tmp_path):
    store = InstallationManagerStateStore(tmp_path / "manager.json")
    provider = provider_definition(kind="python-runtime")["provides"][0]
    manifests = [
        ("runtime.provider", {
            "components": [{"id": "runtime", "provides": [provider], "requires": []}],
        }, "installed"),
    ]

    result = bootstrap_registered_provider_graph(installed_manifests=manifests, store=store)

    assert result["adopted_provider_installation_ids"] == []
    assert store.read_state()["providers"] == []




def test_managed_service_proposal_includes_service_instance_resource():
    proposed = provider_definition(
        status="proposed",
        kind="service",
        scope="service-instance",
    )
    req = requirement(kind="service", scopes=["service-instance"])
    plan = build(
        requirements=[req],
        provider_definitions=[proposed],
        state_snapshot=snapshot(providers=[]),
    )

    assert plan["executable"] is True
    provider = plan["proposed_provider_installations"][0]
    assert provider["kind"] == "service"
    assert provider["provisioning"]["strategy"] == "managed-service"
    assert provider["location_id"] == f"services/{provider['installation_id']}"
    assert len(plan["proposed_resources"]) == 1
    resource = plan["proposed_resources"][0]
    assert resource["kind"] == "service-instance"
    assert resource["provider_installation_id"] == provider["installation_id"]
    assert resource["location_id"] == provider["location_id"]
    assert resource["data_location_id"] == f"service-data/{provider['installation_id']}"
    assert resource["config_location_id"] == f"service-config/{provider['installation_id']}"
    assert resource["retention_policy"] == "retain"
    assert plan["proposed_consumer_edges"][0]["resource_id"] == resource["resource_id"]


def test_supplier_package_uninstall_checks_providers_even_without_own_consumer_edges():
    state = uninstall_snapshot(
        edges=[uninstall_edge("edge_other", "second.consumer", "tool")],
        resources=[],
    )
    ownership = [{
        "provider_installation_id": "prv_001",
        "supplier_plugin_id": "consumer.plugin",
        "supplier_component_id": "search",
        "ownership": "package-owned",
    }]

    blocked = uninstall(
        state_snapshot=state,
        provider_ownership=ownership,
    )

    assert blocked["released_consumer_edges"] == []
    assert blocked["executable"] is False
    assert blocked["provider_decisions"][0]["action"] == "blocked_supplier_ownership"
    assert blocked["blocking_issues"][0]["code"] == "provider_payload_package_owned"


def test_supplier_package_uninstall_is_blocked_while_its_provider_is_in_active_use():
    state = uninstall_snapshot(edges=[], resources=[])
    plan = uninstall(
        state_snapshot=state,
        active_references=[{
            "reference_id": "service-lease:prv_001:0",
            "provider_installation_id": "prv_001",
            "resource_id": None,
        }],
        provider_ownership=[{
            "provider_installation_id": "prv_001",
            "supplier_plugin_id": "consumer.plugin",
            "supplier_component_id": "search",
            "ownership": "package-owned",
        }],
    )

    assert plan["executable"] is False
    assert plan["provider_decisions"][0]["action"] == "defer_active_use"
    assert plan["blocking_issues"][0]["code"] == "supplier_provider_active_use"


def test_supplier_package_removes_provider_but_retains_detached_service_data():
    state = uninstall_snapshot(
        edges=[],
        resources=[managed_resource(retention="retain")],
    )
    plan = uninstall(
        state_snapshot=state,
        provider_ownership=[{
            "provider_installation_id": "prv_001",
            "supplier_plugin_id": "consumer.plugin",
            "supplier_component_id": "search",
            "ownership": "package-owned",
        }],
    )

    assert plan["executable"] is True
    assert plan["provider_decisions"][0]["action"] == "cleanup_eligible"
    assert plan["resource_decisions"][0]["action"] == "retain"


@pytest.mark.parametrize("data_policy", ["purge", None, [], True])
def test_uninstall_preview_rejects_invalid_data_policy(data_policy):
    with pytest.raises(InstallationPlanError) as error:
        uninstall(data_policy=data_policy)
    assert error.value.code == "invalid_data_policy"


def test_uninstall_blocks_while_target_integration_holds_active_service_lease():
    state = uninstall_snapshot(
        edges=[uninstall_edge("edge_target", "consumer.plugin", "search")],
        resources=[],
    )
    plan = uninstall(
        state_snapshot=state,
        active_references=[{
            "reference_id": "integration:consumer.plugin/search:lease:0",
            "provider_installation_id": "prv_001",
            "resource_id": None,
        }],
        provider_ownership=[{
            "provider_installation_id": "prv_001",
            "supplier_plugin_id": "database.provider",
            "supplier_component_id": "database",
            "ownership": "manager-owned",
        }],
    )

    assert plan["executable"] is False
    assert any(issue["code"] == "consumer_active_use" for issue in plan["blocking_issues"])
