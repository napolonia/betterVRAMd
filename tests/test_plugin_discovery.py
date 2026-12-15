from __future__ import annotations

import json
from pathlib import Path
import zipfile

import pytest

from vramd.plugins import PluginRegistry, discover_installed_plugins, install_package
from vramd.plugins.discovery import PluginDiscoveryError


def manifest(*, plugin_id="sample.plugin", version="1.0.0") -> bytes:
    return json.dumps({
        "manifest_version": 1,
        "plugin": {"id": plugin_id, "name": "Sample", "version": version},
        "components": [{
            "id": "search", "type": "tool", "name": "Search",
            "description": "Search the web", "dependencies": [],
            "actions": [{
                "id": "query", "name": "Search query",
                "description": "Run a search", "permissions": ["network.search"],
            }],
        }],
    }).encode("utf-8")


def package(path: Path, payload: bytes) -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", payload)


def setup_registered(tmp_path: Path):
    root = tmp_path / "plugins"
    source = tmp_path / "sample.bvrplugin"
    package(source, manifest())
    result = install_package(source, root)
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    registry.register_installation(result.plugin_id, result.plugin_version)
    return root, registry, result.install_dir


def test_discovers_registered_install_with_validated_manifest(tmp_path: Path):
    root, registry, installed = setup_registered(tmp_path)

    result = discover_installed_plugins(registry, root)

    assert len(result.plugins) == 1
    assert result.plugins[0].status == "installed"
    assert result.plugins[0].manifest["plugin"]["name"] == "Sample"
    assert result.orphans == ()


def test_reports_missing_registered_directory(tmp_path: Path):
    root, registry, installed = setup_registered(tmp_path)
    (installed / "manifest.json").unlink()
    installed.rmdir()

    result = discover_installed_plugins(registry, root)

    assert result.plugins[0].status == "broken"
    assert result.plugins[0].error_code == "installation_missing"


def test_reports_missing_manifest(tmp_path: Path):
    root, registry, installed = setup_registered(tmp_path)
    (installed / "manifest.json").unlink()

    result = discover_installed_plugins(registry, root)

    assert result.plugins[0].error_code == "manifest_missing"


def test_reports_invalid_manifest(tmp_path: Path):
    root, registry, installed = setup_registered(tmp_path)
    (installed / "manifest.json").write_text('{"manifest_version":1}', encoding="utf-8")

    result = discover_installed_plugins(registry, root)

    assert result.plugins[0].error_code == "manifest_invalid"


def test_reports_manifest_identity_mismatches(tmp_path: Path):
    root, registry, installed = setup_registered(tmp_path)
    (installed / "manifest.json").write_bytes(manifest(plugin_id="other.plugin"))

    result = discover_installed_plugins(registry, root)

    assert result.plugins[0].error_code == "plugin_id_mismatch"


def test_reports_manifest_version_mismatch(tmp_path: Path):
    root, registry, installed = setup_registered(tmp_path)
    (installed / "manifest.json").write_bytes(manifest(version="2.0.0"))

    result = discover_installed_plugins(registry, root)

    assert result.plugins[0].error_code == "plugin_version_mismatch"


def test_reports_symlinked_installation_as_broken(tmp_path: Path):
    root, registry, installed = setup_registered(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    installed.rename(tmp_path / "saved")
    try:
        installed.symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable on this platform")

    result = discover_installed_plugins(registry, root)

    assert result.plugins[0].error_code == "unsafe_installation"


def test_reports_symlinked_manifest_as_broken(tmp_path: Path):
    root, registry, installed = setup_registered(tmp_path)
    original = installed / "manifest.json"
    original.rename(installed / "manifest.saved")
    outside = tmp_path / "outside-manifest.json"
    outside.write_bytes(manifest())
    try:
        original.symlink_to(outside)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable on this platform")

    result = discover_installed_plugins(registry, root)

    assert result.plugins[0].error_code == "unsafe_manifest"


def test_reports_orphan_directory_without_adopting_or_deleting_it(tmp_path: Path):
    root, registry, installed = setup_registered(tmp_path)
    orphan = root / "orphan.plugin"
    orphan.mkdir()
    marker = orphan / "keep.txt"
    marker.write_text("untouched", encoding="utf-8")
    before = registry.list_entries()

    result = discover_installed_plugins(registry, root)

    assert [(item.name, item.status) for item in result.orphans] == [("orphan.plugin", "orphan")]
    assert marker.read_text(encoding="utf-8") == "untouched"
    assert registry.list_entries() == before


def test_missing_managed_root_reports_broken_records(tmp_path: Path):
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")
    registry.register_installation("sample.plugin", "1.0.0")

    result = discover_installed_plugins(registry, tmp_path / "missing")

    assert result.plugins[0].error_code == "installation_missing"
    assert result.orphans == ()


def test_rejects_symlinked_managed_root(tmp_path: Path):
    real = tmp_path / "real"
    real.mkdir()
    linked = tmp_path / "linked"
    try:
        linked.symlink_to(real, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable on this platform")
    registry = PluginRegistry(tmp_path / "config" / "installed_plugins.json")

    with pytest.raises(PluginDiscoveryError) as caught:
        discover_installed_plugins(registry, linked)

    assert caught.value.code == "unsafe_managed_root"


def test_reports_interrupted_uninstall_quarantine_without_deleting_it(tmp_path: Path):
    root, registry, _installed = setup_registered(tmp_path)
    quarantine = root / ".bvrplugin-uninstall-sample.plugin-deadbeef"
    quarantine.mkdir()
    marker = quarantine / "keep.txt"
    marker.write_text("manual recovery", encoding="utf-8")

    result = discover_installed_plugins(registry, root)

    assert [(item.name, item.status) for item in result.orphans] == [
        (quarantine.name, "pending_uninstall")
    ]
    assert marker.read_text(encoding="utf-8") == "manual recovery"
