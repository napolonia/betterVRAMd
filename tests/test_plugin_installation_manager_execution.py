from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import sys
import zipfile

import pytest

from vramd.plugins.installation import PackageInstallationError, _directory_identity, prepare_package_replacement
from vramd.plugins.installation_manager_execution import (
    InstallationExecutionError,
    stage_package_install_operation,
    stage_package_replacement_operation,
    publish_package_replacement_operation,
    published_package_replacement_handle,
    commit_package_update_graph_operation,
    stage_python_provider_installation_operation,
    publish_python_provider_installation_operation,
    publish_package_install_operation,
    commit_package_install_graph_operation,
    publish_package_install_registry_operation,
    recover_package_install_registry_operation,
    recover_package_update_postcommit_operation,
    recover_pending_package_install_registry_operations,
    compensate_package_install_publication_operation,
    compensate_package_install_staging_operation,
    compensate_python_provider_staging_operation,
    compensate_python_provider_publication_operation,
    recover_precommit_package_install_operation,
    recover_installation_manager_operations,
    execute_package_install_operation,
    execute_package_update_operation,
)
from vramd.plugins.installation_manager_plans import build_package_install_preview_plan, build_package_update_preview_plan
from vramd.plugins.installation_manager_state import InstallationManagerStateStore, manager_graph_snapshot_digest
from vramd.plugins.registry import PluginRegistry
from vramd.plugins.installation_manager_plans import canonical_json_digest
from vramd.plugins.python_provider_environment import (
    PythonProviderEnvironmentManager,
    PublishedPythonEnvironment,
    PythonProviderEnvironmentError,
    StagedPythonEnvironment,
)
from vramd.plugins.python_provider_wheel_installation import (
    PythonProviderWheelInstallationError,
    PythonProviderWheelInstallationResult,
)


def make_package(path: Path, *, manifest: bytes | None = None) -> str:
    payload = manifest or json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "components": [{
            "id": "search",
            "type": "tool",
            "name": "Search",
            "description": "Search",
            "dependencies": [],
            "actions": [{
                "id": "query",
                "name": "Query",
                "description": "Run query",
                "permissions": ["network.search"],
            }],
        }],
    }).encode()
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", payload)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_plan(source_digest: str) -> dict:
    return build_package_install_preview_plan(
        package_id="sample.plugin",
        package_version="1.0.0",
        components=[{"component_id": "search", "requirements": []}],
        provider_definitions=[],
        state_snapshot={
            "providers": [],
            "consumers": [],
            "resources": [],
            "user_intents": [],
        },
        package_source={
            "source_type": "package-payload",
            "canonical_source": None,
            "artifact": "sample.plugin-1.0.0.bvrplugin",
            "sha256": source_digest,
            "lock_reference": None,
        },
    )



def abandon_staged_handle_after_simulated_process_exit(staged) -> None:
    """Drop the live handle without running its graceful staging cleanup."""
    descriptor = staged._lock_descriptor
    if descriptor is not None:
        os.close(descriptor)
        staged._lock_descriptor = None
    staged._closed = True



def test_staged_package_replacement_preserves_and_restores_exact_predecessor(tmp_path: Path):
    source = tmp_path / "replacement.bvrplugin"
    manifest = json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "2.0.0"},
        "components": [{
            "id": "search", "type": "tool", "name": "Search", "description": "Search",
            "dependencies": [], "actions": [{
                "id": "query", "name": "Query", "description": "Run query",
                "permissions": ["network.search"],
            }],
        }],
    }).encode()
    source_digest = make_package(source, manifest=manifest)
    managed_root = tmp_path / "managed"
    target = managed_root / "sample.plugin"
    target.mkdir(parents=True)
    (target / "installed-marker.txt").write_text("original package", encoding="utf-8")
    original_identity = _directory_identity(target)

    staging_identity = {}
    staged = prepare_package_replacement(
        source, managed_root, expected_sha256=source_digest,
        staging_name=".bvrplugin-staging-op_" + ("a" * 20),
        on_staging_created=lambda path, identity: staging_identity.update(
            path=path, directory_identity=identity
        ),
    )
    try:
        assert staging_identity["path"] == staged.staging_dir
        assert staging_identity["directory_identity"] == staged.replacement_directory_identity
        assert _directory_identity(target) == original_identity
        assert (target / "installed-marker.txt").read_text(encoding="utf-8") == "original package"
        assert staged.old_directory_identity == original_identity
        assert _directory_identity(staged.staging_dir) == staged.replacement_directory_identity

        result = staged.publish()
        assert result.plugin_version == "2.0.0"
        assert _directory_identity(target) == staged.replacement_directory_identity
        assert not (target / "installed-marker.txt").exists()
        assert _directory_identity(staged.quarantine_dir) == original_identity

        staged.rollback()
        assert _directory_identity(target) == original_identity
        assert (target / "installed-marker.txt").read_text(encoding="utf-8") == "original package"
        assert not staged.quarantine_dir.exists()
        assert not list(managed_root.glob(".bvrplugin-staging-*"))
    finally:
        staged.close()


def test_update_stages_python_provider_from_replacement_package(tmp_path: Path, monkeypatch):
    source = tmp_path / "replacement-with-runtime.bvrplugin"
    manifest = json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "2.0.0"},
        "components": [{
            "id": "search", "type": "tool", "name": "Search", "description": "Search",
            "dependencies": [], "actions": [{
                "id": "query", "name": "Query", "description": "Run query",
                "permissions": ["network.search"],
            }],
        }],
    }).encode()
    source_digest = make_package(source, manifest=manifest)
    with zipfile.ZipFile(source, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "providers/runtime.json",
            json.dumps({"lock_version": 1, "source": "https://pypi.org", "artifacts": []}),
        )
    source_digest = hashlib.sha256(source.read_bytes()).hexdigest()

    replacement = make_python_provider_plan(source_digest)
    replacement_body = dict(replacement)
    replacement_body.pop("plan_digest")
    replacement_body["package"]["version"] = "2.0.0"
    replacement = {**replacement_body, "plan_digest": canonical_json_digest(replacement_body)}
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "sample.plugin", "component_id": None},
        "executable": True,
        "released_consumer_edges": [],
        "provider_decisions": [],
        "resource_decisions": [],
        "warnings": [],
    }
    snapshot = {"providers": [], "consumers": [], "resources": [], "user_intents": []}
    plan = build_package_update_preview_plan(
        package_id="sample.plugin",
        state_snapshot=snapshot,
        removal_plan=removal,
        replacement_install_plan=replacement,
    )
    managed_root = tmp_path / "managed"
    predecessor = managed_root / "sample.plugin"
    predecessor.mkdir(parents=True)
    (predecessor / "installed-marker.txt").write_text("old package", encoding="utf-8")
    store = InstallationManagerStateStore(tmp_path / "state.json")
    operation = store.create_operation_from_plan(plan)
    staged_package = stage_package_replacement_operation(
        store, plan, source, managed_root=managed_root
    )
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    monkeypatch.setattr(
        "vramd.plugins.installation_manager_execution.install_provider_wheel_set",
        lambda staged, cache=None, **kwargs: PythonProviderWheelInstallationResult(0, 0, 0),
    )
    try:
        staged_provider = stage_python_provider_installation_operation(
            store, plan, staged_package, "prv_test_runtime", manager
        )
        assert staged_provider.environment.path.is_dir()
        assert _directory_identity(predecessor) == staged_package.old_directory_identity
        journal = next(
            item for item in store.read_state()["operations"]
            if item["operation_id"] == operation["operation_id"]
        )
        steps = {item["step_id"]: item for item in journal["steps"]}
        assert steps["python_provider_prv_test_runtime_staging"]["status"] == "completed"
        assert steps["python_provider_prv_test_runtime_wheels"]["status"] == "completed"
    finally:
        staged_package.rollback()
        for path in (tmp_path / "provider-root" / ".staging").glob("*"):
            shutil.rmtree(path)


def test_journaled_package_replacement_stage_persists_predecessor_and_staging_identities(tmp_path: Path):
    source = tmp_path / "replacement.bvrplugin"
    manifest = json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "2.0.0"},
        "components": [{
            "id": "search", "type": "tool", "name": "Search", "description": "Search",
            "dependencies": [], "actions": [{
                "id": "query", "name": "Query", "description": "Run query",
                "permissions": ["network.search"],
            }],
        }],
    }).encode()
    source_digest = make_package(source, manifest=manifest)
    managed_root = tmp_path / "managed"
    target = managed_root / "sample.plugin"
    target.mkdir(parents=True)
    (target / "installed-marker.txt").write_text("original package", encoding="utf-8")
    predecessor_identity = _directory_identity(target)

    snapshot = {"providers": [], "consumers": [], "resources": [], "user_intents": []}
    replacement = make_plan(source_digest)
    replacement_body = dict(replacement)
    replacement_body.pop("plan_digest")
    replacement_body["package"]["version"] = "2.0.0"
    replacement = {**replacement_body, "plan_digest": canonical_json_digest(replacement_body)}
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "sample.plugin", "component_id": None},
        "executable": True,
        "released_consumer_edges": [],
        "provider_decisions": [],
        "resource_decisions": [],
        "warnings": [],
    }
    plan = build_package_update_preview_plan(
        package_id="sample.plugin",
        state_snapshot=snapshot,
        removal_plan=removal,
        replacement_install_plan=replacement,
    )
    store = InstallationManagerStateStore(tmp_path / "state.json")
    operation = store.create_operation_from_plan(plan)

    staged = stage_package_replacement_operation(
        store, plan, source, managed_root=managed_root
    )
    try:
        assert staged.plugin_id == "sample.plugin"
        assert staged.plugin_version == "2.0.0"
        assert staged.old_directory_identity == predecessor_identity
        assert _directory_identity(target) == predecessor_identity
        assert (target / "installed-marker.txt").read_text(encoding="utf-8") == "original package"

        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        assert journal["operation_type"] == "update"
        assert journal["phase"] == "applying"
        steps = {item["step_id"]: item for item in journal["steps"]}
        assert steps["package_predecessor_identity"]["status"] == "completed"
        assert steps["package_predecessor_identity"]["result"]["directory_identity"] == list(predecessor_identity)
        assert steps["replacement_package_staging_directory"]["status"] == "completed"
        assert steps["replacement_package_staging_directory"]["result"]["directory_identity"] == list(
            _directory_identity(staged.staging_dir)
        )
        assert steps["replacement_package_payload_materialization"]["status"] == "completed"
        assert steps["replacement_package_payload_materialization"]["result"]["plugin_version"] == "2.0.0"

        publish_package_replacement_operation(store, plan, staged)
        assert _directory_identity(target) == staged.replacement_directory_identity
        assert _directory_identity(staged.quarantine_dir) == predecessor_identity
        assert not (target / "installed-marker.txt").exists()

        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        steps = {item["step_id"]: item for item in journal["steps"]}
        assert steps["replacement_predecessor_quarantine"]["status"] == "completed"
        assert steps["replacement_predecessor_quarantine"]["result"]["directory_identity"] == list(predecessor_identity)
        assert steps["replacement_package_directory_publication"]["status"] == "completed"
        assert steps["replacement_package_directory_publication"]["result"]["directory_identity"] == list(
            staged.replacement_directory_identity
        )

        published = published_package_replacement_handle(staged)
        committed = commit_package_update_graph_operation(store, plan, published)
        assert committed["phase"] == "committed"
        assert committed["commit_marker"] is True
        graph_commit = next(
            item for item in committed["steps"]
            if item["step_id"] == "manager_graph_commit"
        )
        assert graph_commit["result"]["removed_provider_records"] == []
        assert graph_commit["result"]["removed_resource_records"] == []
        assert graph_commit["result"]["removed_user_intents"] == []
        assert _directory_identity(target) == staged.replacement_directory_identity
        assert _directory_identity(staged.quarantine_dir) == predecessor_identity
    finally:
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        if journal["commit_marker"]:
            staged.finalize()
        else:
            staged.rollback()

    assert _directory_identity(target) == staged.replacement_directory_identity
    assert not staged.quarantine_dir.exists()
    assert not (target / "installed-marker.txt").exists()
    assert not list(managed_root.glob(".bvrplugin-staging-*"))


def test_journaled_package_stage_persists_identity_before_returning_handle(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)

    staged = stage_package_install_operation(
        store, plan, source, managed_root=managed_root
    )
    try:
        assert staged.plugin_id == "sample.plugin"
        assert staged.plugin_version == "1.0.0"
        assert not staged.published
        assert staged.staging_dir.is_dir()
        assert staged.staging_dir.name.startswith(".bvrplugin-staging-op_")
        assert not (managed_root / "sample.plugin").exists()

        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        assert journal["phase"] == "applying"
        steps = {item["step_id"]: item for item in journal["steps"]}
        assert steps["package_staging_directory"]["status"] == "completed"
        assert steps["package_payload_materialization"]["status"] == "completed"
        identity_result = steps["package_staging_directory"]["result"]
        staging_path = managed_root / identity_result["location"]
        assert staging_path.is_dir()
        assert identity_result["directory_identity"] == list(
            _directory_identity(staging_path)
        )
        assert steps["package_payload_materialization"]["result"]["plugin_id"] == "sample.plugin"
    finally:
        staged.rollback()

    assert not list(managed_root.glob(".bvrplugin-staging-*"))


def test_package_source_pin_is_rechecked_before_operation_enters_applying(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan("0" * 64)
    operation = store.create_operation_from_plan(plan)

    with pytest.raises(InstallationExecutionError) as error:
        stage_package_install_operation(store, plan, source, managed_root=tmp_path / "managed")

    assert error.value.code == "package_source_mismatch"
    saved = store.read_state()
    journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
    assert journal["phase"] == "planned"
    assert journal["steps"] == []


def test_package_materialization_failure_resolves_intents_and_fails_operation(tmp_path: Path):
    source = tmp_path / "invalid.bvrplugin"
    digest = make_package(source, manifest=b"not-json")
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(digest)
    operation = store.create_operation_from_plan(plan)

    with pytest.raises(PackageInstallationError):
        stage_package_install_operation(store, plan, source, managed_root=tmp_path / "managed")

    saved = store.read_state()
    journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
    assert journal["phase"] == "failed"
    assert {item["status"] for item in journal["steps"]} == {"failed"}
    managed_root = tmp_path / "managed"
    assert not list(managed_root.glob(".bvrplugin-staging-*")) if managed_root.exists() else True


def test_journals_package_publication_without_registry_or_graph_commit(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(
        store, plan, source, managed_root=managed_root
    )

    published = publish_package_install_operation(store, plan, staged)

    target = managed_root / "sample.plugin"
    assert published.plugin_id == "sample.plugin"
    assert published.plugin_version == "1.0.0"
    assert published.result.install_dir == target
    assert published.directory_identity == _directory_identity(target)
    assert published.handle is staged
    saved = store.read_state()
    journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
    steps = {item["step_id"]: item for item in journal["steps"]}
    step = steps["package_directory_publication"]
    assert step["status"] == "completed"
    assert step["result"]["directory_identity"] == list(published.directory_identity)
    assert journal["commit_marker"] is False
    assert saved["providers"] == []
    assert saved["consumers"] == []
    assert target.is_dir()
    staged.rollback()
    assert not target.exists()


def test_package_publication_refuses_existing_target_before_journaling_intent(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(
        store, plan, source, managed_root=managed_root
    )
    target = managed_root / "sample.plugin"
    target.mkdir()
    sentinel = target / "keep.txt"
    sentinel.write_text("existing package", encoding="utf-8")

    try:
        with pytest.raises(InstallationExecutionError) as error:
            publish_package_install_operation(store, plan, staged)
        assert error.value.code == "package_target_exists"
        assert sentinel.read_text(encoding="utf-8") == "existing package"
        assert staged.staging_dir.is_dir()
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        assert not any(item["step_id"] == "package_directory_publication" for item in journal["steps"])
    finally:
        staged.rollback()
        shutil.rmtree(target)


def test_package_publication_failure_resolves_intent_when_stage_is_unchanged(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(
        store, plan, source, managed_root=managed_root
    )

    def fail_publish(self):
        raise PackageInstallationError("commit_failed", "test publication failure")

    monkeypatch.setattr("vramd.plugins.installation_manager_execution.StagedPackageInstallation.publish", fail_publish)
    try:
        with pytest.raises(PackageInstallationError):
            publish_package_install_operation(store, plan, staged)
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        step = next(item for item in journal["steps"] if item["step_id"] == "package_directory_publication")
        assert step["status"] == "failed"
        assert staged.staging_dir.is_dir()
        assert not (managed_root / "sample.plugin").exists()
        assert journal["commit_marker"] is False
    finally:
        staged.rollback()


def test_package_publication_keeps_ambiguous_post_rename_intent_unresolved(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(
        store, plan, source, managed_root=managed_root
    )
    original_publish = staged.publish

    def publish_then_fail():
        original_publish()
        raise RuntimeError("simulated failure after atomic rename")

    monkeypatch.setattr("vramd.plugins.installation_manager_execution.StagedPackageInstallation.publish", lambda self: publish_then_fail())
    try:
        with pytest.raises(InstallationExecutionError) as error:
            publish_package_install_operation(store, plan, staged)
        assert error.value.code == "package_publication_failed"
        target = managed_root / "sample.plugin"
        assert target.is_dir()
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        step = next(item for item in journal["steps"] if item["step_id"] == "package_directory_publication")
        assert step["status"] == "intent"
        assert journal["commit_marker"] is False
    finally:
        staged.rollback()


def test_reads_validated_package_relative_python_lockfile_from_staging_handle(tmp_path: Path):
    from vramd.plugins.installation_manager_execution import load_package_python_provider_lockfile

    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    try:
        lockfile_dir = staged.staging_dir / "providers"
        lockfile_dir.mkdir()
        (lockfile_dir / "runtime.json").write_text(
            json.dumps({"lock_version": 1, "source": "https://pypi.org", "artifacts": []}),
            encoding="utf-8",
        )
        lockfile = load_package_python_provider_lockfile(staged, "providers/runtime.json")
        assert lockfile.lock_version == 1
        assert lockfile.source == "https://pypi.org"
        assert lockfile.artifacts == ()
    finally:
        staged.rollback()


@pytest.mark.parametrize("reference", [
    "../runtime.json",
    "/runtime.json",
    "providers/../runtime.json",
    "providers\\runtime.json",
    "providers/runtime.txt",
    "",
])
def test_rejects_unsafe_package_python_lockfile_references(tmp_path: Path, reference: str):
    from vramd.plugins.installation_manager_execution import load_package_python_provider_lockfile

    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=tmp_path / "managed")
    try:
        with pytest.raises(InstallationExecutionError) as error:
            load_package_python_provider_lockfile(staged, reference)
        assert error.value.code == "invalid_lockfile_reference"
    finally:
        staged.rollback()


def test_rejects_symlinked_package_python_lockfile(tmp_path: Path):
    from vramd.plugins.installation_manager_execution import load_package_python_provider_lockfile

    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=tmp_path / "managed")
    try:
        outside = tmp_path / "outside.json"
        outside.write_text(
            json.dumps({"lock_version": 1, "source": "https://pypi.org", "artifacts": []}),
            encoding="utf-8",
        )
        lockfile_dir = staged.staging_dir / "providers"
        lockfile_dir.mkdir()
        link = lockfile_dir / "runtime.json"
        try:
            link.symlink_to(outside)
        except (OSError, NotImplementedError):
            pytest.skip("file symlinks are unavailable")
        with pytest.raises(InstallationExecutionError) as error:
            load_package_python_provider_lockfile(staged, "providers/runtime.json")
        assert error.value.code == "unsafe_provider_lockfile"
    finally:
        staged.rollback()


def test_rejects_invalid_package_python_lockfile_contents(tmp_path: Path):
    from vramd.plugins.installation_manager_execution import load_package_python_provider_lockfile

    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=tmp_path / "managed")
    try:
        lockfile = staged.staging_dir / "runtime.json"
        lockfile.write_text('{"lock_version": 99}', encoding="utf-8")
        with pytest.raises(InstallationExecutionError) as error:
            load_package_python_provider_lockfile(staged, "runtime.json")
        assert error.value.code == "invalid_provider_lockfile"
    finally:
        staged.rollback()


def make_python_provider_plan(source_digest: str) -> dict:
    plan = make_plan(source_digest)
    body = dict(plan)
    body.pop("plan_digest")
    body["proposed_provider_installations"] = [{
        "installation_id": "prv_test_runtime",
        "provider_id": "example.python-runtime",
        "provider_version": "1.0.0",
        "kind": "python-runtime",
        "scope": "provider-isolated",
        "coexistence": "side-by-side",
        "instances": None,
        "location_id": "providers/prv_test_runtime",
        "provisioning": {
            "strategy": "python-wheel-set",
            "lockfile": "providers/runtime.json",
        },
        "source": dict(body["package_source"]),
        "supplier": {"plugin_id": "sample.plugin", "component_id": "search"},
        "action": "provision",
    }]
    body["proposed_resources"] = [{
        "resource_id": "res_test_runtime",
        "provider_installation_id": "prv_test_runtime",
        "kind": "python-environment",
        "location_id": "providers/prv_test_runtime/environment",
        "action": "create",
    }]
    body["proposed_consumer_edges"] = [{
        "edge_id": "edg_test_runtime",
        "consumer": {"plugin_id": "sample.plugin", "component_id": "search", "instance_id": None},
        "requirement_id": "runtime",
        "provider_id": "example.python-runtime",
        "provider_installation_id": "prv_test_runtime",
        "resource_id": "res_test_runtime",
        "state": "staged",
        "action": "provision",
    }]
    return {**body, "plan_digest": canonical_json_digest(body)}


class FakePythonProviderEnvironmentManager(PythonProviderEnvironmentManager):
    def __init__(self, root: Path):
        super().__init__(root, interpreter=sys.executable)

    def stage(
        self,
        *,
        provider_installation_id: str,
        operation_id: str,
        location_id: str,
        lockfile,
        on_staging_created=None,
        progress_callback=None,
    ):
        staging_root = self.root / ".staging"
        staging_root.mkdir(parents=True, exist_ok=True)
        target_parent = self.environment_path_for(location_id).parent
        target_parent.mkdir(parents=True, exist_ok=True)
        stage = staging_root / f"{operation_id}--{provider_installation_id}"
        stage.mkdir()
        (stage / "bin").mkdir()
        (stage / "lib" / "python3.14" / "site-packages").mkdir(parents=True)
        info = stage.lstat()
        identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        if on_staging_created is not None:
            on_staging_created(stage, identity)
        return StagedPythonEnvironment(
            provider_installation_id=provider_installation_id,
            operation_id=operation_id,
            location_id=location_id,
            path=stage,
            python_executable=stage / "bin" / "python",
            purelib=stage / "lib" / "python3.14" / "site-packages",
            platlib=stage / "lib" / "python3.14" / "site-packages",
            lockfile=lockfile,
        )

    def rollback_staged(self, staged):
        if not staged.path.exists():
            return False
        shutil.rmtree(staged.path)
        return True


def add_package_provider_lockfile(staged_package):
    lockfile = staged_package.staging_dir / "providers" / "runtime.json"
    lockfile.parent.mkdir(parents=True)
    lockfile.write_text(
        json.dumps({"lock_version": 1, "source": "https://pypi.org", "artifacts": []}),
        encoding="utf-8",
    )


def test_journals_and_stages_python_provider_environment_and_wheels(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_python_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged_package = stage_package_install_operation(
        store, plan, source, managed_root=tmp_path / "managed"
    )
    add_package_provider_lockfile(staged_package)
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    monkeypatch.setattr(
        "vramd.plugins.installation_manager_execution.install_provider_wheel_set",
        lambda staged, cache=None, **kwargs: PythonProviderWheelInstallationResult(0, 0, 0),
    )
    try:
        staged_provider = stage_python_provider_installation_operation(
            store, plan, staged_package, "prv_test_runtime", manager
        )
        assert staged_provider.provider_id == "example.python-runtime"
        assert staged_provider.provider_version == "1.0.0"
        assert staged_provider.environment.path.is_dir()
        assert staged_provider.directory_identity == (
            staged_provider.environment.path.stat().st_dev,
            staged_provider.environment.path.stat().st_ino,
            stat.S_IFMT(staged_provider.environment.path.stat().st_mode),
        )
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        steps = {item["step_id"]: item for item in journal["steps"]}
        prefix = "python_provider_prv_test_runtime"
        assert steps[f"{prefix}_staging"]["status"] == "completed"
        assert steps[f"{prefix}_environment"]["status"] == "completed"
        assert steps[f"{prefix}_wheels"]["status"] == "completed"
        assert steps[f"{prefix}_staging"]["result"]["directory_identity"] == list(staged_provider.directory_identity)
    finally:
        staged_package.rollback()
        for path in (tmp_path / "provider-root" / ".staging").glob("*"):
            shutil.rmtree(path)


def test_journals_atomic_python_provider_publication_without_graph_commit(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_python_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged_package = stage_package_install_operation(
        store, plan, source, managed_root=tmp_path / "managed"
    )
    add_package_provider_lockfile(staged_package)
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    monkeypatch.setattr(
        "vramd.plugins.installation_manager_execution.install_provider_wheel_set",
        lambda staged, cache=None: PythonProviderWheelInstallationResult(0, 0, 0),
    )

    staged_provider = stage_python_provider_installation_operation(
        store, plan, staged_package, "prv_test_runtime", manager
    )

    def publish(staged, *, provider_version):
        target = manager.environment_path_for(staged.location_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        staged.path.rename(target)
        return PublishedPythonEnvironment(
            provider_installation_id=staged.provider_installation_id,
            operation_id=staged.operation_id,
            location_id=staged.location_id,
            provider_version=provider_version,
            path=target,
            lock_digest="a" * 64,
        )

    monkeypatch.setattr(manager, "publish", publish)
    try:
        published = publish_python_provider_installation_operation(
            store, plan, staged_provider, manager
        )
        assert published.environment.path.is_dir()
        assert published.directory_identity == staged_provider.directory_identity
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        steps = {item["step_id"]: item for item in journal["steps"]}
        step = steps["python_provider_prv_test_runtime_publish"]
        assert step["status"] == "completed"
        assert step["result"]["directory_identity"] == list(staged_provider.directory_identity)
        assert journal["commit_marker"] is False
        assert saved["providers"] == []
        assert saved["consumers"] == []
    finally:
        staged_package.rollback()
        target = manager.environment_path_for("providers/prv_test_runtime")
        if target.exists():
            shutil.rmtree(target)



def _stage_test_python_provider(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_python_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged_package = stage_package_install_operation(
        store, plan, source, managed_root=tmp_path / "managed"
    )
    add_package_provider_lockfile(staged_package)
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    monkeypatch.setattr(
        "vramd.plugins.installation_manager_execution.install_provider_wheel_set",
        lambda staged, cache=None: PythonProviderWheelInstallationResult(0, 0, 0),
    )
    staged_provider = stage_python_provider_installation_operation(
        store, plan, staged_package, "prv_test_runtime", manager
    )
    return store, operation, staged_package, manager, staged_provider


def test_compensates_python_provider_staging_from_reopened_journal(tmp_path: Path, monkeypatch):
    store, operation, staged_package, manager, staged_provider = _stage_test_python_provider(tmp_path, monkeypatch)
    staging_path = staged_provider.environment.path
    identity = staged_provider.directory_identity
    assert staging_path.is_dir()
    staged_package.rollback()

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    recovered_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    assert compensate_python_provider_staging_operation(
        reopened, operation["operation_id"], "prv_test_runtime", recovered_manager
    ) is True
    assert not staging_path.exists()

    saved = reopened.read_state()
    journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
    steps = {item["step_id"]: item for item in journal["steps"]}
    compensation = steps["python_provider_prv_test_runtime_staging_compensation"]
    assert compensation["status"] == "compensated"
    assert compensation["result"]["directory_identity"] == list(identity)
    assert journal["phase"] == "compensating"


def test_python_provider_staging_compensation_is_idempotent_after_removal(tmp_path: Path, monkeypatch):
    store, operation, staged_package, manager, staged_provider = _stage_test_python_provider(tmp_path, monkeypatch)
    staging_path = staged_provider.environment.path
    staged_package.rollback()
    shutil.rmtree(staging_path)

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    recovered_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    assert compensate_python_provider_staging_operation(
        reopened, operation["operation_id"], "prv_test_runtime", recovered_manager
    ) is True
    assert compensate_python_provider_staging_operation(
        reopened, operation["operation_id"], "prv_test_runtime", recovered_manager
    ) is True
    assert not staging_path.exists()


def test_python_provider_staging_compensation_refuses_replaced_directory(tmp_path: Path, monkeypatch):
    store, operation, staged_package, manager, staged_provider = _stage_test_python_provider(tmp_path, monkeypatch)
    staging_path = staged_provider.environment.path
    displaced = staging_path.with_name("displaced-provider-staging")
    staged_package.rollback()
    staging_path.rename(displaced)
    staging_path.mkdir()
    sentinel = staging_path / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    recovered_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    with pytest.raises(InstallationExecutionError) as error:
        compensate_python_provider_staging_operation(
            reopened, operation["operation_id"], "prv_test_runtime", recovered_manager
        )
    assert error.value.code == "provider_staging_identity_mismatch"
    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert displaced.is_dir()



def _publish_test_python_provider(store, operation, staged_package, manager, staged_provider):
    def publish(staged, *, provider_version):
        target = manager.environment_path_for(staged.location_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        staged.path.rename(target)
        return PublishedPythonEnvironment(
            provider_installation_id=staged.provider_installation_id,
            operation_id=staged.operation_id,
            location_id=staged.location_id,
            provider_version=provider_version,
            path=target,
            lock_digest="a" * 64,
        )
    manager.publish = publish
    published = publish_python_provider_installation_operation(
        store,
        make_python_provider_plan_from_operation(operation),
        staged_provider,
        manager,
    )
    return published


def make_python_provider_plan_from_operation(operation):
    return {**operation["plan_snapshot"], "plan_digest": operation["plan_digest"]}


def test_compensates_published_python_provider_from_reopened_journal(tmp_path: Path, monkeypatch):
    store, operation, staged_package, manager, staged_provider = _stage_test_python_provider(tmp_path, monkeypatch)
    published = _publish_test_python_provider(store, operation, staged_package, manager, staged_provider)
    target = published.environment.path
    identity = published.directory_identity
    assert target.is_dir()
    staged_package.rollback()

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    recovered_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    monkeypatch.setattr(recovered_manager, "_verify_published_marker", lambda environment: None)
    assert compensate_python_provider_publication_operation(
        reopened, operation["operation_id"], "prv_test_runtime", recovered_manager
    ) is True
    assert not target.exists()

    saved = reopened.read_state()
    journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
    steps = {item["step_id"]: item for item in journal["steps"]}
    compensation = steps["python_provider_prv_test_runtime_publication_compensation"]
    assert compensation["status"] == "compensated"
    assert compensation["result"]["directory_identity"] == list(identity)
    assert journal["phase"] == "compensating"


def test_published_python_provider_compensation_is_idempotent_after_removal(tmp_path: Path, monkeypatch):
    store, operation, staged_package, manager, staged_provider = _stage_test_python_provider(tmp_path, monkeypatch)
    published = _publish_test_python_provider(store, operation, staged_package, manager, staged_provider)
    target = published.environment.path
    staged_package.rollback()
    shutil.rmtree(target)

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    recovered_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    assert compensate_python_provider_publication_operation(
        reopened, operation["operation_id"], "prv_test_runtime", recovered_manager
    ) is True
    assert compensate_python_provider_publication_operation(
        reopened, operation["operation_id"], "prv_test_runtime", recovered_manager
    ) is True
    assert not target.exists()


def test_published_python_provider_compensation_refuses_replaced_directory(tmp_path: Path, monkeypatch):
    store, operation, staged_package, manager, staged_provider = _stage_test_python_provider(tmp_path, monkeypatch)
    published = _publish_test_python_provider(store, operation, staged_package, manager, staged_provider)
    target = published.environment.path
    displaced = target.with_name("displaced-provider")
    staged_package.rollback()
    target.rename(displaced)
    target.mkdir()
    sentinel = target / "keep.txt"
    sentinel.write_text("keep", encoding="utf-8")

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    recovered_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    with pytest.raises(InstallationExecutionError) as error:
        compensate_python_provider_publication_operation(
            reopened, operation["operation_id"], "prv_test_runtime", recovered_manager
        )
    assert error.value.code == "provider_publication_identity_mismatch"
    assert sentinel.read_text(encoding="utf-8") == "keep"
    assert displaced.is_dir()


def test_published_python_provider_compensation_rejects_committed_operation(tmp_path: Path, monkeypatch):
    store, operation, staged_package, manager, staged_provider = _stage_test_python_provider(tmp_path, monkeypatch)
    _publish_test_python_provider(store, operation, staged_package, manager, staged_provider)
    store.commit_operation(
        operation["operation_id"],
        expected_graph_digest=operation["plan_snapshot"]["manager_graph_snapshot_digest"],
    )
    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    recovered_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    with pytest.raises(InstallationExecutionError) as error:
        compensate_python_provider_publication_operation(
            reopened, operation["operation_id"], "prv_test_runtime", recovered_manager
        )
    assert error.value.code == "operation_not_compensatable"



def test_recovers_interrupted_package_install_by_compensating_published_payload(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    published = publish_package_install_operation(store, plan, staged)
    target = published.result.install_dir
    assert target.is_dir()
    abandon_staged_handle_after_simulated_process_exit(staged)

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    assert recover_precommit_package_install_operation(
        reopened, operation["operation_id"], manager, managed_root=managed_root
    ) is True
    assert not target.exists()
    saved = reopened.read_state()
    journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
    assert journal["phase"] == "failed"
    assert journal["commit_marker"] is False
    steps = {item["step_id"]: item for item in journal["steps"]}
    assert steps["package_directory_compensation"]["status"] == "compensated"
    assert steps["package_staging_compensation"]["status"] == "compensated"


def test_precommit_recovery_refuses_ambiguous_provider_publication_before_cleanup(tmp_path: Path, monkeypatch):
    store, operation, staged_package, manager, staged_provider = _stage_test_python_provider(tmp_path, monkeypatch)
    staging_path = staged_provider.environment.path
    store.record_operation_step_intent(
        operation["operation_id"],
        step_id="python_provider_prv_test_runtime_publish",
        action="publish_python_provider_environment",
        resource_ids=["prv_test_runtime"],
    )
    staged_package.close()

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    recovered_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    with pytest.raises(InstallationExecutionError) as error:
        recover_precommit_package_install_operation(
            reopened, operation["operation_id"], recovered_manager
        )
    assert error.value.code == "provider_publication_recovery_ambiguous"
    assert staging_path.is_dir()
    saved = reopened.read_state()
    journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
    assert journal["phase"] == "applying"
    assert not any(item["step_id"].endswith("_compensation") for item in journal["steps"])




def test_recovery_dispatcher_restores_predecessor_after_interrupted_package_update(tmp_path: Path):
    source = tmp_path / "replacement.bvrplugin"
    manifest = json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "2.0.0"},
        "components": [{
            "id": "search", "type": "tool", "name": "Search", "description": "Search",
            "dependencies": [], "actions": [{
                "id": "query", "name": "Query", "description": "Run query",
                "permissions": ["network.search"],
            }],
        }],
    }).encode()
    source_digest = make_package(source, manifest=manifest)
    replacement = make_plan(source_digest)
    replacement_body = dict(replacement)
    replacement_body.pop("plan_digest")
    replacement_body["package"]["version"] = "2.0.0"
    replacement = {**replacement_body, "plan_digest": canonical_json_digest(replacement_body)}
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "sample.plugin", "component_id": None},
        "executable": True,
        "released_consumer_edges": [],
        "provider_decisions": [],
        "resource_decisions": [],
        "warnings": [],
    }
    plan = build_package_update_preview_plan(
        package_id="sample.plugin",
        state_snapshot={"providers": [], "consumers": [], "resources": [], "user_intents": []},
        removal_plan=removal,
        replacement_install_plan=replacement,
    )
    managed_root = tmp_path / "managed"
    predecessor = managed_root / "sample.plugin"
    predecessor.mkdir(parents=True)
    (predecessor / "installed-marker.txt").write_text("old package", encoding="utf-8")
    predecessor_identity = _directory_identity(predecessor)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_replacement_operation(store, plan, source, managed_root=managed_root)
    publish_package_replacement_operation(store, plan, staged)

    # Simulate process loss without running the live handle's rollback/close path.
    descriptor = staged._staged._lock_descriptor
    if descriptor is not None:
        os.close(descriptor)
        staged._staged._lock_descriptor = None
    staged._staged._closed = True
    staged._closed = True

    registry = PluginRegistry(tmp_path / "registry.json")
    registry.register_installation("sample.plugin", "1.0.0", installed_at="2026-01-01T00:00:00+00:00")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    result = recover_installation_manager_operations(
        InstallationManagerStateStore(tmp_path / "state.json"),
        registry,
        manager,
        managed_root=managed_root,
    )

    assert result["compensated_operation_ids"] == [operation["operation_id"]]
    assert _directory_identity(predecessor) == predecessor_identity
    assert (predecessor / "installed-marker.txt").read_text(encoding="utf-8") == "old package"
    operation_suffix = operation["operation_id"].removeprefix("op_")
    assert not (managed_root / f".bvrplugin-staging-op_{operation_suffix}").exists()
    assert not (managed_root / f".bvrplugin-quarantine-op_{operation_suffix}").exists()
    assert registry.get_entry("sample.plugin").plugin_version == "1.0.0"
    recovered = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation["operation_id"])
    assert recovered["phase"] == "failed"
    steps = {item["step_id"]: item for item in recovered["steps"]}
    assert steps["replacement_package_compensation"]["status"] == "compensated"


def test_recovery_dispatcher_finishes_committed_package_update(tmp_path: Path):
    source = tmp_path / "replacement.bvrplugin"
    manifest = json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "2.0.0"},
        "components": [{
            "id": "search", "type": "tool", "name": "Search", "description": "Search",
            "dependencies": [], "actions": [{
                "id": "query", "name": "Query", "description": "Run query",
                "permissions": ["network.search"],
            }],
        }],
    }).encode()
    source_digest = make_package(source, manifest=manifest)
    replacement = make_plan(source_digest)
    replacement_body = dict(replacement)
    replacement_body.pop("plan_digest")
    replacement_body["package"]["version"] = "2.0.0"
    replacement = {**replacement_body, "plan_digest": canonical_json_digest(replacement_body)}
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "sample.plugin", "component_id": None},
        "executable": True,
        "released_consumer_edges": [],
        "provider_decisions": [],
        "resource_decisions": [],
        "warnings": [],
    }
    plan = build_package_update_preview_plan(
        package_id="sample.plugin",
        state_snapshot={"providers": [], "consumers": [], "resources": [], "user_intents": []},
        removal_plan=removal,
        replacement_install_plan=replacement,
    )
    managed_root = tmp_path / "managed"
    predecessor = managed_root / "sample.plugin"
    predecessor.mkdir(parents=True)
    (predecessor / "installed-marker.txt").write_text("old package", encoding="utf-8")
    store = InstallationManagerStateStore(tmp_path / "state.json")
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_replacement_operation(store, plan, source, managed_root=managed_root)
    publish_package_replacement_operation(store, plan, staged)
    published = published_package_replacement_handle(staged)
    commit_package_update_graph_operation(store, plan, published)
    old_timestamp = "2026-01-01T00:00:00+00:00"
    registry = PluginRegistry(tmp_path / "registry.json")
    registry.register_installation("sample.plugin", "1.0.0", installed_at=old_timestamp)

    # Simulate process loss after graph commit, before registry update/finalization.
    descriptor = staged._staged._lock_descriptor
    if descriptor is not None:
        os.close(descriptor)
        staged._staged._lock_descriptor = None
    staged._staged._closed = True
    staged._closed = True

    result = recover_installation_manager_operations(
        InstallationManagerStateStore(tmp_path / "state.json"),
        registry,
        FakePythonProviderEnvironmentManager(tmp_path / "provider-root"),
        managed_root=managed_root,
    )
    entry = registry.get_entry("sample.plugin")
    assert result["compensated_operation_ids"] == []
    assert entry.plugin_version == "2.0.0"
    assert entry.installed_at == old_timestamp
    assert _directory_identity(predecessor) == staged.replacement_directory_identity
    assert not (managed_root / f".bvrplugin-quarantine-op_{operation['operation_id'].removeprefix('op_')}").exists()
    recovered = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation["operation_id"])
    steps = {item["step_id"]: item for item in recovered["steps"]}
    assert recovered["phase"] == "committed"
    assert recovered["commit_marker"] is True
    assert steps["plugin_registry_update"]["status"] == "completed"
    assert steps["replacement_predecessor_finalization"]["status"] == "completed"




def test_committed_update_cleans_only_journaled_removed_python_provider(tmp_path: Path):
    provider = {
        "installation_id": "prv_old",
        "provider_id": "com.example.runtime",
        "provider_version": "1.0.0",
        "kind": "python-runtime",
        "scope": "provider-isolated",
        "coexistence": "side-by-side",
        "instances": None,
        "provisioning": {"strategy": "python-wheel-set", "lockfile": "locks/runtime.json"},
        "location_id": "providers/prv_old",
        "source": {
            "source_type": "package-payload", "canonical_source": None,
            "artifact": "sample.plugin-1.0.0.bvrplugin", "sha256": "a" * 64,
            "lock_reference": None,
        },
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "created_at": "2026-12-19T00:00:00+00:00",
        "updated_at": "2026-12-19T00:00:00+00:00",
    }
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.put_provider(provider)
    body = {
        "plan_version": 1,
        "operation_type": "update",
        "package": {"plugin_id": "sample.plugin", "version": "2.0.0"},
        "remove_consumer_edge_ids": [],
        "remove_provider_installation_ids": ["prv_old"],
        "remove_resource_ids": [],
        "detach_resource_ids": [],
        "remove_user_intent_resource_ids": [],
        "executable": True,
    }
    plan = {**body, "plan_digest": canonical_json_digest(body)}
    operation = store.create_operation_from_plan(plan)
    store.transition_operation(operation["operation_id"], "applying")
    snapshot = store.read_state()
    store.commit_update_operation(
        operation["operation_id"],
        remove_consumer_edge_ids=[],
        remove_provider_installation_ids=["prv_old"],
        expected_graph_digest=manager_graph_snapshot_digest(snapshot),
        commit_step={
            "step_id": "manager_graph_commit",
            "action": "commit_updated_manager_dependency_graph",
            "resource_ids": [],
            "status": "completed",
            "result": {
                "removed_provider_records": [provider],
                "removed_resource_records": [],
                "removed_user_intents": [],
            },
            "compensation": None,
        },
    )

    class FakeEnvironmentManager:
        def __init__(self):
            self.resolved = []
            self.removed = []

        def resolve_published(self, record):
            self.resolved.append(record["installation_id"])
            return type("Resolved", (), {
                "provider_installation_id": record["installation_id"],
                "operation_id": "op_provider_old",
                "location_id": record["location_id"],
                "provider_version": record["provider_version"],
                "lock_digest": "b" * 64,
                "path": provider_environment,
            })()

        def rollback_published(self, published):
            self.removed.append(published.provider_installation_id)
            return True

    provider_environment = tmp_path / "provider-environment"
    provider_environment.mkdir()
    manager = FakeEnvironmentManager()
    from vramd.plugins.installation_manager_execution import cleanup_removed_package_update_providers

    result = cleanup_removed_package_update_providers(
        store, operation["operation_id"], environment_manager=manager
    )
    assert result == ["prv_old"]
    assert manager.resolved == ["prv_old"]
    assert manager.removed == ["prv_old"]

    journal = next(
        item for item in store.read_state()["operations"]
        if item["operation_id"] == operation["operation_id"]
    )
    cleanup_step = next(
        item for item in journal["steps"]
        if item["step_id"] == "removed_provider_cleanup_prv_old"
    )
    assert cleanup_step["status"] == "completed"
    assert cleanup_step["result"]["directory_removed"] is True

    assert cleanup_removed_package_update_providers(
        store, operation["operation_id"], environment_manager=manager
    ) == ["prv_old"]
    assert manager.removed == ["prv_old"]


def test_recovery_dispatcher_compensates_precommit_and_is_idempotent(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    published = publish_package_install_operation(store, plan, staged)
    target = published.result.install_dir
    abandon_staged_handle_after_simulated_process_exit(staged)

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    registry = PluginRegistry(tmp_path / "registry.json")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    result = recover_installation_manager_operations(
        reopened, registry, manager, managed_root=managed_root
    )
    assert result["compensated_operation_ids"] == [operation["operation_id"]]
    assert result["registry_entries"] == []
    assert not target.exists()
    assert recover_installation_manager_operations(
        reopened, registry, manager, managed_root=managed_root
    ) == {"compensated_operation_ids": [], "registry_entries": []}


def test_recovery_dispatcher_publishes_committed_registry_without_compensation(tmp_path: Path):
    store, plan, published = _committed_package_for_registry(tmp_path)
    registry = PluginRegistry(tmp_path / "registry.json")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    operation_id = store.read_state()["operations"][0]["operation_id"]

    result = recover_installation_manager_operations(
        InstallationManagerStateStore(tmp_path / "state.json"),
        registry,
        manager,
        managed_root=tmp_path / "managed",
    )
    assert result["compensated_operation_ids"] == []
    assert len(result["registry_entries"]) == 1
    assert result["registry_entries"][0].plugin_id == "sample.plugin"
    assert published.result.install_dir.is_dir()
    operation = next(
        item for item in store.read_state()["operations"]
        if item["operation_id"] == operation_id
    )
    assert operation["commit_marker"] is True
    assert operation["phase"] == "committed"


def test_provider_publication_never_replaces_existing_shared_environment(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_python_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged_package = stage_package_install_operation(
        store, plan, source, managed_root=tmp_path / "managed"
    )
    add_package_provider_lockfile(staged_package)
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    monkeypatch.setattr(
        "vramd.plugins.installation_manager_execution.install_provider_wheel_set",
        lambda staged, cache=None: PythonProviderWheelInstallationResult(0, 0, 0),
    )
    staged_provider = stage_python_provider_installation_operation(
        store, plan, staged_package, "prv_test_runtime", manager
    )
    target = manager.environment_path_for("providers/prv_test_runtime")
    target.mkdir(parents=True)
    sentinel = target / "shared-provider-data"
    sentinel.write_text("keep", encoding="utf-8")
    monkeypatch.setattr(
        manager,
        "publish",
        lambda *args, **kwargs: pytest.fail("publish must not run when the target exists"),
    )
    try:
        with pytest.raises(InstallationExecutionError) as error:
            publish_python_provider_installation_operation(
                store, plan, staged_provider, manager
            )
        assert error.value.code == "provider_target_exists"
        assert sentinel.read_text(encoding="utf-8") == "keep"
        assert staged_provider.environment.path.is_dir()
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        assert not any(item["step_id"] == "python_provider_prv_test_runtime_publish" for item in journal["steps"])
    finally:
        staged_package.rollback()
        if staged_provider.environment.path.exists():
            shutil.rmtree(staged_provider.environment.path)
        if target.exists():
            shutil.rmtree(target)


def test_provider_publication_failure_resolves_intent_when_stage_is_unchanged(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_python_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged_package = stage_package_install_operation(
        store, plan, source, managed_root=tmp_path / "managed"
    )
    add_package_provider_lockfile(staged_package)
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    monkeypatch.setattr(
        "vramd.plugins.installation_manager_execution.install_provider_wheel_set",
        lambda staged, cache=None: PythonProviderWheelInstallationResult(0, 0, 0),
    )
    staged_provider = stage_python_provider_installation_operation(
        store, plan, staged_package, "prv_test_runtime", manager
    )

    def fail_publish(staged, *, provider_version):
        raise PythonProviderEnvironmentError("publish_failed", "test publication failure")

    monkeypatch.setattr(manager, "publish", fail_publish)
    try:
        with pytest.raises(PythonProviderEnvironmentError):
            publish_python_provider_installation_operation(
                store, plan, staged_provider, manager
            )
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        step = next(item for item in journal["steps"] if item["step_id"] == "python_provider_prv_test_runtime_publish")
        assert step["status"] == "failed"
        assert staged_provider.environment.path.is_dir()
        assert not manager.environment_path_for("providers/prv_test_runtime").exists()
        assert journal["commit_marker"] is False
    finally:
        staged_package.rollback()
        if staged_provider.environment.path.exists():
            shutil.rmtree(staged_provider.environment.path)


def test_python_provider_wheel_failure_rolls_back_exact_staging_directory(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_python_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged_package = stage_package_install_operation(
        store, plan, source, managed_root=tmp_path / "managed"
    )
    add_package_provider_lockfile(staged_package)
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")

    def fail_install(staged, cache=None):
        raise PythonProviderWheelInstallationError("test_failure", "wheel installation failed")

    monkeypatch.setattr(
        "vramd.plugins.installation_manager_execution.install_provider_wheel_set",
        fail_install,
    )
    try:
        with pytest.raises(PythonProviderWheelInstallationError):
            stage_python_provider_installation_operation(
                store, plan, staged_package, "prv_test_runtime", manager
            )
        assert not list((tmp_path / "provider-root" / ".staging").glob("*"))
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        steps = {item["step_id"]: item for item in journal["steps"]}
        prefix = "python_provider_prv_test_runtime"
        assert steps[f"{prefix}_wheels"]["status"] == "failed"
        assert steps[f"{prefix}_rollback"]["status"] == "completed"
    finally:
        staged_package.rollback()


def test_python_provider_stager_explicitly_rejects_other_strategies(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_python_provider_plan(source_digest)
    body = dict(plan)
    body.pop("plan_digest")
    body["proposed_provider_installations"][0]["provisioning"]["strategy"] = "managed-service"
    plan = {**body, "plan_digest": canonical_json_digest(body)}
    operation = store.create_operation_from_plan(plan)
    staged_package = stage_package_install_operation(
        store, plan, source, managed_root=tmp_path / "managed"
    )
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    try:
        with pytest.raises(InstallationExecutionError) as error:
            stage_python_provider_installation_operation(
                store, plan, staged_package, "prv_test_runtime", manager
            )
        assert error.value.code == "unsupported_provider_strategy"
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        assert [item for item in journal["steps"] if item["step_id"].startswith("python_provider_")] == []
    finally:
        staged_package.rollback()



def test_commits_published_package_and_graph_atomically(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=tmp_path / "managed")
    try:
        published = publish_package_install_operation(store, plan, staged)
        committed = commit_package_install_graph_operation(store, plan, published)
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        assert committed["phase"] == "committed"
        assert committed["commit_marker"] is True
        assert journal["commit_marker"] is True
        assert any(item["step_id"] == "manager_graph_commit" and item["status"] == "completed" for item in journal["steps"])
        assert saved["providers"] == []
        assert saved["resources"] == []
        assert saved["consumers"] == []
    finally:
        staged.rollback()


def test_package_graph_commit_rejects_stale_snapshot(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=tmp_path / "managed")
    published = publish_package_install_operation(store, plan, staged)
    store.put_resource({
        "resource_id": "res_external_change",
        "kind": "data-directory",
        "provider_installation_id": None,
        "location_id": "resources/external",
        "data_location_id": None,
        "config_location_id": None,
        "retention_policy": "retain",
        "cleanup_state": "none",
        "created_at": "2026-12-19T00:00:00+00:00",
        "updated_at": "2026-12-19T00:00:00+00:00",
    })
    try:
        with pytest.raises(InstallationExecutionError) as error:
            commit_package_install_graph_operation(store, plan, published)
        assert error.value.code == "stale_graph_snapshot"
        saved = store.read_state()
        journal = next(item for item in saved["operations"] if item["operation_id"] == operation["operation_id"])
        assert journal["phase"] == "applying"
        assert journal["commit_marker"] is False
        assert saved["providers"] == []
        assert saved["consumers"] == []
    finally:
        staged.rollback()


def test_commits_published_python_provider_graph_with_package(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_python_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged_package = stage_package_install_operation(store, plan, source, managed_root=tmp_path / "managed")
    add_package_provider_lockfile(staged_package)
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    monkeypatch.setattr(
        "vramd.plugins.installation_manager_execution.install_provider_wheel_set",
        lambda staged, cache=None: PythonProviderWheelInstallationResult(0, 0, 0),
    )
    try:
        staged_provider = stage_python_provider_installation_operation(
            store, plan, staged_package, "prv_test_runtime", manager
        )
        published_provider = publish_python_provider_installation_operation(
            store, plan, staged_provider, manager
        )
        published_package = publish_package_install_operation(store, plan, staged_package)
        committed = commit_package_install_graph_operation(
            store, plan, published_package, [published_provider]
        )
        saved = store.read_state()
        assert committed["phase"] == "committed"
        assert committed["commit_marker"] is True
        assert [item["installation_id"] for item in saved["providers"]] == ["prv_test_runtime"]
        assert [item["resource_id"] for item in saved["resources"]] == ["res_test_runtime"]
        assert [item["edge_id"] for item in saved["consumers"]] == ["edg_test_runtime"]
        assert saved["providers"][0]["lifecycle_state"] == "installed"
        assert saved["consumers"][0]["state"] == "committed"
        assert any(item["step_id"] == "manager_graph_commit" and item["status"] == "completed" for item in committed["steps"])
    finally:
        staged_package.rollback()
        target = manager.environment_path_for("providers/prv_test_runtime")
        if target.exists():
            shutil.rmtree(target)
        staging = manager.root / ".staging"
        if staging.exists():
            shutil.rmtree(staging)


def _committed_package_for_registry(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    published = publish_package_install_operation(store, plan, staged)
    commit_package_install_graph_operation(store, plan, published)
    return store, plan, published


def test_publishes_registry_only_after_graph_commit(tmp_path: Path):
    store, plan, published = _committed_package_for_registry(tmp_path)
    registry = PluginRegistry(tmp_path / "registry.json")

    entry = publish_package_install_registry_operation(store, plan, published, registry)

    assert entry.plugin_id == "sample.plugin"
    assert entry.plugin_version == "1.0.0"
    operation = store.read_state()["operations"][0]
    assert operation["phase"] == "committed"
    assert operation["commit_marker"] is True
    step = next(item for item in operation["steps"] if item["step_id"] == "plugin_registry_publication")
    assert step["status"] == "completed"
    assert registry.get_entry("sample.plugin") == entry


def test_registry_publication_is_idempotent_after_registry_write_before_journal_result(tmp_path: Path):
    store, plan, published = _committed_package_for_registry(tmp_path)
    registry = PluginRegistry(tmp_path / "registry.json")
    operation = store.read_state()["operations"][0]
    store.record_operation_step_intent(
        operation["operation_id"],
        step_id="plugin_registry_publication",
        action="register_installed_package",
    )
    existing = registry.register_installation("sample.plugin", "1.0.0")

    entry = publish_package_install_registry_operation(store, plan, published, registry)

    assert entry == existing
    saved = store.read_state()["operations"][0]
    step = next(item for item in saved["steps"] if item["step_id"] == "plugin_registry_publication")
    assert step["status"] == "completed"


def test_registry_publication_failure_keeps_graph_committed_and_marks_pending(tmp_path: Path, monkeypatch):
    store, plan, published = _committed_package_for_registry(tmp_path)
    registry = PluginRegistry(tmp_path / "registry.json")

    def fail_registration(*args, **kwargs):
        raise RuntimeError("simulated registry failure")

    monkeypatch.setattr(registry, "register_installation", fail_registration)
    with pytest.raises(InstallationExecutionError) as error:
        publish_package_install_registry_operation(store, plan, published, registry)

    assert error.value.code == "registry_publication_pending"
    operation = store.read_state()["operations"][0]
    assert operation["phase"] == "activation_pending"
    assert operation["commit_marker"] is True
    assert operation["pending_work"] == [{
        "kind": "activation",
        "resource_id": operation["operation_id"],
        "step_id": "plugin_registry_publication",
    }]
    assert store.read_state()["providers"] == []
    assert store.read_state()["consumers"] == []


def test_registry_publication_rejects_uncommitted_operation(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=tmp_path / "managed")
    published = publish_package_install_operation(store, plan, staged)
    registry = PluginRegistry(tmp_path / "registry.json")

    with pytest.raises(InstallationExecutionError) as error:
        publish_package_install_registry_operation(store, plan, published, registry)

    assert error.value.code == "operation_not_committed"
    assert registry.list_entries() == []
    staged.rollback()


def test_compensates_staging_directory_from_reopened_journal(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    staging_path = staged.staging_dir
    abandon_staged_handle_after_simulated_process_exit(staged)
    assert staging_path.is_dir()

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    assert compensate_package_install_staging_operation(
        reopened, operation["operation_id"]
    )
    assert not staging_path.exists()
    saved = reopened.read_state()["operations"][0]
    step = next(item for item in saved["steps"] if item["step_id"] == "package_staging_compensation")
    assert step["status"] == "compensated"
    assert step["result"]["directory_removed"] is True


def test_staging_compensation_is_idempotent_after_package_publication_rename(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    staging_path = staged.staging_dir
    staged.publish()
    staged.close()

    assert not staging_path.exists()
    assert compensate_package_install_staging_operation(
        InstallationManagerStateStore(tmp_path / "state.json"),
        operation["operation_id"],
    )
    assert (managed_root / "sample.plugin").is_dir()


def test_staging_compensation_refuses_replaced_staging_directory(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    staging_path = staged.staging_dir
    abandon_staged_handle_after_simulated_process_exit(staged)
    staging_path.rename(managed_root / "displaced-staging")
    staging_path.mkdir()

    with pytest.raises(InstallationExecutionError) as error:
        compensate_package_install_staging_operation(
            InstallationManagerStateStore(tmp_path / "state.json"),
            operation["operation_id"],
        )
    assert error.value.code == "package_staging_identity_mismatch"
    assert staging_path.is_dir()


def test_staging_compensation_refuses_unresolved_staging_identity(tmp_path: Path):
    store = InstallationManagerStateStore(tmp_path / "state.json")
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    store.transition_operation(operation["operation_id"], "applying")
    store.record_operation_step_intent(
        operation["operation_id"],
        step_id="package_staging_directory",
        action="create_package_staging_directory",
    )
    with pytest.raises(InstallationExecutionError) as error:
        compensate_package_install_staging_operation(
            store, operation["operation_id"], managed_root=tmp_path / "managed"
        )
    assert error.value.code == "package_staging_identity_not_journaled"


def test_compensates_published_package_from_reopened_journal(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    publish_package_install_operation(store, plan, staged)
    staged.close()

    reopened = InstallationManagerStateStore(tmp_path / "state.json")
    assert compensate_package_install_publication_operation(
        reopened, operation["operation_id"]
    )
    assert not (managed_root / "sample.plugin").exists()
    saved = reopened.read_state()["operations"][0]
    assert saved["phase"] == "compensating"
    step = next(item for item in saved["steps"] if item["step_id"] == "package_directory_compensation")
    assert step["status"] == "compensated"
    assert step["result"]["directory_removed"] is True

    # A retry after restart is idempotent.
    assert compensate_package_install_publication_operation(
        InstallationManagerStateStore(tmp_path / "state.json"),
        operation["operation_id"],
    )


def test_compensation_recovers_ambiguous_package_rename_from_staging_identity(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    store.record_operation_step_intent(
        operation["operation_id"],
        step_id="package_directory_publication",
        action="publish_package_directory",
        compensation={"action": "remove_operation_owned_published_package_directory"},
    )
    staged.publish()  # Simulate the rename succeeding before its result is journaled.
    staged.close()

    assert compensate_package_install_publication_operation(
        InstallationManagerStateStore(tmp_path / "state.json"),
        operation["operation_id"],
    )
    assert not (managed_root / "sample.plugin").exists()


def test_package_compensation_refuses_replaced_published_directory(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    staged = stage_package_install_operation(store, plan, source, managed_root=managed_root)
    publish_package_install_operation(store, plan, staged)
    staged.close()
    target = managed_root / "sample.plugin"
    target.rename(managed_root / "displaced.plugin")
    target.mkdir()

    with pytest.raises(InstallationExecutionError) as error:
        compensate_package_install_publication_operation(
            InstallationManagerStateStore(tmp_path / "state.json"),
            operation["operation_id"],
        )
    assert error.value.code == "published_package_identity_mismatch"
    assert target.is_dir()


def test_recovers_registry_publication_from_committed_journal_without_package_handle(tmp_path: Path):
    store, plan, published = _committed_package_for_registry(tmp_path)
    operation_id = store.read_state()["operations"][0]["operation_id"]
    registry = PluginRegistry(tmp_path / "registry.json")

    # Simulate a fresh process: reopen the durable state and do not pass the
    # in-memory PublishedPackageInstallation handle to recovery.
    reopened_store = InstallationManagerStateStore(tmp_path / "state.json")
    entry = recover_package_install_registry_operation(
        reopened_store,
        operation_id,
        registry,
        managed_root=tmp_path / "managed",
    )

    assert entry.plugin_id == "sample.plugin"
    assert entry.plugin_version == "1.0.0"
    operation = reopened_store.read_state()["operations"][0]
    assert operation["phase"] == "committed"
    step = next(item for item in operation["steps"] if item["step_id"] == "plugin_registry_publication")
    assert step["status"] == "completed"



def test_recovery_pass_publishes_pending_registry_entries_once(tmp_path: Path):
    store, plan, published = _committed_package_for_registry(tmp_path)
    registry = PluginRegistry(tmp_path / "registry.json")
    reopened_store = InstallationManagerStateStore(tmp_path / "state.json")

    recovered = recover_pending_package_install_registry_operations(
        reopened_store,
        registry,
        managed_root=tmp_path / "managed",
    )

    assert len(recovered) == 1
    assert recovered[0].plugin_id == "sample.plugin"
    assert recovered[0].plugin_version == "1.0.0"
    operation = reopened_store.read_state()["operations"][0]
    step = next(item for item in operation["steps"] if item["step_id"] == "plugin_registry_publication")
    assert step["status"] == "completed"
    assert registry.get_entry("sample.plugin") == recovered[0]

    # A second startup pass ignores the completed registry-publication step.
    assert recover_pending_package_install_registry_operations(
        reopened_store,
        registry,
        managed_root=tmp_path / "managed",
    ) == []

def test_recovery_rejects_replaced_package_directory_without_registry_write(tmp_path: Path):
    store, plan, published = _committed_package_for_registry(tmp_path)
    operation_id = store.read_state()["operations"][0]["operation_id"]
    target = tmp_path / "managed" / "sample.plugin"
    target.rename(tmp_path / "managed" / "displaced.plugin")
    target.mkdir()
    registry = PluginRegistry(tmp_path / "registry.json")

    with pytest.raises(InstallationExecutionError) as error:
        recover_package_install_registry_operation(
            store,
            operation_id,
            registry,
            managed_root=tmp_path / "managed",
        )

    assert error.value.code == "published_package_identity_mismatch"
    assert registry.list_entries() == []
    assert store.read_state()["operations"][0]["commit_marker"] is True

def test_package_install_executor_commits_graph_and_registry_without_new_providers(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    registry = PluginRegistry(tmp_path / "registry.json")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")

    result = execute_package_install_operation(
        store, plan, source, registry, manager, managed_root=managed_root
    )

    assert result["operation_id"] == operation["operation_id"]
    assert result["registry_entry"].plugin_id == "sample.plugin"
    assert result["registry_entry"].plugin_version == "1.0.0"
    assert (managed_root / "sample.plugin").is_dir()
    assert registry.get_entry("sample.plugin") == result["registry_entry"]
    committed = next(
        item for item in store.read_state()["operations"]
        if item["operation_id"] == operation["operation_id"]
    )
    assert committed["phase"] == "committed"
    assert committed["commit_marker"] is True
    assert {step["step_id"]: step["status"] for step in committed["steps"]}[
        "plugin_registry_publication"
    ] == "completed"


def test_package_install_executor_compensates_before_graph_commit(tmp_path: Path, monkeypatch):
    import vramd.plugins.installation_manager_execution as execution

    source = tmp_path / "sample.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    registry = PluginRegistry(tmp_path / "registry.json")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")

    def fail_graph_commit(*args, **kwargs):
        raise InstallationExecutionError("injected_graph_commit_failure", "injected failure")

    monkeypatch.setattr(execution, "commit_package_install_graph_operation", fail_graph_commit)
    with pytest.raises(InstallationExecutionError, match="injected failure"):
        execute_package_install_operation(
            store, plan, source, registry, manager, managed_root=managed_root
        )

    assert not (managed_root / "sample.plugin").exists()
    assert registry.get_entry("sample.plugin") is None
    failed = next(
        item for item in store.read_state()["operations"]
        if item["operation_id"] == operation["operation_id"]
    )
    assert failed["phase"] == "failed"
    assert failed["commit_marker"] is False
    assert all(
        step["status"] == "compensated"
        for step in failed["steps"]
        if step["step_id"].startswith("compensate_")
    )


def make_package_payload_provider_plan(source_digest: str) -> dict:
    plan = make_plan(source_digest)
    body = dict(plan)
    body.pop("plan_digest")
    body["proposed_provider_installations"] = [{
        "installation_id": "prv_test_integration",
        "provider_id": "example.search-integration",
        "provider_version": "1.2.3",
        "kind": "integration",
        "scope": "package",
        "coexistence": "side-by-side",
        "instances": {"cardinality": "single", "sharing": "shared"},
        "location_id": "packages/sample.plugin",
        "provisioning": {"strategy": "package-payload", "lockfile": None},
        "source": dict(body["package_source"]),
        "supplier": {"plugin_id": "sample.plugin", "component_id": "search-integration"},
        "action": "provision",
    }]
    body["proposed_resources"] = []
    body["proposed_consumer_edges"] = [{
        "edge_id": "edg_test_integration",
        "consumer": {"plugin_id": "sample.plugin", "component_id": "search", "instance_id": None},
        "requirement_id": "search-integration",
        "provider_id": "example.search-integration",
        "provider_installation_id": "prv_test_integration",
        "resource_id": None,
        "state": "staged",
        "action": "provision",
    }]
    return {**body, "plan_digest": canonical_json_digest(body)}




def test_recovery_resolves_interrupted_package_payload_verification_intent(tmp_path: Path):
    source = tmp_path / "sample-with-integration.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_package_payload_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")

    staged = stage_package_install_operation(
        store, plan, source, managed_root=managed_root
    )
    published = publish_package_install_operation(store, plan, staged)
    package_directory = published.result.install_dir
    abandon_staged_handle_after_simulated_process_exit(staged)
    store.record_operation_step_intent(
        operation["operation_id"],
        step_id="package_payload_provider_prv_test_integration_verification",
        action="verify_package_payload_provider",
        resource_ids=["prv_test_integration"],
        compensation=None,
    )

    assert recover_precommit_package_install_operation(
        store, operation["operation_id"], manager, managed_root=managed_root
    ) is True
    assert not package_directory.exists()
    recovered = next(
        item for item in store.read_state()["operations"]
        if item["operation_id"] == operation["operation_id"]
    )
    steps = {item["step_id"]: item for item in recovered["steps"]}
    assert steps["package_payload_provider_prv_test_integration_verification"]["status"] == "failed"
    assert recovered["phase"] == "failed"


def test_package_install_executor_commits_package_payload_integration_provider(tmp_path: Path):
    source = tmp_path / "sample-with-integration.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_package_payload_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    registry = PluginRegistry(tmp_path / "registry.json")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")

    result = execute_package_install_operation(
        store, plan, source, registry, manager, managed_root=managed_root
    )

    assert result["operation_id"] == operation["operation_id"]
    assert (managed_root / "sample.plugin").is_dir()
    assert registry.get_entry("sample.plugin") == result["registry_entry"]
    state = store.read_state()
    assert len(state["providers"]) == 1
    provider = state["providers"][0]
    assert provider["installation_id"] == "prv_test_integration"
    assert provider["kind"] == "integration"
    assert provider["provisioning"]["strategy"] == "package-payload"
    assert provider["location_id"] == "packages/sample.plugin"
    assert state["consumers"][0]["provider_installation_id"] == "prv_test_integration"
    committed = next(item for item in state["operations"] if item["operation_id"] == operation["operation_id"])
    steps = {item["step_id"]: item for item in committed["steps"]}
    verification = steps["package_payload_provider_prv_test_integration_verification"]
    assert verification["status"] == "completed"
    assert verification["result"]["component_id"] == "search-integration"
    assert not (tmp_path / "provider-root").exists()


def test_package_install_executor_compensates_package_payload_provider_before_graph_commit(tmp_path: Path, monkeypatch):
    import vramd.plugins.installation_manager_execution as execution

    source = tmp_path / "sample-with-integration.bvrplugin"
    source_digest = make_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_package_payload_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    registry = PluginRegistry(tmp_path / "registry.json")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")

    def fail_graph_commit(*args, **kwargs):
        raise InstallationExecutionError("injected_graph_commit_failure", "injected failure")

    monkeypatch.setattr(execution, "commit_package_install_graph_operation", fail_graph_commit)
    with pytest.raises(InstallationExecutionError, match="injected failure"):
        execute_package_install_operation(
            store, plan, source, registry, manager, managed_root=managed_root
        )

    assert not (managed_root / "sample.plugin").exists()
    assert registry.get_entry("sample.plugin") is None
    failed = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation["operation_id"])
    assert failed["phase"] == "failed"
    assert failed["commit_marker"] is False
    failed_state = store.read_state()
    assert failed_state["providers"] == []
    assert failed_state["consumers"] == []


def test_package_install_executor_stages_and_commits_new_python_provider(tmp_path: Path, monkeypatch):
    import vramd.plugins.installation_manager_execution as execution

    source = tmp_path / "sample-with-provider.bvrplugin"
    make_package(source)
    with zipfile.ZipFile(source, "a", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "providers/runtime.json",
            json.dumps({"lock_version": 1, "source": "https://pypi.org", "artifacts": []}),
        )
    source_digest = hashlib.sha256(source.read_bytes()).hexdigest()
    plan = make_python_provider_plan(source_digest)
    store = InstallationManagerStateStore(tmp_path / "state.json")
    operation = store.create_operation_from_plan(plan)
    registry = PluginRegistry(tmp_path / "registry.json")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")

    monkeypatch.setattr(
        execution,
        "install_provider_wheel_set",
        lambda staged, cache=None: PythonProviderWheelInstallationResult(0, 0, 0),
    )

    def publish(staged, *, provider_version):
        target = manager.environment_path_for(staged.location_id)
        target.parent.mkdir(parents=True, exist_ok=True)
        staged.path.rename(target)
        return PublishedPythonEnvironment(
            provider_installation_id=staged.provider_installation_id,
            operation_id=staged.operation_id,
            location_id=staged.location_id,
            provider_version=provider_version,
            path=target,
            lock_digest="a" * 64,
        )

    monkeypatch.setattr(manager, "publish", publish)

    result = execute_package_install_operation(
        store, plan, source, registry, manager, managed_root=tmp_path / "managed"
    )

    assert result["operation_id"] == operation["operation_id"]
    assert result["registry_entry"].plugin_id == "sample.plugin"
    assert (tmp_path / "managed" / "sample.plugin").is_dir()
    assert manager.environment_path_for("providers/prv_test_runtime").is_dir()
    state = store.read_state()
    committed = next(item for item in state["operations"] if item["operation_id"] == operation["operation_id"])
    assert committed["phase"] == "committed"
    assert committed["commit_marker"] is True
    assert [item["installation_id"] for item in state["providers"]] == ["prv_test_runtime"]
    assert [item["edge_id"] for item in state["consumers"]] == ["edg_test_runtime"]
    assert {step["step_id"]: step["status"] for step in committed["steps"]}[
        "python_provider_prv_test_runtime_publish"
    ] == "completed"




def make_managed_service_package(path: Path) -> str:
    manifest = {
        "manifest_version": 2,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "components": [
            {
                "id": "search",
                "type": "tool",
                "name": "Search",
                "description": "Search",
                "dependencies": [],
                "provides": [],
                "requires": [{
                    "id": "engine",
                    "provider": "example.search-service",
                    "version": ">=1.0.0",
                    "kind": "service",
                    "scopes": ["service-instance"],
                    "selection": "reuse-compatible",
                }],
                "actions": [{
                    "id": "query",
                    "name": "Query",
                    "description": "Run query",
                    "permissions": ["network.search"],
                }],
            },
            {
                "id": "engine",
                "type": "service",
                "name": "Search Engine",
                "description": "Local search engine",
                "dependencies": [],
                "provides": [{
                    "id": "example.search-service",
                    "version": "1.2.3",
                    "kind": "service",
                    "coexistence": "singleton",
                    "scope": "service-instance",
                    "instances": {"cardinality": "single", "sharing": "shared"},
                    "provisioning": {"strategy": "managed-service"},
                }],
                "requires": [],
                "runtime": {"kind": "python", "entrypoint": "service.py", "wheels": []},
            },
        ],
    }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest))
        archive.writestr("service.py", "def main():\\n    return None\\n")
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_managed_service_provider_plan(source_digest: str) -> dict:
    plan = make_plan(source_digest)
    body = dict(plan)
    body.pop("plan_digest")
    body["proposed_provider_installations"] = [{
        "installation_id": "prv_test_service",
        "provider_id": "example.search-service",
        "provider_version": "1.2.3",
        "kind": "service",
        "scope": "service-instance",
        "coexistence": "singleton",
        "instances": {"cardinality": "single", "sharing": "shared"},
        "location_id": "services/prv_test_service",
        "provisioning": {"strategy": "managed-service", "lockfile": None},
        "source": dict(body["package_source"]),
        "supplier": {"plugin_id": "sample.plugin", "component_id": "engine"},
        "action": "provision",
    }]
    body["proposed_resources"] = [{
        "resource_id": "res_test_service",
        "provider_installation_id": "prv_test_service",
        "kind": "service-instance",
        "location_id": "services/prv_test_service",
        "data_location_id": "service-data/prv_test_service",
        "config_location_id": "service-config/prv_test_service",
        "retention_policy": "retain",
        "action": "create",
    }]
    body["proposed_consumer_edges"] = [{
        "edge_id": "edg_test_service",
        "consumer": {"plugin_id": "sample.plugin", "component_id": "search", "instance_id": None},
        "requirement_id": "engine",
        "provider_id": "example.search-service",
        "provider_installation_id": "prv_test_service",
        "resource_id": "res_test_service",
        "state": "staged",
        "action": "provision",
    }]
    return {**body, "plan_digest": canonical_json_digest(body)}


def test_package_install_executor_commits_managed_service_provider_and_instance_resource(tmp_path: Path):
    source = tmp_path / "sample-with-service.bvrplugin"
    source_digest = make_managed_service_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_managed_service_provider_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    registry = PluginRegistry(tmp_path / "registry.json")
    manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")

    result = execute_package_install_operation(
        store, plan, source, registry, manager, managed_root=managed_root
    )

    assert result["operation_id"] == operation["operation_id"]
    assert result["registry_entry"].plugin_id == "sample.plugin"
    assert (managed_root / "sample.plugin").is_dir()
    state = store.read_state()
    assert len(state["providers"]) == 1
    provider = state["providers"][0]
    assert provider["installation_id"] == "prv_test_service"
    assert provider["kind"] == "service"
    assert provider["provisioning"]["strategy"] == "managed-service"
    assert provider["location_id"] == "services/prv_test_service"
    assert state["consumers"][0]["provider_installation_id"] == "prv_test_service"
    assert state["consumers"][0]["resource_id"] == "res_test_service"
    assert state["resources"] == [{
        "resource_id": "res_test_service",
        "kind": "service-instance",
        "provider_installation_id": "prv_test_service",
        "location_id": "services/prv_test_service",
        "data_location_id": "service-data/prv_test_service",
        "config_location_id": "service-config/prv_test_service",
        "retention_policy": "retain",
        "cleanup_state": "none",
        "created_at": state["resources"][0]["created_at"],
        "updated_at": state["resources"][0]["updated_at"],
    }]
    committed = next(item for item in state["operations"] if item["operation_id"] == operation["operation_id"])
    steps = {item["step_id"]: item for item in committed["steps"]}
    verification = steps["package_payload_provider_prv_test_service_verification"]
    assert verification["status"] == "completed"
    assert verification["result"]["component_id"] == "engine"


def make_managed_service_archive_package(path: Path) -> str:
    make_managed_service_package(path)
    archive_pin = {
        "url": "https://example.invalid/searxng.tar.gz",
        "sha256": "a" * 64,
        "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
        "strip_prefix": "searxng-d370bd309721f54f4548c93c13fc2161153c4634",
    }
    temporary = path.with_suffix(".rewritten")
    with zipfile.ZipFile(path, "r") as source, zipfile.ZipFile(temporary, "w", compression=zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            payload = source.read(item.filename)
            if item.filename == "manifest.json":
                manifest = json.loads(payload)
                manifest["components"][1]["provides"][0]["provisioning"] = {
                    "strategy": "managed-service-archive", "archive": archive_pin,
                }
                payload = json.dumps(manifest).encode()
            target.writestr(item, payload)
    temporary.replace(path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_managed_service_archive_plan(source_digest: str) -> dict:
    plan = make_managed_service_provider_plan(source_digest)
    body = dict(plan)
    body.pop("plan_digest")
    body["proposed_provider_installations"][0]["provisioning"] = {
        "strategy": "managed-service-archive",
        "archive": {
            "url": "https://example.invalid/searxng.tar.gz",
            "sha256": "a" * 64,
            "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
            "strip_prefix": "searxng-d370bd309721f54f4548c93c13fc2161153c4634",
        },
    }
    return {**body, "plan_digest": canonical_json_digest(body)}


def test_removed_archive_service_provider_cleanup_checks_record_and_is_idempotent(tmp_path: Path, monkeypatch):
    from vramd.plugins.service_archive_download import MaterializedServiceArchive
    from vramd.plugins.service_archive_environment import ServiceArchiveEnvironmentManager
    import vramd.plugins.service_archive_environment as archive_environment

    manager = ServiceArchiveEnvironmentManager(tmp_path / "service-source-root")
    archive = {
        "url": "https://example.invalid/service.tar.gz",
        "sha256": "a" * 64,
        "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
        "strip_prefix": "service-source",
    }

    def materialize(url, sha256, strip_prefix, destination, *, on_destination_created=None):
        destination.mkdir(parents=True)
        info = destination.lstat()
        identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        if on_destination_created is not None:
            on_destination_created(destination, identity)
        (destination / "README.md").write_text("managed source", encoding="utf-8")
        return MaterializedServiceArchive(destination, sha256, 64)

    monkeypatch.setattr(archive_environment, "materialize_service_archive", materialize)
    staged = manager.stage(
        provider_installation_id="prv_old_service",
        provider_id="example.search-service",
        provider_version="1.2.3",
        operation_id="op_" + "a" * 20,
        location_id="services/prv_old_service",
        archive=archive,
    )
    published = manager.publish(staged)
    record = {
        "installation_id": "prv_old_service",
        "provider_id": "example.search-service",
        "provider_version": "1.2.3",
        "kind": "service",
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "location_id": "services/prv_old_service",
        "provisioning": {"strategy": "managed-service-archive", "archive": archive},
    }

    assert published.path.is_dir()
    assert manager.remove_published_provider_record(record) is True
    assert not published.path.exists()
    assert manager.remove_published_provider_record(record) is False


def test_removed_archive_service_provider_cleanup_refuses_mismatched_record(tmp_path: Path, monkeypatch):
    from vramd.plugins.service_archive_download import MaterializedServiceArchive
    from vramd.plugins.service_archive_environment import ServiceArchiveEnvironmentManager
    import vramd.plugins.service_archive_environment as archive_environment

    manager = ServiceArchiveEnvironmentManager(tmp_path / "service-source-root")
    archive = {
        "url": "https://example.invalid/service.tar.gz",
        "sha256": "a" * 64,
        "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
        "strip_prefix": "service-source",
    }

    def materialize(url, sha256, strip_prefix, destination, *, on_destination_created=None):
        destination.mkdir(parents=True)
        info = destination.lstat()
        identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        if on_destination_created is not None:
            on_destination_created(destination, identity)
        return MaterializedServiceArchive(destination, sha256, 64)

    monkeypatch.setattr(archive_environment, "materialize_service_archive", materialize)
    staged = manager.stage(
        provider_installation_id="prv_old_service",
        provider_id="example.search-service",
        provider_version="1.2.3",
        operation_id="op_" + "a" * 20,
        location_id="services/prv_old_service",
        archive=archive,
    )
    published = manager.publish(staged)
    record = {
        "installation_id": "prv_old_service",
        "provider_id": "example.other-service",
        "provider_version": "1.2.3",
        "kind": "service",
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "location_id": "services/prv_old_service",
        "provisioning": {"strategy": "managed-service-archive", "archive": archive},
    }

    with pytest.raises(Exception):
        manager.remove_published_provider_record(record)
    assert published.path.is_dir()


def test_package_install_executor_stages_and_publishes_managed_service_archive(tmp_path: Path, monkeypatch):
    from vramd.plugins.service_archive_download import MaterializedServiceArchive
    from vramd.plugins.service_archive_environment import ServiceArchiveEnvironmentManager
    import vramd.plugins.service_archive_environment as archive_environment

    source = tmp_path / "sample-with-archive-service.bvrplugin"
    source_digest = make_managed_service_archive_package(source)
    managed_root = tmp_path / "managed"
    store = InstallationManagerStateStore(tmp_path / "state.json")
    plan = make_managed_service_archive_plan(source_digest)
    operation = store.create_operation_from_plan(plan)
    registry = PluginRegistry(tmp_path / "registry.json")
    python_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")
    archive_manager = ServiceArchiveEnvironmentManager(tmp_path / "service-source-root")

    def materialize(url, sha256, strip_prefix, destination, *, on_destination_created=None):
        destination.mkdir()
        info = destination.lstat()
        identity = (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode))
        if on_destination_created is not None:
            on_destination_created(destination, identity)
        (destination / "README.md").write_text("installed source", encoding="utf-8")
        return MaterializedServiceArchive(destination, sha256, 123)

    monkeypatch.setattr(archive_environment, "materialize_service_archive", materialize)
    result = execute_package_install_operation(
        store, plan, source, registry, python_manager,
        managed_root=managed_root, service_archive_manager=archive_manager,
    )

    assert result["operation_id"] == operation["operation_id"]
    published = archive_manager.root / "providers" / "services" / "prv_test_service"
    assert (published / "README.md").read_text(encoding="utf-8") == "installed source"
    state = store.read_state()
    assert state["providers"][0]["provisioning"]["strategy"] == "managed-service-archive"
    journal = next(item for item in state["operations"] if item["operation_id"] == operation["operation_id"])
    steps = {item["step_id"]: item for item in journal["steps"]}
    assert steps["service_provider_prv_test_service_staging"]["status"] == "completed"
    assert steps["service_provider_prv_test_service_archive"]["result"]["sha256"] == "a" * 64
    assert steps["service_provider_prv_test_service_publish"]["status"] == "completed"
    assert journal["phase"] == "committed"


def test_generated_service_file_staging_publish_and_rollback_are_operation_owned(tmp_path: Path, monkeypatch):
    from vramd.plugins.service_archive_download import MaterializedServiceArchive
    from vramd.plugins.service_archive_environment import ServiceArchiveEnvironmentManager
    import vramd.plugins.service_archive_environment as archive_environment

    manager = ServiceArchiveEnvironmentManager(tmp_path / "service-source-root")
    archive = {
        "url": "https://example.invalid/service.tar.gz",
        "sha256": "a" * 64,
        "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
        "strip_prefix": "service-source",
    }

    def materialize(url, sha256, strip_prefix, destination, *, on_destination_created=None):
        destination.mkdir(parents=True)
        info = destination.lstat()
        if on_destination_created is not None:
            on_destination_created(destination, (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)))
        return MaterializedServiceArchive(destination, sha256, 64)

    monkeypatch.setattr(archive_environment, "materialize_service_archive", materialize)
    staged_archive = manager.stage(
        provider_installation_id="prv_shared_service",
        provider_id="example.search-service",
        provider_version="1.2.3",
        operation_id="op_" + "b" * 20,
        location_id="services/prv_shared_service",
        archive=archive,
    )
    manager.publish(staged_archive)
    provider = {
        "installation_id": "prv_shared_service",
        "provider_id": "example.search-service",
        "provider_version": "1.2.3",
        "kind": "service",
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "location_id": "services/prv_shared_service",
        "provisioning": {"strategy": "managed-service-archive", "archive": archive},
    }
    content = '{"enabled":true}'
    declaration = {"path": "config/generated.json", "content": content, "sha256": hashlib.sha256(content.encode()).hexdigest()}

    staged = manager.stage_generated_file(
        provider, operation_id="op_" + "c" * 20, index=0, declaration=declaration,
    )
    assert staged["staging_path"]
    assert not (manager.root / "providers/services/prv_shared_service/config/generated.json").exists()
    published = manager.publish_staged_generated_file(provider, staged)
    target = manager.root / "providers/services/prv_shared_service/config/generated.json"
    assert published["created"] is True
    assert target.read_text(encoding="utf-8") == content

    assert manager.rollback_staged_generated_file(provider, "op_" + "c" * 20, 0, staged) is True
    assert not target.exists()
    assert not (manager.root / staged["staging_path"]).exists()


def test_generated_service_file_existing_identical_is_not_removed_on_rollback(tmp_path: Path, monkeypatch):
    from vramd.plugins.service_archive_download import MaterializedServiceArchive
    from vramd.plugins.service_archive_environment import ServiceArchiveEnvironmentManager
    import vramd.plugins.service_archive_environment as archive_environment

    manager = ServiceArchiveEnvironmentManager(tmp_path / "service-source-root")
    archive = {
        "url": "https://example.invalid/service.tar.gz",
        "sha256": "a" * 64,
        "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
        "strip_prefix": "service-source",
    }

    def materialize(url, sha256, strip_prefix, destination, *, on_destination_created=None):
        destination.mkdir(parents=True)
        info = destination.lstat()
        if on_destination_created is not None:
            on_destination_created(destination, (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)))
        return MaterializedServiceArchive(destination, sha256, 64)

    monkeypatch.setattr(archive_environment, "materialize_service_archive", materialize)
    archive_stage = manager.stage(
        provider_installation_id="prv_shared_service",
        provider_id="example.search-service",
        provider_version="1.2.3",
        operation_id="op_" + "d" * 20,
        location_id="services/prv_shared_service",
        archive=archive,
    )
    manager.publish(archive_stage)
    provider = {
        "installation_id": "prv_shared_service",
        "provider_id": "example.search-service",
        "provider_version": "1.2.3",
        "kind": "service",
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "location_id": "services/prv_shared_service",
        "provisioning": {"strategy": "managed-service-archive", "archive": archive},
    }
    content = "existing generated config"
    target = manager.root / "providers/services/prv_shared_service/config/generated.txt"
    target.parent.mkdir()
    target.write_text(content, encoding="utf-8")
    before = target.stat().st_ino
    declaration = {"path": "config/generated.txt", "content": content, "sha256": hashlib.sha256(content.encode()).hexdigest()}

    staged = manager.stage_generated_file(
        provider, operation_id="op_" + "e" * 20, index=0, declaration=declaration,
    )
    assert staged["created"] is False
    published = manager.publish_staged_generated_file(provider, staged)
    assert published["created"] is False
    assert manager.rollback_staged_generated_file(provider, "op_" + "e" * 20, 0, staged) is False
    assert target.read_text(encoding="utf-8") == content
    assert target.stat().st_ino == before


def test_generated_service_file_conflict_does_not_overwrite_existing_content(tmp_path: Path, monkeypatch):
    from vramd.plugins.service_archive_download import MaterializedServiceArchive
    from vramd.plugins.service_archive_environment import ServiceArchiveEnvironmentManager, ServiceArchiveEnvironmentError
    import vramd.plugins.service_archive_environment as archive_environment

    manager = ServiceArchiveEnvironmentManager(tmp_path / "service-source-root")
    archive = {
        "url": "https://example.invalid/service.tar.gz",
        "sha256": "a" * 64,
        "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
        "strip_prefix": "service-source",
    }

    def materialize(url, sha256, strip_prefix, destination, *, on_destination_created=None):
        destination.mkdir(parents=True)
        info = destination.lstat()
        if on_destination_created is not None:
            on_destination_created(destination, (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)))
        return MaterializedServiceArchive(destination, sha256, 64)

    monkeypatch.setattr(archive_environment, "materialize_service_archive", materialize)
    archive_stage = manager.stage(
        provider_installation_id="prv_shared_service",
        provider_id="example.search-service",
        provider_version="1.2.3",
        operation_id="op_" + "f" * 20,
        location_id="services/prv_shared_service",
        archive=archive,
    )
    manager.publish(archive_stage)
    provider = {
        "installation_id": "prv_shared_service",
        "provider_id": "example.search-service",
        "provider_version": "1.2.3",
        "kind": "service",
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "location_id": "services/prv_shared_service",
        "provisioning": {"strategy": "managed-service-archive", "archive": archive},
    }
    target = manager.root / "providers/services/prv_shared_service/config/generated.txt"
    target.parent.mkdir()
    target.write_text("user change", encoding="utf-8")
    declaration = {"path": "config/generated.txt", "content": "new default", "sha256": hashlib.sha256(b"new default").hexdigest()}

    with pytest.raises(ServiceArchiveEnvironmentError):
        manager.stage_generated_file(
            provider, operation_id="op_" + "1" * 20, index=0, declaration=declaration,
        )
    assert target.read_text(encoding="utf-8") == "user change"


def test_generated_service_file_journal_recovers_publication_before_result(tmp_path: Path, monkeypatch):
    from vramd.plugins.service_archive_download import MaterializedServiceArchive
    from vramd.plugins.service_archive_environment import ServiceArchiveEnvironmentManager
    from vramd.plugins.installation_manager_execution import (
        reconcile_update_generated_service_files_operation,
        compensate_update_generated_service_files_operation,
    )
    import vramd.plugins.service_archive_environment as archive_environment
    import vramd.plugins.installation_manager_execution as execution

    archive_manager = ServiceArchiveEnvironmentManager(tmp_path / "service-source-root")
    archive = {
        "url": "https://example.invalid/service.tar.gz",
        "sha256": "a" * 64,
        "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
        "strip_prefix": "service-source",
    }

    def materialize(url, sha256, strip_prefix, destination, *, on_destination_created=None):
        destination.mkdir(parents=True)
        info = destination.lstat()
        if on_destination_created is not None:
            on_destination_created(destination, (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)))
        return MaterializedServiceArchive(destination, sha256, 64)

    monkeypatch.setattr(archive_environment, "materialize_service_archive", materialize)
    archive_stage = archive_manager.stage(
        provider_installation_id="prv_shared_service",
        provider_id="example.search-service",
        provider_version="1.2.3",
        operation_id="op_" + "a" * 20,
        location_id="services/prv_shared_service",
        archive=archive,
    )
    archive_manager.publish(archive_stage)
    provider = {
        "installation_id": "prv_shared_service",
        "provider_id": "example.search-service",
        "provider_version": "1.2.3",
        "kind": "service",
        "scope": "service-instance",
        "coexistence": "side-by-side",
        "instances": {"cardinality": "single", "sharing": "shared"},
        "provisioning": {"strategy": "managed-service-archive", "archive": archive},
        "location_id": "services/prv_shared_service",
        "source": {
            "source_type": "package-payload",
            "canonical_source": None,
            "artifact": "sample.plugin-1.0.0.bvrplugin",
            "sha256": "b" * 64,
            "lock_reference": None,
        },
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "created_at": "2026-12-19T00:00:00+00:00",
        "updated_at": "2026-12-19T00:00:00+00:00",
    }
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.put_provider(provider)
    content = '{"enabled":true}'
    declaration = {"path": "config/generated.json", "content": content, "sha256": hashlib.sha256(content.encode()).hexdigest()}
    body = {
        "plan_version": 1,
        "operation_type": "update",
        "package": {"plugin_id": "sample.plugin", "version": "2.0.0"},
        "remove_consumer_edge_ids": [],
        "remove_provider_installation_ids": [],
        "remove_resource_ids": [],
        "detach_resource_ids": [],
        "remove_user_intent_resource_ids": [],
        "generated_service_file_reconciliations": [{
            "provider_installation_id": "prv_shared_service",
            "provider_record_digest": canonical_json_digest(provider),
            "generated_files": [declaration],
        }],
        "executable": True,
    }
    plan = {**body, "plan_digest": canonical_json_digest(body)}
    operation = store.create_operation_from_plan(plan)
    store.transition_operation(operation["operation_id"], "applying")

    real_publish = archive_manager.publish_staged_generated_file

    def publish_then_crash(provider_record, staged_record):
        real_publish(provider_record, staged_record)
        raise RuntimeError("simulated process loss after hard-link publication")

    monkeypatch.setattr(archive_manager, "publish_staged_generated_file", publish_then_crash)
    monkeypatch.setattr(execution, "ServiceArchiveEnvironmentManager", lambda: archive_manager)
    with pytest.raises(RuntimeError, match="simulated process loss"):
        reconcile_update_generated_service_files_operation(store, operation["operation_id"], archive_manager)

    target = archive_manager.root / "providers/services/prv_shared_service/config/generated.json"
    assert target.read_text(encoding="utf-8") == content
    journal = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation["operation_id"])
    prefix = execution._generated_service_step_prefix("prv_shared_service")
    steps = {item["step_id"]: item for item in journal["steps"]}
    assert steps[f"{prefix}_0_publish"]["status"] == "intent"

    compensated = compensate_update_generated_service_files_operation(
        store, operation["operation_id"], archive_manager,
    )
    assert compensated == ["prv_shared_service:0"]
    assert not target.exists()
    journal = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation["operation_id"])
    steps = {item["step_id"]: item for item in journal["steps"]}
    assert steps[f"{prefix}_0_publish"]["status"] == "compensated"
    assert steps[f"{prefix}_0_compensation"]["status"] == "compensated"


def test_committed_update_publishes_retained_service_provisioning_metadata(tmp_path: Path):
    from vramd.plugins.installation_manager_execution import publish_update_generated_service_provider_records_operation

    archive = {
        "url": "https://example.invalid/service.tar.gz",
        "sha256": "a" * 64,
        "revision": "d370bd309721f54f4548c93c13fc2161153c4634",
        "strip_prefix": "service-source",
        "generated_files": [{
            "path": "config/generated.json",
            "content": '{"enabled":true}',
            "sha256": hashlib.sha256(b'{"enabled":true}').hexdigest(),
        }],
    }
    provider = {
        "installation_id": "prv_shared_service",
        "provider_id": "example.search-service",
        "provider_version": "1.2.3",
        "kind": "service",
        "scope": "service-instance",
        "coexistence": "side-by-side",
        "instances": {"cardinality": "single", "sharing": "shared"},
        "provisioning": {"strategy": "managed-service-archive", "archive": {key: value for key, value in archive.items() if key != "generated_files"}},
        "location_id": "services/prv_shared_service",
        "source": {
            "source_type": "package-payload",
            "canonical_source": None,
            "artifact": "sample.plugin-1.0.0.bvrplugin",
            "sha256": "b" * 64,
            "lock_reference": None,
        },
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "created_at": "2026-12-19T00:00:00+00:00",
        "updated_at": "2026-12-19T00:00:00+00:00",
    }
    desired_provisioning = {"strategy": "managed-service-archive", "archive": archive}
    store = InstallationManagerStateStore(tmp_path / "state.json")
    store.put_provider(provider)
    reconciliation = {
        "provider_installation_id": provider["installation_id"],
        "provider_record_digest": canonical_json_digest(provider),
        "provisioning": desired_provisioning,
        "generated_files": archive["generated_files"],
    }
    body = {
        "plan_version": 1,
        "operation_type": "update",
        "package": {"plugin_id": "sample.plugin", "version": "2.0.0"},
        "remove_consumer_edge_ids": [],
        "remove_provider_installation_ids": [],
        "remove_resource_ids": [],
        "detach_resource_ids": [],
        "remove_user_intent_resource_ids": [],
        "generated_service_file_reconciliations": [reconciliation],
        "executable": True,
    }
    plan = {**body, "plan_digest": canonical_json_digest(body)}
    operation = store.create_operation_from_plan(plan)
    store.transition_operation(operation["operation_id"], "applying")
    assert store.read_state()["providers"][0]["provisioning"] == provider["provisioning"]
    snapshot = store.read_state()
    store.commit_update_operation(
        operation["operation_id"],
        remove_consumer_edge_ids=[],
        expected_graph_digest=manager_graph_snapshot_digest(snapshot),
        commit_step={
            "step_id": "manager_graph_commit", "action": "commit_updated_manager_dependency_graph",
            "resource_ids": [], "status": "completed", "result": {}, "compensation": None,
        },
    )

    assert publish_update_generated_service_provider_records_operation(store, operation["operation_id"]) == ["prv_shared_service"]
    updated = store.read_state()["providers"][0]
    assert updated["provisioning"] == desired_provisioning
    journal = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation["operation_id"])
    prefix = __import__("vramd.plugins.installation_manager_execution", fromlist=["_generated_service_step_prefix"])._generated_service_step_prefix("prv_shared_service")
    step = next(item for item in journal["steps"] if item["step_id"] == f"{prefix}_provider_record")
    assert step["status"] == "completed"
    assert step["result"]["provider_record_digest"] == canonical_json_digest(updated)

def test_package_update_executor_commits_replacement_and_registry(tmp_path: Path):
    source = tmp_path / "replacement.bvrplugin"
    manifest = json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "2.0.0"},
        "components": [{
            "id": "search", "type": "tool", "name": "Search", "description": "Search",
            "dependencies": [], "actions": [{
                "id": "query", "name": "Query", "description": "Query",
                "permissions": ["network.search"],
            }],
        }],
    }).encode()
    source_digest = make_package(source, manifest=manifest)
    replacement = make_plan(source_digest)
    replacement_body = dict(replacement)
    replacement_body.pop("plan_digest")
    replacement_body["package"]["version"] = "2.0.0"
    replacement = {**replacement_body, "plan_digest": canonical_json_digest(replacement_body)}
    removal = {
        "operation_type": "remove",
        "target": {"plugin_id": "sample.plugin", "component_id": None},
        "executable": True,
        "released_consumer_edges": [],
        "provider_decisions": [],
        "resource_decisions": [],
        "warnings": [],
    }
    plan = build_package_update_preview_plan(
        package_id="sample.plugin",
        state_snapshot={"providers": [], "consumers": [], "resources": [], "user_intents": []},
        removal_plan=removal,
        replacement_install_plan=replacement,
    )
    managed_root = tmp_path / "managed"
    predecessor = managed_root / "sample.plugin"
    predecessor.mkdir(parents=True)
    (predecessor / "installed-marker.txt").write_text("old package", encoding="utf-8")
    store = InstallationManagerStateStore(tmp_path / "state.json")
    operation = store.create_operation_from_plan(plan)
    registry = PluginRegistry(tmp_path / "registry.json")
    registry.register_installation("sample.plugin", "1.0.0", installed_at="2026-01-01T00:00:00+00:00")
    environment_manager = FakePythonProviderEnvironmentManager(tmp_path / "provider-root")

    result = execute_package_update_operation(
        store, plan, source, registry, environment_manager, managed_root=managed_root,
    )

    assert result["operation_id"] == operation["operation_id"]
    assert result["registry_entry"].plugin_version == "2.0.0"
    assert (predecessor / "manifest.json").is_file()
    assert not (predecessor / "installed-marker.txt").exists()
    journal = next(item for item in store.read_state()["operations"] if item["operation_id"] == operation["operation_id"])
    steps = {item["step_id"]: item for item in journal["steps"]}
    assert steps["replacement_predecessor_quarantine"]["status"] == "completed"
    assert steps["replacement_package_directory_publication"]["status"] == "completed"
    assert steps["manager_graph_commit"]["status"] == "completed"
    assert steps["plugin_registry_update"]["status"] == "completed"
    assert steps["replacement_predecessor_finalization"]["status"] == "completed"
    assert journal["commit_marker"] is True

