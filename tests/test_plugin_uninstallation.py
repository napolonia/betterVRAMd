from __future__ import annotations

import json
from pathlib import Path
import zipfile
from types import SimpleNamespace

import pytest

from vramd.plugins import PluginRegistry
from vramd.plugins.uninstallation import PluginUninstallError, uninstall_plugin


def _manifest(*, valid: bool = True) -> bytes:
    if not valid:
        return b'{"not":"a plugin manifest"}'
    return json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "components": [{
            "id": "search", "type": "tool", "name": "Search",
            "description": "Search the web", "dependencies": [],
            "actions": [{
                "id": "query", "name": "Search query",
                "description": "Run a search", "permissions": ["network.search"],
            }],
        }],
    }).encode("utf-8")


def _registered_package(tmp_path: Path, *, valid_manifest: bool = True):
    root = tmp_path / "plugins"
    package = root / "sample.plugin"
    (package / "nested").mkdir(parents=True)
    (package / "manifest.json").write_bytes(_manifest(valid=valid_manifest))
    (package / "nested" / "payload.txt").write_text("plugin payload", encoding="utf-8")
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    registry.register_installation("sample.plugin", "1.0.0")
    return root, package, registry


def test_uninstall_removes_package_and_registry_but_not_source_or_neighbor(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path)
    source = tmp_path / "sample.bvrplugin"
    source.write_bytes(b"original package source")
    neighbor = root / "another.plugin"
    neighbor.mkdir()
    marker = neighbor / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    result = uninstall_plugin("sample.plugin", root, registry)

    assert result.status == "removed"
    assert not package.exists()
    assert registry.get_entry("sample.plugin") is None
    assert source.read_bytes() == b"original package source"
    assert marker.read_text(encoding="utf-8") == "keep"
    assert not [item for item in root.iterdir() if item.name.startswith(".bvrplugin-uninstall-")]


def test_uninstall_removes_stale_registry_entry_when_payload_is_missing(tmp_path: Path):
    root = tmp_path / "plugins"
    root.mkdir()
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    registry.register_installation("sample.plugin", "1.0.0")

    result = uninstall_plugin("sample.plugin", root, registry)

    assert result.status == "removed_missing"
    assert registry.get_entry("sample.plugin") is None


def test_uninstall_removes_registry_entry_when_managed_root_is_missing(tmp_path: Path):
    root = tmp_path / "missing-plugins"
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    registry.register_installation("sample.plugin", "1.0.0")

    result = uninstall_plugin("sample.plugin", root, registry)

    assert result.status == "removed_missing"
    assert registry.get_entry("sample.plugin") is None


def test_uninstall_allows_registered_directory_with_invalid_manifest(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path, valid_manifest=False)

    result = uninstall_plugin("sample.plugin", root, registry)

    assert result.status == "removed"
    assert not package.exists()
    assert registry.get_entry("sample.plugin") is None


def test_uninstall_rejects_nested_symlink_without_mutating_package_or_registry(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path)
    outside = tmp_path / "outside.txt"
    outside.write_text("outside", encoding="utf-8")
    link = package / "nested" / "external"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")
    with pytest.raises(PluginUninstallError) as caught:
        uninstall_plugin("sample.plugin", root, registry)

    assert caught.value.code == "unsafe_package_entry"
    assert link.is_symlink()
    assert outside.read_text(encoding="utf-8") == "outside"
    assert registry.get_entry("sample.plugin") is not None


def test_uninstall_rejects_symlinked_managed_root(tmp_path: Path):
    real_root, package, registry = _registered_package(tmp_path)
    linked_root = tmp_path / "linked-plugins"
    try:
        linked_root.symlink_to(real_root, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks are unavailable")

    with pytest.raises(PluginUninstallError) as caught:
        uninstall_plugin("sample.plugin", linked_root, registry)

    assert caught.value.code == "unsafe_managed_root"
    assert package.exists()
    assert registry.get_entry("sample.plugin") is not None


def test_registry_failure_restores_quarantined_package(tmp_path: Path, monkeypatch):
    root, package, registry = _registered_package(tmp_path)

    def fail(_plugin_id):
        raise RuntimeError("injected registry failure")

    monkeypatch.setattr(registry, "unregister_installation", fail)
    with pytest.raises(PluginUninstallError) as caught:
        uninstall_plugin("sample.plugin", root, registry)

    assert caught.value.code == "registry_update_failed"
    assert package.is_dir()
    assert (package / "nested" / "payload.txt").read_text(encoding="utf-8") == "plugin payload"
    assert registry.get_entry("sample.plugin") is not None


def test_registry_failure_never_overwrites_replacement_path(tmp_path: Path, monkeypatch):
    root, package, registry = _registered_package(tmp_path)

    def replace_then_fail(_plugin_id):
        package.mkdir()
        (package / "replacement.txt").write_text("do not remove", encoding="utf-8")
        raise RuntimeError("injected registry failure")

    monkeypatch.setattr(registry, "unregister_installation", replace_then_fail)
    with pytest.raises(PluginUninstallError) as caught:
        uninstall_plugin("sample.plugin", root, registry)

    assert caught.value.code == "recovery_required"
    assert (package / "replacement.txt").read_text(encoding="utf-8") == "do not remove"
    assert caught.value.recovery_path is not None
    assert caught.value.recovery_path.is_dir()
    assert registry.get_entry("sample.plugin") is not None


def test_post_commit_cleanup_failure_reports_quarantine_without_reregistering(tmp_path: Path, monkeypatch):
    import vramd.plugins.uninstallation as module

    root, package, registry = _registered_package(tmp_path)

    def fail_cleanup(_path):
        raise OSError("injected cleanup failure")

    monkeypatch.setattr(module.shutil, "rmtree", fail_cleanup)
    result = uninstall_plugin("sample.plugin", root, registry)

    assert result.status == "removed_cleanup_pending"
    assert result.cleanup_path is not None and result.cleanup_path.is_dir()
    assert not package.exists()
    assert registry.get_entry("sample.plugin") is None


def test_uninstall_rejects_when_another_package_operation_holds_lock(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path)
    (root / ".bvrplugin-install.lock").write_text("busy", encoding="utf-8")

    with pytest.raises(PluginUninstallError) as caught:
        uninstall_plugin("sample.plugin", root, registry)

    assert caught.value.code == "plugin_manager_busy"
    assert package.is_dir()
    assert registry.get_entry("sample.plugin") is not None


def test_uninstall_never_overwrites_preexisting_quarantine_name(tmp_path: Path, monkeypatch):
    import vramd.plugins.uninstallation as module

    root, package, registry = _registered_package(tmp_path)
    quarantine = root / ".bvrplugin-uninstall-sample.plugin-fixed"
    quarantine.mkdir()
    marker = quarantine / "keep.txt"
    marker.write_text("pre-existing", encoding="utf-8")
    monkeypatch.setattr(module.uuid, "uuid4", lambda: SimpleNamespace(hex="fixed"))

    with pytest.raises(PluginUninstallError) as caught:
        uninstall_plugin("sample.plugin", root, registry)

    assert caught.value.code == "quarantine_collision"
    assert package.is_dir()
    assert marker.read_text(encoding="utf-8") == "pre-existing"
    assert registry.get_entry("sample.plugin") is not None


def test_uninstall_delete_policy_cleans_config_and_credentials_only_after_registry_commit(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path)

    class ConfigStore:
        def __init__(self):
            self.deleted = []
        def _delete_plugin_config_after_uninstall(self, plugin_id):
            assert registry.get_entry(plugin_id) is None
            self.deleted.append(plugin_id)

    class CredentialStore:
        def __init__(self):
            self.deleted = []
        def _delete_plugin_credentials_after_uninstall(self, plugin_id):
            assert registry.get_entry(plugin_id) is None
            self.deleted.append(plugin_id)
            return 2

    config_store = ConfigStore()
    credential_store = CredentialStore()
    result = uninstall_plugin(
        "sample.plugin", root, registry, data_policy="delete",
        config_store=config_store, credential_store=credential_store,
    )

    assert result.status == "removed"
    assert result.configuration_cleanup == "complete"
    assert result.credentials_cleanup == "complete"
    assert config_store.deleted == ["sample.plugin"]
    assert credential_store.deleted == ["sample.plugin"]
    assert registry.get_entry("sample.plugin") is None


def test_uninstall_omitted_policy_retains_data(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path)

    class MustNotRun:
        def _delete_plugin_config_after_uninstall(self, plugin_id):
            raise AssertionError("configuration must be retained")
        def _delete_plugin_credentials_after_uninstall(self, plugin_id):
            raise AssertionError("credentials must be retained")

    result = uninstall_plugin(
        "sample.plugin", root, registry,
        config_store=MustNotRun(), credential_store=MustNotRun(),
    )
    assert result.data_policy == "retain"
    assert result.configuration_cleanup == "retained"
    assert result.credentials_cleanup == "retained"


def test_uninstall_reports_independent_data_cleanup_failures(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path)

    class FailingStores:
        def _delete_plugin_config_after_uninstall(self, plugin_id):
            raise RuntimeError("configuration failure")
        def _delete_plugin_credentials_after_uninstall(self, plugin_id):
            raise RuntimeError("credential failure")

    result = uninstall_plugin(
        "sample.plugin", root, registry, data_policy="delete",
        config_store=FailingStores(), credential_store=FailingStores(),
    )
    assert result.status == "removed"
    assert result.configuration_cleanup == "failed"
    assert result.credentials_cleanup == "failed"
    assert registry.get_entry("sample.plugin") is None


def test_uninstall_rejects_unknown_data_policy_without_mutation(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path)
    with pytest.raises(PluginUninstallError) as caught:
        uninstall_plugin("sample.plugin", root, registry, data_policy="maybe")
    assert caught.value.code == "invalid_data_policy"
    assert package.is_dir()
    assert registry.get_entry("sample.plugin") is not None


def test_failed_registry_commit_never_deletes_user_data(tmp_path: Path, monkeypatch):
    root, package, registry = _registered_package(tmp_path)

    class MustNotRun:
        def _delete_plugin_config_after_uninstall(self, plugin_id):
            raise AssertionError("configuration cleanup ran before commit")
        def _delete_plugin_credentials_after_uninstall(self, plugin_id):
            raise AssertionError("credential cleanup ran before commit")

    def fail(_plugin_id):
        raise RuntimeError("injected registry failure")

    monkeypatch.setattr(registry, "unregister_installation", fail)
    with pytest.raises(PluginUninstallError) as caught:
        uninstall_plugin(
            "sample.plugin", root, registry, data_policy="delete",
            config_store=MustNotRun(), credential_store=MustNotRun(),
        )
    assert caught.value.code == "registry_update_failed"
    assert package.is_dir()
    assert registry.get_entry("sample.plugin") is not None


def test_dependency_graph_commit_hook_runs_after_quarantine_and_before_registry_commit(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path)
    observed = {}

    def commit(quarantine):
        observed["quarantine"] = quarantine
        observed["package_hidden"] = not package.exists()
        observed["registry_present"] = registry.get_entry("sample.plugin") is not None

    result = uninstall_plugin(
        "sample.plugin", root, registry, before_registry_commit=commit
    )

    assert result.status == "removed"
    assert observed["package_hidden"] is True
    assert observed["registry_present"] is True
    assert observed["quarantine"] is not None
    assert not observed["quarantine"].exists()


def test_dependency_graph_commit_failure_restores_package_and_registry(tmp_path: Path):
    root, package, registry = _registered_package(tmp_path)

    def fail(_quarantine):
        raise RuntimeError("injected graph commit failure")

    with pytest.raises(RuntimeError, match="injected graph commit failure"):
        uninstall_plugin(
            "sample.plugin", root, registry, before_registry_commit=fail
        )

    assert package.is_dir()
    assert registry.get_entry("sample.plugin") is not None


def test_registry_failure_after_graph_commit_preserves_quarantine_for_recovery(tmp_path: Path, monkeypatch):
    root, package, registry = _registered_package(tmp_path)

    def fail(_plugin_id):
        raise RuntimeError("injected registry failure")

    monkeypatch.setattr(registry, "unregister_installation", fail)
    with pytest.raises(PluginUninstallError) as caught:
        uninstall_plugin(
            "sample.plugin",
            root,
            registry,
            before_registry_commit=lambda _quarantine: None,
        )

    assert caught.value.code == "recovery_required"
    assert not package.exists()
    assert caught.value.recovery_path is not None
    assert caught.value.recovery_path.is_dir()
    assert registry.get_entry("sample.plugin") is not None


def test_recover_committed_uninstall_finishes_registry_and_quarantine_cleanup(tmp_path: Path):
    from vramd.plugins.uninstallation import recover_committed_uninstall

    root, package, registry = _registered_package(tmp_path)
    quarantine = root / ".bvrplugin-uninstall-sample.plugin-recovery"
    package.rename(quarantine)
    info = quarantine.lstat()
    identity = [info.st_dev, info.st_ino, __import__("stat").S_IFMT(info.st_mode)]

    recover_committed_uninstall(
        "sample.plugin",
        root,
        registry,
        quarantine_path=str(quarantine),
        quarantine_identity=identity,
    )

    assert registry.get_entry("sample.plugin") is None
    assert not quarantine.exists()


def test_recover_committed_uninstall_rejects_replaced_quarantine(tmp_path: Path):
    from vramd.plugins.uninstallation import recover_committed_uninstall

    root, package, registry = _registered_package(tmp_path)
    quarantine = root / ".bvrplugin-uninstall-sample.plugin-recovery"
    package.rename(quarantine)
    info = quarantine.lstat()
    identity = [info.st_dev, info.st_ino, __import__("stat").S_IFMT(info.st_mode)]
    quarantine.rename(root / "displaced")
    quarantine.mkdir()

    with pytest.raises(PluginUninstallError) as caught:
        recover_committed_uninstall(
            "sample.plugin",
            root,
            registry,
            quarantine_path=str(quarantine),
            quarantine_identity=identity,
        )

    assert caught.value.code == "recovery_required"
    assert quarantine.is_dir()
    assert registry.get_entry("sample.plugin") is not None


def test_recover_committed_uninstall_handles_missing_original_payload(tmp_path: Path):
    from vramd.plugins.uninstallation import recover_committed_uninstall

    root, package, registry = _registered_package(tmp_path)
    package.rename(tmp_path / "displaced-package")
    recover_committed_uninstall(
        "sample.plugin",
        root,
        registry,
        quarantine_path=None,
        quarantine_identity=None,
    )

    assert registry.get_entry("sample.plugin") is None
