from __future__ import annotations

import json
from pathlib import Path

import pytest

from vramd.plugins.catalog import PluginCatalog, PluginCatalogError


def test_catalog_starts_empty_and_marks_execution_unavailable(tmp_path: Path):
    result = PluginCatalog(tmp_path / "plugins.json").list_plugins()
    assert result["data"] == []
    assert result["execution_available"] is False
    assert {item["id"] for item in result["supported_permissions"]}


def test_add_update_and_delete_descriptor_persistently(tmp_path: Path):
    catalog = PluginCatalog(tmp_path / "plugins.json")
    entry = catalog.add_plugin({
        "id": "comfyui",
        "name": "ComfyUI",
        "description": "Local image workflow integration.",
        "requested_permissions": ["inference.submit", "models.read"],
    })
    assert entry["enabled"] is False
    assert entry["granted_permissions"] == []
    assert entry["execution_available"] is False

    updated = catalog.update_plugin("comfyui", {
        "enabled": True,
        "granted_permissions": ["models.read"],
    })
    assert updated["enabled"] is True
    assert updated["granted_permissions"] == ["models.read"]
    assert PluginCatalog(tmp_path / "plugins.json").list_plugins()["data"][0]["id"] == "comfyui"
    assert catalog.delete_plugin("comfyui") is True
    assert catalog.delete_plugin("comfyui") is False


def test_grants_must_be_requested_and_known(tmp_path: Path):
    catalog = PluginCatalog(tmp_path / "plugins.json")
    catalog.add_plugin({
        "id": "sample",
        "name": "Sample",
        "description": "",
        "requested_permissions": ["models.read"],
    })
    with pytest.raises(PluginCatalogError):
        catalog.update_plugin("sample", {"granted_permissions": ["library.read"]})
    with pytest.raises(PluginCatalogError):
        catalog.add_plugin({
            "id": "bad",
            "name": "Bad",
            "description": "",
            "requested_permissions": ["filesystem.root"],
        })


def test_catalog_rejects_duplicate_and_unknown_fields(tmp_path: Path):
    catalog = PluginCatalog(tmp_path / "plugins.json")
    descriptor = {
        "id": "sample",
        "name": "Sample",
        "description": "",
        "requested_permissions": [],
    }
    catalog.add_plugin(descriptor)
    with pytest.raises(PluginCatalogError):
        catalog.add_plugin(descriptor)
    with pytest.raises(PluginCatalogError):
        catalog.add_plugin({**descriptor, "enabled": True})


def test_corrupt_catalog_fails_closed(tmp_path: Path):
    path = tmp_path / "plugins.json"
    path.write_text(json.dumps({"version": 99, "plugins": []}), encoding="utf-8")
    with pytest.raises(PluginCatalogError):
        PluginCatalog(path).list_plugins()

def test_catalog_rejects_oversized_storage_file(tmp_path: Path):
    path = tmp_path / "plugins.json"
    path.write_text(" " * (1024 * 1024 + 1), encoding="utf-8")
    with pytest.raises(PluginCatalogError, match="1 MiB"):
        PluginCatalog(path).list_plugins()


def test_catalog_file_is_written_with_private_permissions(tmp_path: Path):
    import os
    import stat

    if os.name != "posix":
        pytest.skip("POSIX file mode semantics required")
    path = tmp_path / "plugins.json"
    PluginCatalog(path).add_plugin({
        "id": "sample",
        "name": "Sample",
        "description": "",
        "requested_permissions": [],
    })
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_catalog_rejects_symlinked_storage_file(tmp_path: Path):
    target = tmp_path / "outside.json"
    target.write_text(json.dumps({"version": 1, "plugins": []}), encoding="utf-8")
    catalog_path = tmp_path / "private" / "plugins.json"
    catalog_path.parent.mkdir()
    try:
        catalog_path.symlink_to(target)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable on this platform")

    with pytest.raises(PluginCatalogError, match="symbolic link"):
        PluginCatalog(catalog_path).list_plugins()
    with pytest.raises(PluginCatalogError, match="symbolic link"):
        PluginCatalog(catalog_path).add_plugin({
            "id": "sample",
            "name": "Sample",
            "description": "",
            "requested_permissions": [],
        })
    assert target.read_text(encoding="utf-8") == json.dumps(
        {"version": 1, "plugins": []}
    )


def test_catalog_storage_directory_is_restricted_to_owner(tmp_path: Path):
    import os
    import stat

    if os.name != "posix":
        pytest.skip("POSIX directory mode semantics required")
    directory = tmp_path / "catalog"
    directory.mkdir(mode=0o755)
    directory.chmod(0o755)

    PluginCatalog(directory / "plugins.json").add_plugin({
        "id": "sample",
        "name": "Sample",
        "description": "",
        "requested_permissions": [],
    })

    assert stat.S_IMODE(directory.stat().st_mode) == 0o700


def test_catalog_rejects_symlinked_storage_directory(tmp_path: Path):
    real_directory = tmp_path / "real"
    real_directory.mkdir()
    catalog_directory = tmp_path / "catalog-link"
    try:
        catalog_directory.symlink_to(real_directory, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable on this platform")

    catalog = PluginCatalog(catalog_directory / "plugins.json")
    with pytest.raises(PluginCatalogError, match="real directory"):
        catalog.list_plugins()
    with pytest.raises(PluginCatalogError, match="real directory"):
        catalog.add_plugin({
            "id": "sample",
            "name": "Sample",
            "description": "",
            "requested_permissions": [],
        })
    assert list(real_directory.iterdir()) == []
