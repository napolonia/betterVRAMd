from __future__ import annotations

import json
import os
from pathlib import Path
import zipfile

import pytest

from vramd.plugins import (
    PackageInstallationError,
    install_package,
)
from vramd.plugins.installation import default_plugin_root


def valid_manifest() -> bytes:
    return json.dumps({
        "manifest_version": 1,
        "plugin": {"id": "sample.plugin", "name": "Sample", "version": "1.0.0"},
        "components": [{
            "id": "search",
            "type": "tool",
            "name": "Search",
            "description": "Search the web",
            "dependencies": [],
            "actions": [{
                "id": "query",
                "name": "Search query",
                "description": "Run a search",
                "permissions": ["network.search"],
            }],
        }],
    }).encode("utf-8")


def make_package(path: Path, members: list[tuple[str, bytes]]) -> bytes:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in members:
            archive.writestr(name, payload)
    return path.read_bytes()


def test_installs_validated_package_and_preserves_source(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    original = make_package(source, [
        ("manifest.json", valid_manifest()),
        ("assets/icon.svg", b"<svg/>"),
        ("nested/data.txt", b"payload"),
    ])
    managed = tmp_path / "managed"

    result = install_package(source, managed)

    assert result.plugin_id == "sample.plugin"
    assert result.plugin_version == "1.0.0"
    assert result.install_dir == managed / "sample.plugin"
    assert (result.install_dir / "manifest.json").read_bytes() == valid_manifest()
    assert (result.install_dir / "assets" / "icon.svg").read_bytes() == b"<svg/>"
    assert (result.install_dir / "nested" / "data.txt").read_bytes() == b"payload"
    assert source.read_bytes() == original
    assert not list(managed.glob(".bvrplugin-staging-*"))
    assert not (managed / ".bvrplugin-install.lock").exists()


def test_rejects_existing_install_without_modifying_it(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])
    managed = tmp_path / "managed"
    destination = managed / "sample.plugin"
    destination.mkdir(parents=True)
    marker = destination / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    with pytest.raises(PackageInstallationError) as caught:
        install_package(source, managed)

    assert caught.value.code == "already_installed"
    assert marker.read_text(encoding="utf-8") == "keep"
    assert not list(managed.glob(".bvrplugin-staging-*"))


def test_rejects_symlinked_managed_root(tmp_path: Path):
    real_root = tmp_path / "real"
    real_root.mkdir()
    linked_root = tmp_path / "linked"
    try:
        linked_root.symlink_to(real_root, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable on this platform")

    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])

    with pytest.raises(PackageInstallationError) as caught:
        install_package(source, linked_root)

    assert caught.value.code == "unsafe_managed_root"
    assert list(real_root.iterdir()) == []


def test_invalid_package_never_creates_install_directory(tmp_path: Path):
    source = tmp_path / "invalid.bvrplugin"
    source.write_bytes(b"not a zip")
    managed = tmp_path / "managed"

    with pytest.raises(PackageInstallationError) as caught:
        install_package(source, managed)

    assert caught.value.code == "package_invalid_zip"
    assert not managed.exists()


def test_failed_materialization_cleans_staging_and_lock(tmp_path: Path, monkeypatch):
    import vramd.plugins.installation as installation

    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])
    managed = tmp_path / "managed"

    def fail(*args, **kwargs):
        raise PackageInstallationError("injected_failure", "injected materialization failure")

    monkeypatch.setattr(installation, "_materialize", fail)
    with pytest.raises(PackageInstallationError, match="injected materialization failure"):
        install_package(source, managed)

    assert not list(managed.glob(".bvrplugin-staging-*"))
    assert not (managed / ".bvrplugin-install.lock").exists()
    assert not (managed / "sample.plugin").exists()


def test_busy_install_lock_is_not_removed_by_failed_attempt(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])
    managed = tmp_path / "managed"
    managed.mkdir()
    lock = managed / ".bvrplugin-install.lock"
    lock.write_text("another process", encoding="utf-8")

    with pytest.raises(PackageInstallationError) as caught:
        install_package(source, managed)

    assert caught.value.code == "installation_busy"
    assert lock.read_text(encoding="utf-8") == "another process"


def test_default_plugin_root_uses_platform_data_environment(tmp_path: Path, monkeypatch):
    if os.name == "nt":
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
        assert default_plugin_root() == tmp_path / "betterVRAMd" / "plugins"
    else:
        monkeypatch.setenv("XDG_DATA_HOME", str(tmp_path))
        assert default_plugin_root() == tmp_path / "bettervramd" / "plugins"
