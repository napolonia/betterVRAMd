from __future__ import annotations

import json
from pathlib import Path
import zipfile

import pytest

from vramd.plugins import PackageInstallationError, PluginRegistry
from vramd.plugins.transaction import PluginInstallTransactionError, install_and_register


def valid_manifest() -> bytes:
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


def make_package(path: Path) -> bytes:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", valid_manifest())
    return path.read_bytes()


def test_install_and_register_commits_both_parts(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    original = make_package(source)
    root = tmp_path / "plugins"
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    result = install_and_register(source, root, registry)

    assert result.installation.plugin_id == "sample.plugin"
    assert result.registry_entry.plugin_id == "sample.plugin"
    assert result.registry_entry.plugin_version == "1.0.0"
    assert (root / "sample.plugin" / "manifest.json").read_bytes() == valid_manifest()
    assert registry.get_entry("sample.plugin") == result.registry_entry
    assert source.read_bytes() == original


def test_registration_failure_rolls_back_only_new_installation(tmp_path: Path, monkeypatch):
    source = tmp_path / "sample.bvrplugin"
    make_package(source)
    root = tmp_path / "plugins"
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    def fail(*args, **kwargs):
        raise RuntimeError("injected registry failure")

    monkeypatch.setattr(registry, "register_installation", fail)
    with pytest.raises(PluginInstallTransactionError) as caught:
        install_and_register(source, root, registry)

    assert caught.value.code == "registration_failed"
    assert not (root / "sample.plugin").exists()
    assert registry.list_entries() == []
    assert source.exists()


def test_existing_registry_entry_is_rejected_before_install(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source)
    root = tmp_path / "plugins"
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    registry.register_installation("sample.plugin", "1.0.0")

    with pytest.raises(PluginInstallTransactionError) as caught:
        install_and_register(source, root, registry)

    assert caught.value.code == "already_registered"
    assert not root.exists()
    assert len(registry.list_entries()) == 1


def test_existing_unregistered_installation_is_never_removed(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source)
    root = tmp_path / "plugins"
    existing = root / "sample.plugin"
    existing.mkdir(parents=True)
    marker = existing / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    with pytest.raises(PackageInstallationError) as caught:
        install_and_register(source, root, registry)

    assert caught.value.code == "already_installed"

    assert marker.read_text(encoding="utf-8") == "keep"
    assert registry.list_entries() == []
