from __future__ import annotations

import base64
import csv
import hashlib
import io
import json
import os
from pathlib import Path
import zipfile

import pytest

from vramd.plugins import (
    PackageInstallationError,
    install_package,
    prepare_package_install,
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


def integration_manifest(wheel_path: str, wheel_bytes: bytes) -> bytes:
    manifest = {
        "manifest_version": 1,
        "plugin": {"id": "sample.integration", "name": "Sample Integration", "version": "1.0.0"},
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
                "wheels": [{
                    "path": wheel_path,
                    "sha256": hashlib.sha256(wheel_bytes).hexdigest(),
                }],
            },
        }],
    }
    return json.dumps(manifest).encode("utf-8")


def make_wheel() -> bytes:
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
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, payload in files.items():
            archive.writestr(name, payload)
    return output.getvalue()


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


def test_prepare_package_install_stages_without_publishing_and_can_publish_then_rollback(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source, [
        ("manifest.json", valid_manifest()),
        ("assets/icon.svg", b"<svg/>"),
    ])
    managed = tmp_path / "managed"

    staged = prepare_package_install(source, managed)
    try:
        assert staged.plugin_id == "sample.plugin"
        assert not staged.published
        assert not (managed / "sample.plugin").exists()
        assert len(list(managed.glob(".bvrplugin-staging-*"))) == 1
        assert (managed / ".bvrplugin-install.lock").exists()

        result = staged.publish()
        assert staged.published
        assert result.install_dir == managed / "sample.plugin"
        assert (result.install_dir / "manifest.json").read_bytes() == valid_manifest()
        assert (managed / ".bvrplugin-install.lock").exists()

        staged.rollback()
        assert not (managed / "sample.plugin").exists()
        assert not (managed / ".bvrplugin-install.lock").exists()
    finally:
        staged.close()


def test_operation_owned_staging_identity_is_reported_before_materialization(tmp_path: Path, monkeypatch):
    import vramd.plugins.installation as installation

    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])
    managed = tmp_path / "managed"
    staging_name = ".bvrplugin-staging-op_" + "a" * 20
    observed = {}

    def record_staging(path, identity):
        observed["path"] = path
        observed["identity"] = identity
        assert path.name == staging_name
        assert list(path.iterdir()) == []
        assert installation._directory_identity(path) == identity

    staged = prepare_package_install(
        source,
        managed,
        staging_name=staging_name,
        on_staging_created=record_staging,
    )
    try:
        assert observed["path"] == managed / staging_name
        assert observed["identity"] == installation._directory_identity(observed["path"])
        assert (staged.install_dir.parent / staging_name / "manifest.json").is_file()
    finally:
        staged.close()

    assert not (managed / staging_name).exists()
    assert not (managed / ".bvrplugin-install.lock").exists()


def test_operation_owned_staging_rejects_collision_without_touching_existing_path(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])
    managed = tmp_path / "managed"
    managed.mkdir()
    staging_name = ".bvrplugin-staging-op_" + "b" * 20
    existing = managed / staging_name
    existing.mkdir()
    marker = existing / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    with pytest.raises(PackageInstallationError) as caught:
        prepare_package_install(
            source,
            managed,
            staging_name=staging_name,
            on_staging_created=lambda *_: None,
        )

    assert caught.value.code == "staging_collision"
    assert marker.read_text(encoding="utf-8") == "keep"
    assert not (managed / ".bvrplugin-install.lock").exists()


def test_operation_owned_staging_requires_identity_persistence_callback(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])

    with pytest.raises(PackageInstallationError) as caught:
        prepare_package_install(
            source,
            tmp_path / "managed",
            staging_name=".bvrplugin-staging-op_" + "c" * 20,
        )

    assert caught.value.code == "missing_staging_callback"
    assert not (tmp_path / "managed").exists()


def test_prepare_package_install_enforces_exact_source_sha256_pin(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])
    managed = tmp_path / "managed"
    expected = hashlib.sha256(source.read_bytes()).hexdigest()

    staged = prepare_package_install(source, managed, expected_sha256=expected)
    staged.close()
    assert not list(managed.glob(".bvrplugin-staging-*"))
    assert not (managed / ".bvrplugin-install.lock").exists()

    with pytest.raises(PackageInstallationError) as caught:
        prepare_package_install(source, managed, expected_sha256="0" * 64)
    assert caught.value.code == "source_changed"
    assert not list(managed.glob(".bvrplugin-staging-*"))
    assert not (managed / ".bvrplugin-install.lock").exists()


def test_closing_unpublished_package_stage_discards_only_staging(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])
    managed = tmp_path / "managed"

    staged = prepare_package_install(source, managed)
    assert not (managed / "sample.plugin").exists()
    staged.close()

    assert not list(managed.glob(".bvrplugin-staging-*"))
    assert not (managed / ".bvrplugin-install.lock").exists()


def test_staged_publish_collision_preserves_existing_directory(tmp_path: Path):
    source = tmp_path / "sample.bvrplugin"
    make_package(source, [("manifest.json", valid_manifest())])
    managed = tmp_path / "managed"
    staged = prepare_package_install(source, managed)
    existing = managed / "sample.plugin"
    existing.mkdir()
    marker = existing / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    try:
        with pytest.raises(PackageInstallationError) as caught:
            staged.publish()
        assert caught.value.code == "already_installed"
        staged.rollback()
        assert marker.read_text(encoding="utf-8") == "keep"
        assert not list(managed.glob(".bvrplugin-staging-*"))
    finally:
        staged.close()


def test_install_prepares_integration_wheels_inside_staging_package(tmp_path: Path):
    source = tmp_path / "integration.bvrplugin"
    wheel_path = "wheels/sample_dep-1.0.0-py3-none-any.whl"
    wheel = make_wheel()
    make_package(source, [
        ("manifest.json", integration_manifest(wheel_path, wheel)),
        ("src/server.py", b"print('ready')\n"),
        (wheel_path, wheel),
    ])

    result = install_package(source, tmp_path / "managed")

    dependency = result.install_dir / ".bvrplugin-runtime" / "dependencies" / "sample_dep" / "__init__.py"
    assert dependency.read_bytes() == b"VALUE = 42\n"
    assert (result.install_dir / "src" / "server.py").is_file()


def test_runtime_preparation_failure_cleans_fresh_install_staging(tmp_path: Path, monkeypatch):
    import vramd.plugins.installation as installation
    from vramd.plugins.runtime_materialization import RuntimeMaterializationError

    source = tmp_path / "integration.bvrplugin"
    wheel_path = "wheels/sample_dep-1.0.0-py3-none-any.whl"
    wheel = make_wheel()
    make_package(source, [
        ("manifest.json", integration_manifest(wheel_path, wheel)),
        ("src/server.py", b"print('ready')\n"),
        (wheel_path, wheel),
    ])
    managed = tmp_path / "managed"

    def fail(*_args, **_kwargs):
        raise RuntimeMaterializationError("injected_failure", "injected runtime preparation failure")

    monkeypatch.setattr(installation, "materialize_runtime_wheels", fail)
    with pytest.raises(PackageInstallationError) as caught:
        install_package(source, managed)

    assert caught.value.code == "runtime_injected_failure"
    assert not (managed / "sample.integration").exists()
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
