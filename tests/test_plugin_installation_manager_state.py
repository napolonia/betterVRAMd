from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import stat

import pytest

from vramd.plugins.installation_manager_state import (
    InstallationManagerStateError,
    InstallationManagerStateStore,
    default_installation_manager_state_path,
    manager_graph_snapshot_digest,
)


STAMP = "2026-12-19T12:00:00+00:00"


def provider(**changes):
    record = {
        "installation_id": "prv_001",
        "provider_id": "com.example.runtime",
        "provider_version": "1.2.3",
        "kind": "python-runtime",
        "scope": "provider-isolated",
        "coexistence": "side-by-side",
        "instances": None,
        "provisioning": {"strategy": "python-wheel-set", "lockfile": "runtime.lock.json"},
        "location_id": "providers/prv_001",
        "source": {
            "source_type": "package-payload",
            "canonical_source": None,
            "artifact": None,
            "sha256": None,
            "lock_reference": None,
        },
        "verification_status": "not_required",
        "lifecycle_state": "installed",
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    record.update(changes)
    return record


def resource(**changes):
    record = {
        "resource_id": "res_001",
        "kind": "python-environment",
        "provider_installation_id": "prv_001",
        "location_id": "resources/res_001",
        "data_location_id": None,
        "config_location_id": None,
        "retention_policy": "user_choice",
        "cleanup_state": "none",
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    record.update(changes)
    return record


def consumer(**changes):
    record = {
        "edge_id": "edge_001",
        "consumer": {
            "plugin_id": "consumer.plugin",
            "component_id": "search",
            "instance_id": None,
        },
        "requirement_id": "runtime",
        "provider_id": "com.example.runtime",
        "provider_installation_id": "prv_001",
        "resource_id": "res_001",
        "state": "committed",
    }
    record.update(changes)
    return record


def user_intent(**changes):
    record = {
        "resource_id": "res_001",
        "start_override": "automatic",
        "retain_data": True,
    }
    record.update(changes)
    return record


def operation(**changes):
    record = {
        "operation_id": "op_001",
        "operation_type": "install",
        "phase": "planned",
        "plan_version": 1,
        "plan_digest": hashlib.sha256(json.dumps({"target": "com.example.runtime"}, sort_keys=True, separators=(",", ":")).encode()).hexdigest(),
        "plan_snapshot": {"target": "com.example.runtime"},
        "steps": [],
        "commit_marker": False,
        "pending_work": [],
        "outcome": None,
        "created_at": STAMP,
        "updated_at": STAMP,
    }
    record.update(changes)
    return record


def full_state():
    return {
        "schema_version": 1,
        "providers": [provider()],
        "consumers": [consumer()],
        "resources": [resource()],
        "user_intents": [user_intent()],
        "operations": [operation()],
    }


def test_store_starts_empty_and_round_trips_all_manager_owned_records(tmp_path: Path):
    path = tmp_path / "config" / "installation_manager.json"
    store = InstallationManagerStateStore(path)
    assert store.read_state() == {
        "schema_version": 1,
        "providers": [],
        "consumers": [],
        "resources": [],
        "user_intents": [],
        "operations": [],
    }

    saved = store.replace_state(full_state())
    reopened = InstallationManagerStateStore(path)
    assert reopened.read_state() == saved
    assert path.exists()


def test_read_state_returns_an_independent_snapshot(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.replace_state(full_state())
    snapshot = store.read_state()
    snapshot["providers"][0]["provider_id"] = "com.changed.provider"
    assert store.read_state()["providers"][0]["provider_id"] == "com.example.runtime"


def test_rejects_unknown_top_level_and_record_fields(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    bad = full_state()
    bad["surprise"] = True
    with pytest.raises(InstallationManagerStateError) as error:
        store.replace_state(bad)
    assert error.value.code == "unsupported_schema"

    bad = full_state()
    bad["providers"][0]["unexpected"] = True
    with pytest.raises(InstallationManagerStateError) as error:
        store.replace_state(bad)
    assert error.value.code == "invalid_provider"


@pytest.mark.parametrize("version", [0, 2, -1, True, "1"])
def test_rejects_unsupported_schema_versions(tmp_path: Path, version):
    state = full_state()
    state["schema_version"] = version
    with pytest.raises(InstallationManagerStateError) as error:
        InstallationManagerStateStore(tmp_path / "state.json").replace_state(state)
    assert error.value.code == "unsupported_schema"


def test_rejects_duplicate_json_keys_and_non_standard_constants(tmp_path: Path):
    path = tmp_path / "state.json"
    path.write_text(
        '{"schema_version":1,"schema_version":1,"providers":[],"consumers":[],"resources":[],"user_intents":[],"operations":[]}',
        encoding="utf-8",
    )
    with pytest.raises(InstallationManagerStateError) as duplicate:
        InstallationManagerStateStore(path).read_state()
    assert duplicate.value.code == "state_corrupt"

    path.write_text(
        '{"schema_version":1,"providers":[],"consumers":[],"resources":[],"user_intents":[],"operations":[NaN]}',
        encoding="utf-8",
    )
    with pytest.raises(InstallationManagerStateError) as non_finite:
        InstallationManagerStateStore(path).read_state()
    assert non_finite.value.code == "state_corrupt"


def test_corrupt_state_is_not_silently_reset_or_overwritten(tmp_path: Path):
    path = tmp_path / "state.json"
    original = b'{"schema_version": 99, "not": "valid"}'
    path.write_bytes(original)
    store = InstallationManagerStateStore(path)
    with pytest.raises(InstallationManagerStateError):
        store.read_state()
    assert path.read_bytes() == original
    with pytest.raises(InstallationManagerStateError):
        store.put_provider(provider())
    assert path.read_bytes() == original


def test_rejects_oversized_state_file(tmp_path: Path):
    path = tmp_path / "state.json"
    path.write_bytes(b" " * (4 * 1024 * 1024 + 1))
    with pytest.raises(InstallationManagerStateError) as error:
        InstallationManagerStateStore(path).read_state()
    assert error.value.code == "state_too_large"


def test_rejects_symlinked_state_file_and_parent_directory(tmp_path: Path):
    target = tmp_path / "target.json"
    target.write_text(json.dumps({
        "schema_version": 1, "providers": [], "consumers": [],
        "resources": [], "user_intents": [], "operations": [],
    }), encoding="utf-8")
    linked_file = tmp_path / "linked.json"
    try:
        linked_file.symlink_to(target)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable")
    with pytest.raises(InstallationManagerStateError) as file_error:
        InstallationManagerStateStore(linked_file).read_state()
    assert file_error.value.code == "unsafe_state_file"

    real_dir = tmp_path / "real"
    real_dir.mkdir()
    linked_dir = tmp_path / "linked-dir"
    try:
        linked_dir.symlink_to(real_dir, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("Directory symbolic links are unavailable")
    with pytest.raises(InstallationManagerStateError) as dir_error:
        InstallationManagerStateStore(linked_dir / "state.json").replace_state(full_state())
    assert dir_error.value.code == "unsafe_state_directory"
    assert list(real_dir.iterdir()) == []


def test_state_file_and_parent_directory_use_private_posix_permissions(tmp_path: Path):
    if os.name != "posix":
        pytest.skip("POSIX permission semantics required")
    directory = tmp_path / "config"
    directory.mkdir(mode=0o755)
    directory.chmod(0o755)
    path = directory / "installation_manager.json"
    InstallationManagerStateStore(path).replace_state(full_state())
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_rejects_unsafe_location_ids_and_secret_bearing_plan_data(tmp_path: Path):
    bad = full_state()
    bad["resources"][0]["location_id"] = "../outside"
    with pytest.raises(InstallationManagerStateError) as location:
        InstallationManagerStateStore(tmp_path / "state.json").replace_state(bad)
    assert location.value.code == "invalid_location_id"

    bad = full_state()
    bad["operations"][0]["plan_snapshot"] = {"api_key": "plaintext"}
    with pytest.raises(InstallationManagerStateError) as secret:
        InstallationManagerStateStore(tmp_path / "state.json").replace_state(bad)
    assert secret.value.code == "secret_in_state"


def test_rejects_dangling_provider_resource_and_user_intent_references(tmp_path: Path):
    bad = full_state()
    bad["consumers"][0]["provider_installation_id"] = "prv_missing"
    with pytest.raises(InstallationManagerStateError) as edge:
        InstallationManagerStateStore(tmp_path / "state.json").replace_state(bad)
    assert edge.value.code == "dangling_consumer"

    bad = full_state()
    bad["resources"][0]["provider_installation_id"] = "prv_missing"
    with pytest.raises(InstallationManagerStateError) as res:
        InstallationManagerStateStore(tmp_path / "state.json").replace_state(bad)
    assert res.value.code == "dangling_resource"

    bad = full_state()
    bad["user_intents"][0]["resource_id"] = "res_missing"
    with pytest.raises(InstallationManagerStateError) as intent:
        InstallationManagerStateStore(tmp_path / "state.json").replace_state(bad)
    assert intent.value.code == "dangling_user_intent"


def test_rejects_provider_source_without_immutable_hash(tmp_path: Path):
    bad_provider = provider(source={
        "source_type": "upstream-release",
        "canonical_source": "https://example.invalid/releases",
        "artifact": "runtime.whl",
        "sha256": None,
        "lock_reference": None,
    })
    with pytest.raises(InstallationManagerStateError) as error:
        InstallationManagerStateStore(tmp_path / "state.json").replace_state({
            "schema_version": 1, "providers": [bad_provider], "consumers": [],
            "resources": [], "user_intents": [], "operations": [],
        })
    assert error.value.code == "invalid_source"


def test_atomic_replace_failure_preserves_previous_state(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    path = tmp_path / "state.json"
    store = InstallationManagerStateStore(path)
    store.replace_state(full_state())
    original = path.read_bytes()

    def fail_replace(*_args, **_kwargs):
        raise OSError("simulated replace failure")

    monkeypatch.setattr("vramd.plugins.installation_manager_state.os.replace", fail_replace)
    with pytest.raises(InstallationManagerStateError) as error:
        store.replace_state({
            "schema_version": 1, "providers": [], "consumers": [],
            "resources": [], "user_intents": [], "operations": [],
        })
    assert error.value.code == "state_write_failed"
    assert path.read_bytes() == original


def test_default_path_uses_existing_plugin_registry_config_directory(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert default_installation_manager_state_path() == (
        tmp_path / "xdg" / "bettervramd" / "installation_manager.json"
    )


def test_operation_must_begin_planned_and_journal_transitions_are_enforced(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    invalid = operation(phase="applying")
    with pytest.raises(InstallationManagerStateError) as error:
        store.create_operation(invalid)
    assert error.value.code == "invalid_operation_transition"

    store.create_operation(operation())
    applying = store.transition_operation("op_001", "applying")
    assert applying["phase"] == "applying"

    step = {
        "step_id": "step_001",
        "action": "prepare_provider",
        "resource_ids": ["prv_001"],
        "status": "intent",
        "result": None,
        "compensation": None,
    }
    updated = store.transition_operation("op_001", "applying", steps=[step])
    assert updated["steps"] == [step]

    with pytest.raises(InstallationManagerStateError) as invalid_transition:
        store.transition_operation("op_001", "planned")
    assert invalid_transition.value.code == "invalid_operation_transition"


def test_commit_publishes_provider_graph_and_journal_marker_in_one_state_write(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    expected_graph_digest = manager_graph_snapshot_digest(store.read_state())
    store.transition_operation("op_001", "applying")

    committed = store.commit_operation(
        "op_001",
        expected_graph_digest=expected_graph_digest,
        providers=[provider()],
        resources=[resource()],
        consumers=[consumer()],
    )
    assert committed["phase"] == "committed"
    assert committed["commit_marker"] is True

    state = store.read_state()
    assert state["providers"] == [provider()]
    assert state["resources"] == [resource()]
    assert state["consumers"] == [consumer()]
    assert state["operations"][0]["phase"] == "committed"
    assert state["operations"][0]["commit_marker"] is True





def test_stale_graph_snapshot_rejects_commit_without_overwriting_newer_state(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    store.transition_operation("op_001", "applying")
    planned_digest = manager_graph_snapshot_digest(store.read_state())

    # A separate graph mutation occurs after the plan was captured.
    store.put_provider(provider())
    newer_state = store.read_state()

    with pytest.raises(InstallationManagerStateError) as error:
        store.commit_operation(
            "op_001",
            expected_graph_digest=planned_digest,
            resources=[resource()],
        )
    assert error.value.code == "stale_graph_snapshot"
    assert store.read_state() == newer_state


def test_generic_transition_cannot_publish_commit_marker(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    store.transition_operation("op_001", "applying")
    with pytest.raises(InstallationManagerStateError) as error:
        store.transition_operation("op_001", "committed")
    assert error.value.code == "invalid_operation_transition"


def test_complete_operation_requires_all_pending_work_to_be_cleared(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    store.transition_operation("op_001", "applying")
    store.commit_operation("op_001", expected_graph_digest=manager_graph_snapshot_digest(store.read_state()))
    pending = {"kind": "cleanup", "resource_id": "res_001", "step_id": None}
    store.transition_operation("op_001", "cleanup_pending", pending_work=[pending])
    with pytest.raises(InstallationManagerStateError) as error:
        store.transition_operation("op_001", "complete")
    assert error.value.code == "pending_work_incomplete"

    completed = store.transition_operation("op_001", "complete", pending_work=[])
    assert completed["phase"] == "complete"


def test_recovery_classification_is_read_only_and_deterministic(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    store.create_operation(operation(
        operation_id="op_002",
        phase="planned",
    ))
    store.transition_operation("op_002", "applying")
    store.commit_operation("op_002", expected_graph_digest=manager_graph_snapshot_digest(store.read_state()))
    store.transition_operation("op_002", "cleanup_pending")

    before = store.read_state()
    result = store.classify_recovery()
    after = store.read_state()

    assert before == after
    assert result == [
        {"operation_id": "op_001", "phase": "planned", "classification": "safe_to_resume"},
        {"operation_id": "op_002", "phase": "cleanup_pending", "classification": "committed_needs_follow_up"},
    ]


def test_pruning_removes_only_completed_operations_without_pending_work(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    store.transition_operation("op_001", "applying")
    store.commit_operation("op_001", expected_graph_digest=manager_graph_snapshot_digest(store.read_state()))
    store.transition_operation("op_001", "complete")

    store.create_operation(operation(operation_id="op_002"))
    removed = store.prune_completed_operations(keep=0)
    assert removed == 1
    assert [item["operation_id"] for item in store.read_state()["operations"]] == ["op_002"]


def test_incremental_record_writes_preserve_shared_provider_references(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.put_provider(provider())
    store.put_resource(resource())
    store.put_consumer(consumer())
    store.put_user_intent(user_intent())

    second = consumer(
        edge_id="edge_002",
        consumer={
            "plugin_id": "consumer.two",
            "component_id": "other_tool",
            "instance_id": None,
        },
        requirement_id="shared_runtime",
    )
    store.put_consumer(second)

    state = store.read_state()
    assert len(state["providers"]) == 1
    assert len(state["consumers"]) == 2
    assert {edge["provider_installation_id"] for edge in state["consumers"]} == {"prv_001"}


def test_provider_and_resource_removal_is_blocked_while_shared_references_remain(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    second = consumer(
        edge_id="edge_002",
        consumer={
            "plugin_id": "consumer.two",
            "component_id": "other_tool",
            "instance_id": None,
        },
        requirement_id="shared_runtime",
    )
    state = full_state()
    state["consumers"].append(second)
    store.replace_state(state)

    with pytest.raises(InstallationManagerStateError) as provider_in_use:
        store.remove_provider("prv_001")
    assert provider_in_use.value.code == "provider_in_use"

    with pytest.raises(InstallationManagerStateError) as resource_in_use:
        store.remove_resource("res_001")
    assert resource_in_use.value.code == "resource_in_use"

    assert store.remove_consumer("edge_001") is True
    assert store.remove_consumer("edge_002") is True
    assert store.remove_user_intent("res_001") is True
    assert store.remove_resource("res_001") is True
    assert store.remove_provider("prv_001") is True
    assert store.read_state()["providers"] == []


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"provider_version": "1.2.3-"}, "invalid_provider"),
        ({"scope": "package"}, "invalid_provider"),
        ({"provisioning": {"strategy": "managed-service", "lockfile": None}}, "invalid_provider"),
        ({"provisioning": {"strategy": "python-wheel-set", "lockfile": "../escape.json"}}, "invalid_provider"),
        ({"provisioning": {"strategy": "python-wheel-set", "lockfile": "runtime.json", "requirements": "../escape.txt"}}, "invalid_provider"),
    ],
)
def test_provider_metadata_matches_manifest_strategy_contract(tmp_path: Path, changes, code):
    with pytest.raises(InstallationManagerStateError) as error:
        InstallationManagerStateStore(tmp_path / "state.json").replace_state({
            "schema_version": 1,
            "providers": [provider(**changes)],
            "consumers": [],
            "resources": [],
            "user_intents": [],
            "operations": [],
        })
    assert error.value.code == code


def test_integration_provider_accepts_normalized_null_lockfile(tmp_path: Path):
    record = provider(
        provider_id="com.example.integration",
        kind="integration",
        scope="package",
        instances={"cardinality": "single", "sharing": "shared"},
        provisioning={"strategy": "package-payload", "lockfile": None},
        location_id="packages/sample.plugin",
    )
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.replace_state({
        "schema_version": 1,
        "providers": [record],
        "consumers": [],
        "resources": [],
        "user_intents": [],
        "operations": [],
    })
    assert store.read_state()["providers"][0]["provisioning"] == record["provisioning"]


def test_python_runtime_provider_accepts_safe_requirements_reference(tmp_path: Path):
    record = provider(provisioning={
        "strategy": "python-wheel-set",
        "lockfile": "locks/runtime.json",
        "requirements": "requirements/runtime.txt",
    })
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.replace_state({
        "schema_version": 1,
        "providers": [record],
        "consumers": [],
        "resources": [],
        "user_intents": [],
        "operations": [],
    })
    assert store.read_state()["providers"][0]["provisioning"] == record["provisioning"]


def test_integration_provider_accepts_package_payload_without_lockfile(tmp_path: Path):
    record = provider(
        provider_id="com.example.integration",
        kind="integration",
        scope="package",
        instances={"cardinality": "single", "sharing": "shared"},
        provisioning={"strategy": "package-payload"},
        location_id="packages/sample.plugin",
    )
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.replace_state({
        "schema_version": 1,
        "providers": [record],
        "consumers": [],
        "resources": [],
        "user_intents": [],
        "operations": [],
    })
    assert store.read_state()["providers"][0]["provisioning"] == {"strategy": "package-payload"}


def test_failed_graph_commit_leaves_journal_and_provider_graph_uncommitted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
):
    path = tmp_path / "state.json"
    store = InstallationManagerStateStore(path)
    store.create_operation(operation())
    store.transition_operation("op_001", "applying")
    before = path.read_bytes()

    def fail_replace(*_args, **_kwargs):
        raise OSError("simulated commit replacement failure")

    monkeypatch.setattr("vramd.plugins.installation_manager_state.os.replace", fail_replace)
    with pytest.raises(InstallationManagerStateError) as error:
        store.commit_operation("op_001", expected_graph_digest=manager_graph_snapshot_digest(store.read_state()), providers=[provider()])
    assert error.value.code == "state_write_failed"
    assert path.read_bytes() == before

    monkeypatch.undo()
    state = store.read_state()
    assert state["providers"] == []
    assert state["operations"][0]["phase"] == "applying"
    assert state["operations"][0]["commit_marker"] is False


def executable_plan(**changes):
    body = {
        "plan_version": 1,
        "operation_type": "install",
        "package": {"plugin_id": "consumer.plugin", "version": "1.0.0"},
        "package_source": {
            "source_type": "package-payload",
            "canonical_source": None,
            "artifact": "consumer.plugin-1.0.0.bvrplugin",
            "sha256": "a" * 64,
            "lock_reference": None,
        },
        "manager_graph_snapshot_digest": "b" * 64,
        "components": [{"component_id": "search", "instance_id": None}],
        "proposed_provider_installations": [],
        "proposed_resources": [],
        "proposed_consumer_edges": [],
        "executable": True,
    }
    body.update(changes)
    digest = hashlib.sha256(json.dumps(
        body, ensure_ascii=False, sort_keys=True,
        separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")).hexdigest()
    return {**body, "plan_digest": digest}


def test_create_operation_from_plan_persists_exact_plan_before_side_effects(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = executable_plan()

    created = store.create_operation_from_plan(plan)

    expected_identity = hashlib.sha256(json.dumps(
        {"operation_type": "install", "plan_digest": plan["plan_digest"]},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")).hexdigest()[:20]
    assert created["operation_id"] == f"op_{expected_identity}"
    assert created["phase"] == "planned"
    assert created["operation_type"] == "install"
    assert created["plan_digest"] == plan["plan_digest"]
    assert created["plan_snapshot"] == {
        key: value for key, value in plan.items() if key != "plan_digest"
    }
    assert created["steps"] == []
    assert created["commit_marker"] is False
    assert created["pending_work"] == []
    state = store.read_state()
    assert state["operations"] == [created]
    assert state["providers"] == []
    assert state["consumers"] == []
    assert state["resources"] == []


def test_create_operation_from_plan_rejects_modified_or_blocked_plan(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    modified = executable_plan()
    modified["package_source"]["sha256"] = "c" * 64
    with pytest.raises(InstallationManagerStateError) as digest:
        store.create_operation_from_plan(modified)
    assert digest.value.code == "invalid_operation_plan"

    blocked = executable_plan(executable=False)
    blocked["plan_digest"] = hashlib.sha256(json.dumps(
        {key: value for key, value in blocked.items() if key != "plan_digest"},
        ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False,
    ).encode("utf-8")).hexdigest()
    with pytest.raises(InstallationManagerStateError) as executable:
        store.create_operation_from_plan(blocked)
    assert executable.value.code == "operation_plan_blocked"
    assert store.read_state()["operations"] == []


def test_create_operation_from_same_plan_is_idempotently_rejected_as_duplicate(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = executable_plan()
    first = store.create_operation_from_plan(plan)

    with pytest.raises(InstallationManagerStateError) as duplicate:
        store.create_operation_from_plan(plan)

    assert duplicate.value.code == "duplicate_operation"
    assert store.read_state()["operations"] == [first]


def test_operation_step_intent_and_result_are_persisted_in_order(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    store.transition_operation("op_001", "applying")

    intent = store.record_operation_step_intent(
        "op_001",
        step_id="package_stage",
        action="stage_package",
        resource_ids=["consumer_package"],
        compensation={"action": "remove_staged_package"},
    )
    assert intent["status"] == "intent"
    assert intent["result"] is None
    assert store.read_state()["operations"][0]["steps"] == [intent]

    result = store.record_operation_step_result(
        "op_001",
        "package_stage",
        result={"staging_location": ".staging/package-001", "identity": [1, 2, 16384]},
    )
    assert result["status"] == "completed"
    assert result["result"]["staging_location"] == ".staging/package-001"
    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    assert reopened.read_state()["operations"][0]["steps"] == [result]



def test_compensation_steps_can_be_journaled_after_entering_compensating_phase(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    store.transition_operation("op_001", "applying")
    store.record_operation_step_intent(
        "op_001",
        step_id="package_stage",
        action="stage_package",
        compensation={"action": "remove_staged_package"},
    )
    store.record_operation_step_result(
        "op_001", "package_stage",
        result={"location": ".bvrplugin-staging-op_001", "identity": [1, 2, 16384]},
    )

    store.transition_operation("op_001", "compensating")
    intent = store.record_operation_step_intent(
        "op_001",
        step_id="package_stage_compensation",
        action="remove_operation_owned_package_directory",
        compensation=None,
    )
    result = store.record_operation_step_result(
        "op_001",
        "package_stage_compensation",
        result={"removed": True},
    )

    assert intent["status"] == "intent"
    assert result["status"] == "completed"
    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    saved = reopened.read_state()["operations"][0]
    assert saved["phase"] == "compensating"
    assert [step["step_id"] for step in saved["steps"]] == [
        "package_stage", "package_stage_compensation"
    ]
    assert saved["steps"][1]["result"] == {"removed": True}

def test_operation_step_result_requires_existing_unresolved_intent(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    store.transition_operation("op_001", "applying")

    with pytest.raises(InstallationManagerStateError) as missing:
        store.record_operation_step_result("op_001", "missing_step", result={})
    assert missing.value.code == "step_not_found"

    store.record_operation_step_intent(
        "op_001", step_id="package_stage", action="stage_package"
    )
    store.record_operation_step_result(
        "op_001", "package_stage", result={"error": "archive_invalid"}, status="failed"
    )
    with pytest.raises(InstallationManagerStateError) as duplicate:
        store.record_operation_step_result("op_001", "package_stage", result={})
    assert duplicate.value.code == "step_already_resolved"


def test_operation_step_intent_is_rejected_outside_applying_phase(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.create_operation(operation())
    with pytest.raises(InstallationManagerStateError) as error:
        store.record_operation_step_intent(
            "op_001", step_id="package_stage", action="stage_package"
        )
    assert error.value.code == "invalid_operation_transition"



def _applying_remove_operation(store: InstallationManagerStateStore) -> str:
    body = {
        "plan_version": 1,
        "operation_type": "remove",
        "executable": True,
        "target": {"plugin_id": "consumer.plugin", "component_id": None},
    }
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    plan = {**body, "plan_digest": hashlib.sha256(encoded).hexdigest()}
    operation_record = store.create_operation_from_plan(plan)
    store.transition_operation(operation_record["operation_id"], "applying")
    return operation_record["operation_id"]


def _applying_update_operation(store: InstallationManagerStateStore) -> str:
    body = {
        "plan_version": 1,
        "operation_type": "update",
        "executable": True,
        "target": {"plugin_id": "consumer.plugin", "version": "2.0.0"},
    }
    encoded = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    plan = {**body, "plan_digest": hashlib.sha256(encoded).hexdigest()}
    operation_record = store.create_operation_from_plan(plan)
    store.transition_operation(operation_record["operation_id"], "applying")
    return operation_record["operation_id"]


def test_update_operation_atomically_replaces_consumer_edges_and_retains_shared_provider(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    snapshot = full_state()
    snapshot["consumers"].append(consumer(
        edge_id="edge_other",
        consumer={"plugin_id": "other.plugin", "component_id": "search", "instance_id": None},
    ))
    store.replace_state(snapshot)
    operation_id = _applying_update_operation(store)
    expected_digest = manager_graph_snapshot_digest(store.read_state())

    committed = store.commit_update_operation(
        operation_id,
        remove_consumer_edge_ids=["edge_001"],
        consumers=[consumer(
            edge_id="edge_002",
            consumer={"plugin_id": "consumer.plugin", "component_id": "search", "instance_id": None},
        )],
        expected_graph_digest=expected_digest,
        commit_step={
            "step_id": "manager_graph_update_commit",
            "action": "commit_manager_dependency_graph_update",
            "resource_ids": ["edge_001", "edge_002"],
            "status": "completed",
            "result": {"removed_consumer_edge_ids": ["edge_001"], "added_consumer_edge_ids": ["edge_002"]},
            "compensation": None,
        },
    )

    state = store.read_state()
    assert {item["edge_id"] for item in state["consumers"]} == {"edge_002", "edge_other"}
    assert {item["installation_id"] for item in state["providers"]} == {"prv_001"}
    assert {item["resource_id"] for item in state["resources"]} == {"res_001"}
    assert committed["phase"] == "committed"
    assert committed["commit_marker"] is True


def test_update_operation_rejects_stale_graph_without_partial_replacement(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.replace_state(full_state())
    operation_id = _applying_update_operation(store)
    expected_digest = manager_graph_snapshot_digest(store.read_state())
    store.put_consumer(consumer(
        edge_id="edge_concurrent",
        consumer={"plugin_id": "other.plugin", "component_id": "search", "instance_id": None},
    ))
    before = store.read_state()

    with pytest.raises(InstallationManagerStateError) as error:
        store.commit_update_operation(
            operation_id,
            remove_consumer_edge_ids=["edge_001"],
            consumers=[consumer(edge_id="edge_new")],
            expected_graph_digest=expected_digest,
        )

    assert error.value.code == "stale_graph_snapshot"
    after = store.read_state()
    assert after["consumers"] == before["consumers"]
    assert after["providers"] == before["providers"]
    assert after["resources"] == before["resources"]


def test_remove_operation_atomically_releases_edges_and_unreferenced_graph_records(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.replace_state(full_state())
    operation_id = _applying_remove_operation(store)
    expected_digest = manager_graph_snapshot_digest(store.read_state())

    committed = store.commit_remove_operation(
        operation_id,
        remove_consumer_edge_ids=["edge_001"],
        remove_provider_installation_ids=["prv_001"],
        remove_resource_ids=["res_001"],
        remove_user_intent_resource_ids=["res_001"],
        expected_graph_digest=expected_digest,
        commit_step={
            "step_id": "manager_graph_remove_commit",
            "action": "commit_manager_dependency_graph_removal",
            "resource_ids": ["prv_001", "res_001", "edge_001"],
            "status": "completed",
            "result": {"removed_consumer_edge_ids": ["edge_001"]},
            "compensation": None,
        },
    )

    state = store.read_state()
    assert state["consumers"] == []
    assert state["providers"] == []
    assert state["resources"] == []
    assert state["user_intents"] == []
    assert committed["phase"] == "committed"
    assert committed["commit_marker"] is True


def test_remove_operation_cannot_remove_a_provider_still_used_by_another_consumer(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    snapshot = full_state()
    snapshot["consumers"].append(consumer(
        edge_id="edge_002",
        consumer={
            "plugin_id": "other.plugin",
            "component_id": "search",
            "instance_id": None,
        },
    ))
    store.replace_state(snapshot)
    operation_id = _applying_remove_operation(store)
    expected_digest = manager_graph_snapshot_digest(store.read_state())
    before = store.read_state()

    with pytest.raises(InstallationManagerStateError) as error:
        store.commit_remove_operation(
            operation_id,
            remove_consumer_edge_ids=["edge_001"],
            remove_provider_installation_ids=["prv_001"],
            remove_resource_ids=["res_001"],
            remove_user_intent_resource_ids=["res_001"],
            expected_graph_digest=expected_digest,
        )

    assert error.value.code == "provider_in_use"
    after = store.read_state()
    assert after["providers"] == before["providers"]
    assert after["consumers"] == before["consumers"]
    assert after["resources"] == before["resources"]


def test_remove_operation_detaches_retained_data_from_removed_package_provider(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    snapshot = full_state()
    snapshot["resources"][0]["retention_policy"] = "retain"
    store.replace_state(snapshot)
    operation_id = _applying_remove_operation(store)
    expected_digest = manager_graph_snapshot_digest(store.read_state())

    store.commit_remove_operation(
        operation_id,
        remove_consumer_edge_ids=["edge_001"],
        remove_provider_installation_ids=["prv_001"],
        detach_resource_ids=["res_001"],
        expected_graph_digest=expected_digest,
    )

    state = store.read_state()
    assert state["providers"] == []
    assert state["consumers"] == []
    assert len(state["resources"]) == 1
    retained = state["resources"][0]
    assert retained["resource_id"] == "res_001"
    assert retained["provider_installation_id"] is None
    assert retained["kind"] == "data-directory"
    assert retained["retention_policy"] == "retain"


def test_remove_operation_rejects_detaching_resource_from_retained_provider(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.replace_state(full_state())
    operation_id = _applying_remove_operation(store)
    expected_digest = manager_graph_snapshot_digest(store.read_state())

    with pytest.raises(InstallationManagerStateError) as error:
        store.commit_remove_operation(
            operation_id,
            remove_consumer_edge_ids=["edge_001"],
            detach_resource_ids=["res_001"],
            expected_graph_digest=expected_digest,
        )

    assert error.value.code == "resource_provider_mismatch"



def test_state_store_accepts_hash_verified_generated_service_archive_files(tmp_path: Path):
    content = 'VERSION_STRING = "2026.12.18"\\n'
    archive = {
        "url": "https://example.com/searxng.tar.gz",
        "sha256": "a" * 64,
        "revision": "abcdef1234567",
        "strip_prefix": "searxng",
        "generated_files": [{
            "path": "searx/version_frozen.py",
            "content": content,
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        }],
    }
    service_provider = provider(
        provider_id="org.bettervramd.web-search.engine",
        kind="service",
        scope="service-instance",
        instances={"cardinality": "multiple", "sharing": "shared"},
        provisioning={"strategy": "managed-service-archive", "archive": archive},
        source={
            "source_type": "source-archive",
            "canonical_source": archive["url"],
            "artifact": "searxng.tar.gz",
            "sha256": archive["sha256"],
            "lock_reference": None,
        },
    )
    store = InstallationManagerStateStore(tmp_path / "state.json")
    saved = store.replace_state({
        "schema_version": 1,
        "providers": [service_provider],
        "consumers": [],
        "resources": [],
        "user_intents": [],
        "operations": [],
    })
    assert saved["providers"][0]["provisioning"]["archive"]["generated_files"] == archive["generated_files"]
