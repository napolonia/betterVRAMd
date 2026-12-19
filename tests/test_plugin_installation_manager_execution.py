from __future__ import annotations

import hashlib
import json
from pathlib import Path
import zipfile

import pytest

from vramd.plugins.installation import PackageInstallationError, _directory_identity
from vramd.plugins.installation_manager_execution import (
    InstallationExecutionError,
    stage_package_install_operation,
)
from vramd.plugins.installation_manager_plans import build_package_install_preview_plan
from vramd.plugins.installation_manager_state import InstallationManagerStateStore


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
