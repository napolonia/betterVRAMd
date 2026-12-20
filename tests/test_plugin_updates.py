from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
from pathlib import Path
import zipfile

import pytest

from vramd.plugins import PluginRegistry
from vramd.plugins.updates import PluginUpdateError, _compare_versions, update_plugin_package


def _package(path: Path, version: str = "1.1.0", plugin_id: str = "sample.plugin") -> bytes:
    manifest = {
        "manifest_version": 1,
        "plugin": {"id": plugin_id, "name": "Sample", "version": version},
        "components": [{
            "id": "tool", "type": "tool", "name": "Tool",
            "description": "A test tool", "dependencies": [],
            "actions": [{
                "id": "run", "name": "Run", "description": "Run it",
                "permissions": ["network.search"],
            }],
        }],
    }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest).encode())
        archive.writestr("payload.txt", f"version {version}".encode())
    return path.read_bytes()


def _integration_package(path: Path, version: str = "1.1.0") -> bytes:
    dist_info = "sample_dep-1.0.0.dist-info"
    files = {
        "sample_dep/__init__.py": b"VALUE = 42\n",
        f"{dist_info}/METADATA": b"Metadata-Version: 2.1\nName: sample-dep\nVersion: 1.0.0\n\n",
        f"{dist_info}/WHEEL": b"Wheel-Version: 1.0\nGenerator: test\nRoot-Is-Purelib: true\nTag: py3-none-any\n\n",
    }
    record = io.StringIO(newline="")
    writer = csv.writer(record, lineterminator="\n")
    for name, payload in sorted(files.items()):
        digest = base64.urlsafe_b64encode(hashlib.sha256(payload).digest()).decode()
        writer.writerow((name, f"sha256={digest}", str(len(payload))))
    writer.writerow((f"{dist_info}/RECORD", "", ""))
    files[f"{dist_info}/RECORD"] = record.getvalue().encode()
    wheel_output = io.BytesIO()
    with zipfile.ZipFile(wheel_output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in files.items():
            archive.writestr(name, payload)
    wheel = wheel_output.getvalue()
    wheel_path = "wheels/sample_dep-1.0.0-py3-none-any.whl"
    manifest = {
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": version},
        "components": [{
            "id": "search",
            "type": "integration",
            "name": "Search backend",
            "description": "A test Integration",
            "integration_type": "mcp",
            "dependencies": [],
            "runtime": {
                "kind": "python",
                "entrypoint": "src/server.py",
                "wheels": [{"path": wheel_path, "sha256": hashlib.sha256(wheel).hexdigest()}],
            },
        }],
    }
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", json.dumps(manifest).encode())
        archive.writestr("src/server.py", b"print('ready')\n")
        archive.writestr(wheel_path, wheel)
    return path.read_bytes()


def _installed(tmp_path: Path):
    root = tmp_path / "plugins"
    package_dir = root / "sample.plugin"
    package_dir.mkdir(parents=True)
    (package_dir / "manifest.json").write_text("old manifest", encoding="utf-8")
    (package_dir / "payload.txt").write_text("old payload", encoding="utf-8")
    registry = PluginRegistry(tmp_path / "config" / "registry.json")
    original_entry = registry.register_installation("sample.plugin", "1.0.0")
    return root, package_dir, registry, original_entry


def test_update_prepares_integration_wheels_before_package_swap(tmp_path: Path):
    root, package_dir, registry, original_entry = _installed(tmp_path)
    source = tmp_path / "integration-update.bvrplugin"
    _integration_package(source, "1.1.0")

    result = update_plugin_package(source, "sample.plugin", root, registry)

    dependency = package_dir / ".bvrplugin-runtime" / "dependencies" / "sample_dep" / "__init__.py"
    assert result.status == "updated"
    assert dependency.read_bytes() == b"VALUE = 42\n"
    assert registry.get_entry("sample.plugin").plugin_version == "1.1.0"


def test_runtime_preparation_failure_preserves_old_update_and_registry(tmp_path: Path, monkeypatch):
    import vramd.plugins.updates as updates
    from vramd.plugins.runtime_materialization import RuntimeMaterializationError

    root, package_dir, registry, original_entry = _installed(tmp_path)
    source = tmp_path / "integration-update.bvrplugin"
    _integration_package(source, "1.1.0")

    def fail(*_args, **_kwargs):
        raise RuntimeMaterializationError("injected_failure", "injected runtime preparation failure")

    monkeypatch.setattr(updates, "materialize_runtime_wheels", fail)
    with pytest.raises(PluginUpdateError) as caught:
        update_plugin_package(source, "sample.plugin", root, registry)

    assert caught.value.code == "package_runtime_injected_failure"
    assert (package_dir / "payload.txt").read_text(encoding="utf-8") == "old payload"
    assert registry.get_entry("sample.plugin") == original_entry
    assert not list(root.glob(".bvrplugin-staging-*"))
    assert not list(root.glob(".bvrplugin-update-*"))
    assert not (root / ".bvrplugin-install.lock").exists()


def test_update_replaces_package_and_preserves_install_timestamp_and_external_data(tmp_path: Path):
    root, package_dir, registry, original_entry = _installed(tmp_path)
    source = tmp_path / "update.bvrplugin"
    package_bytes = _package(source, "1.1.0")
    config_file = tmp_path / "plugin-config.json"
    credential_marker = tmp_path / "credential-reference.txt"
    config_file.write_text('{"theme":"green"}', encoding="utf-8")
    credential_marker.write_text("bvr1_opaque-reference", encoding="utf-8")

    result = update_plugin_package(source, "sample.plugin", root, registry)

    assert result.status == "updated"
    assert result.plugin_version == "1.1.0"
    assert result.registry_entry.plugin_version == "1.1.0"
    assert result.registry_entry.installed_at == original_entry.installed_at
    assert (package_dir / "payload.txt").read_bytes() == b"version 1.1.0"
    assert (package_dir / "manifest.json").read_bytes() != b"old manifest"
    assert source.read_bytes() == package_bytes
    assert config_file.read_text(encoding="utf-8") == '{"theme":"green"}'
    assert credential_marker.read_text(encoding="utf-8") == "bvr1_opaque-reference"
    assert not list(root.glob(".bvrplugin-update-*"))
    assert not (root / ".bvrplugin-install.lock").exists()


@pytest.mark.parametrize("version", ["1.0.0", "0.9.9", "1.0.0+build.2"])
def test_update_rejects_equal_or_older_version_without_mutation(tmp_path: Path, version: str):
    root, package_dir, registry, original_entry = _installed(tmp_path)
    source = tmp_path / "update.bvrplugin"
    _package(source, version)

    with pytest.raises(PluginUpdateError) as caught:
        update_plugin_package(source, "sample.plugin", root, registry)

    assert caught.value.code == "version_not_newer"
    assert (package_dir / "payload.txt").read_text(encoding="utf-8") == "old payload"
    assert registry.get_entry("sample.plugin") == original_entry


def test_semver_prerelease_and_build_precedence():
    assert _compare_versions("1.0.0", "1.0.0-rc.1") > 0
    assert _compare_versions("1.0.0-rc.2", "1.0.0-rc.1") > 0
    assert _compare_versions("1.0.0-rc.1", "1.0.0-beta.9") > 0
    assert _compare_versions("1.0.0+new", "1.0.0+old") == 0
    assert _compare_versions("1.0.0-1", "1.0.0-alpha") < 0


def test_update_rejects_package_id_mismatch_without_mutation(tmp_path: Path):
    root, package_dir, registry, original_entry = _installed(tmp_path)
    source = tmp_path / "wrong.bvrplugin"
    _package(source, "2.0.0", plugin_id="other.plugin")

    with pytest.raises(PluginUpdateError) as caught:
        update_plugin_package(source, "sample.plugin", root, registry)

    assert caught.value.code == "plugin_id_mismatch"
    assert (package_dir / "payload.txt").read_text(encoding="utf-8") == "old payload"
    assert registry.get_entry("sample.plugin") == original_entry


def test_invalid_package_never_changes_installed_package_or_registry(tmp_path: Path):
    root, package_dir, registry, original_entry = _installed(tmp_path)
    source = tmp_path / "invalid.bvrplugin"
    source.write_bytes(b"not a zip")

    with pytest.raises(PluginUpdateError) as caught:
        update_plugin_package(source, "sample.plugin", root, registry)

    assert caught.value.code == "package_invalid_zip"
    assert (package_dir / "payload.txt").read_text(encoding="utf-8") == "old payload"
    assert registry.get_entry("sample.plugin") == original_entry


def test_materialization_failure_leaves_old_package_and_registry_unchanged(tmp_path: Path, monkeypatch):
    import vramd.plugins.updates as updates
    from vramd.plugins.installation import PackageInstallationError

    root, package_dir, registry, original_entry = _installed(tmp_path)
    source = tmp_path / "update.bvrplugin"
    _package(source)

    def fail(*_args, **_kwargs):
        raise PackageInstallationError("injected_write_failure", "injected materialization failure")

    monkeypatch.setattr(updates, "_materialize", fail)
    with pytest.raises(PluginUpdateError) as caught:
        update_plugin_package(source, "sample.plugin", root, registry)

    assert caught.value.code == "package_injected_write_failure"
    assert (package_dir / "payload.txt").read_text(encoding="utf-8") == "old payload"
    assert registry.get_entry("sample.plugin") == original_entry
    assert not list(root.glob(".bvrplugin-update-*"))


def test_update_uses_shared_package_operation_lock(tmp_path: Path):
    root, package_dir, registry, original_entry = _installed(tmp_path)
    (root / ".bvrplugin-install.lock").write_text("busy", encoding="utf-8")
    source = tmp_path / "update.bvrplugin"
    _package(source)

    with pytest.raises(PluginUpdateError) as caught:
        update_plugin_package(source, "sample.plugin", root, registry)

    assert caught.value.code == "plugin_manager_busy"
    assert (package_dir / "payload.txt").read_text(encoding="utf-8") == "old payload"
    assert registry.get_entry("sample.plugin") == original_entry


def test_registry_failure_restores_old_package_and_registry(tmp_path: Path, monkeypatch):
    root, package_dir, registry, original_entry = _installed(tmp_path)
    source = tmp_path / "update.bvrplugin"
    _package(source)

    def fail(_plugin_id, _version):
        raise RuntimeError("injected registry failure")

    monkeypatch.setattr(registry, "update_installation", fail)
    with pytest.raises(PluginUpdateError) as caught:
        update_plugin_package(source, "sample.plugin", root, registry)

    assert caught.value.code == "registry_update_failed"
    assert (package_dir / "payload.txt").read_text(encoding="utf-8") == "old payload"
    assert registry.get_entry("sample.plugin") == original_entry
    assert not list(root.glob(".bvrplugin-update-*"))
    assert not list(root.glob(".bvrplugin-staging-rollback-*"))


def test_registry_failure_with_replaced_destination_preserves_recovery_quarantine(tmp_path: Path, monkeypatch):
    root, package_dir, registry, original_entry = _installed(tmp_path)
    source = tmp_path / "update.bvrplugin"
    _package(source)

    def fail_after_replacement(_plugin_id, _version):
        package_dir.rename(root / "unexpected-replacement")
        package_dir.mkdir()
        (package_dir / "keep.txt").write_text("do not overwrite", encoding="utf-8")
        raise RuntimeError("injected registry failure")

    monkeypatch.setattr(registry, "update_installation", fail_after_replacement)
    with pytest.raises(PluginUpdateError) as caught:
        update_plugin_package(source, "sample.plugin", root, registry)

    assert caught.value.code == "recovery_required"
    assert caught.value.recovery_path is not None
    assert caught.value.recovery_path.is_dir()
    assert (package_dir / "keep.txt").read_text(encoding="utf-8") == "do not overwrite"
    assert registry.get_entry("sample.plugin") == original_entry


def test_post_commit_quarantine_cleanup_failure_reports_success_pending(tmp_path: Path, monkeypatch):
    import vramd.plugins.updates as updates

    root, package_dir, registry, _ = _installed(tmp_path)
    source = tmp_path / "update.bvrplugin"
    _package(source)

    def fail_cleanup(_path):
        raise OSError("injected cleanup failure")

    monkeypatch.setattr(updates.shutil, "rmtree", fail_cleanup)
    result = update_plugin_package(source, "sample.plugin", root, registry)

    assert result.status == "updated_cleanup_pending"
    assert result.cleanup_path is not None and result.cleanup_path.is_dir()
    assert (package_dir / "payload.txt").read_text(encoding="utf-8") == "version 1.1.0"
    assert registry.get_entry("sample.plugin").plugin_version == "1.1.0"


def test_update_refuses_symlinked_package_tree(tmp_path: Path):
    root, package_dir, registry, original_entry = _installed(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("keep", encoding="utf-8")
    link = package_dir / "external"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")
    source = tmp_path / "update.bvrplugin"
    _package(source)

    with pytest.raises(PluginUpdateError) as caught:
        update_plugin_package(source, "sample.plugin", root, registry)

    assert caught.value.code == "unsafe_installation"
    assert link.is_symlink()
    assert outside.read_text(encoding="utf-8") == "keep"
    assert registry.get_entry("sample.plugin") == original_entry



def test_package_update_reconciles_generated_files_in_managed_service_source(tmp_path: Path, monkeypatch):
    import vramd.plugins.service_archive_environment as archive_environment
    from vramd.plugins.installation_manager_state import InstallationManagerStateStore
    from vramd.plugins.service_archive_download import MaterializedServiceArchive
    from vramd.plugins.service_archive_environment import ServiceArchiveEnvironmentManager
    from vramd.plugins.updates import _reconcile_updated_service_archives

    archive_pin = {
        "url": "https://example.com/searxng.tar.gz",
        "sha256": "a" * 64,
        "revision": "abcdef1234567",
        "strip_prefix": "searxng",
    }
    content = 'VERSION_STRING = "2026.12.18"\n'
    generated = {
        "path": "searx/version_frozen.py",
        "content": content,
        "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
    }

    def fake_materialize(url, digest, prefix, destination, *, on_destination_created):
        destination.mkdir(parents=True)
        info = destination.lstat()
        on_destination_created(destination, (info.st_dev, info.st_ino, info.st_mode & 0o170000))
        return MaterializedServiceArchive(destination, digest, 1)

    monkeypatch.setattr(archive_environment, "materialize_service_archive", fake_materialize)
    archive_manager = ServiceArchiveEnvironmentManager(tmp_path / "sources")
    staged = archive_manager.stage(
        provider_installation_id="prv_123",
        provider_id="org.bettervramd.web-search.engine",
        provider_version="1.0.0",
        operation_id="op_123",
        location_id="providers/prv_123",
        archive=archive_pin,
    )
    published = archive_manager.publish(staged)

    provider_record = {
        "installation_id": "prv_123",
        "provider_id": "org.bettervramd.web-search.engine",
        "provider_version": "1.0.0",
        "kind": "service",
        "scope": "service-instance",
        "coexistence": "side-by-side",
        "instances": {"cardinality": "multiple", "sharing": "shared"},
        "provisioning": {"strategy": "managed-service-archive", "archive": archive_pin},
        "location_id": "providers/prv_123",
        "source": {
            "source_type": "source-archive",
            "canonical_source": archive_pin["url"],
            "artifact": "searxng.tar.gz",
            "sha256": archive_pin["sha256"],
            "lock_reference": None,
        },
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "created_at": "2026-12-19T00:00:00+00:00",
        "updated_at": "2026-12-19T00:00:00+00:00",
    }
    updated_archive = {**archive_pin, "generated_files": [generated]}
    stale_record = {
        **provider_record,
        "installation_id": "prv_stale",
        "location_id": "packages/web.search",
        "provisioning": {"strategy": "managed-service-archive", "archive": updated_archive},
    }
    store = InstallationManagerStateStore(tmp_path / "manager-state.json")
    store.replace_state({
        "schema_version": 1,
        "providers": [stale_record, provider_record],
        "consumers": [],
        "resources": [],
        "user_intents": [],
        "operations": [],
    })

    manifest = {"components": [{
        "provides": [{
            "id": provider_record["provider_id"],
            "version": "1.0.0",
            "kind": "service",
            "scope": "service-instance",
            "provisioning": {
                "strategy": "managed-service-archive",
                "archive": updated_archive,
            },
        }],
    }]}

    _reconcile_updated_service_archives(manifest, store=store, archive_manager=archive_manager)

    generated_path = published.path / "searx" / "version_frozen.py"
    assert generated_path.read_text(encoding="utf-8") == content
    saved_records = store.read_state()["providers"]
    saved_by_id = {record["installation_id"]: record for record in saved_records}
    assert saved_by_id["prv_123"]["provisioning"]["archive"]["generated_files"] == [generated]
    # The obsolete duplicate record is left untouched; only the published,
    # ownership-verified Service installation is reconciled.
    assert saved_by_id["prv_stale"]["location_id"] == "packages/web.search"
    assert saved_by_id["prv_stale"]["provisioning"]["archive"]["generated_files"] == [generated]
