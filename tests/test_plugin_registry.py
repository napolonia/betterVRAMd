from __future__ import annotations

import json
import os
from pathlib import Path
import stat

import pytest

from vramd.plugins.registry import (
    PluginRegistry,
    PluginRegistryEntry,
    PluginRegistryError,
    default_plugin_registry_path,
)


def test_registry_starts_empty_and_uses_schema_one(tmp_path: Path):
    path = tmp_path / "config" / "installed_plugins.json"
    registry = PluginRegistry(path)
    assert registry.list_entries() == []
    registry.register_installation("sample", "1.2.3")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert payload["plugins"][0]["plugin_id"] == "sample"


def test_register_lookup_list_and_unregister(tmp_path: Path):
    registry = PluginRegistry(tmp_path / "installed_plugins.json")
    first = registry.register_installation("zebra", "2.0.0")
    second = registry.register_installation("alpha", "1.0.0")
    assert isinstance(first, PluginRegistryEntry)
    assert registry.get_entry("zebra") == first
    assert registry.list_entries() == [second, first]
    assert registry.unregister_installation("zebra") is True
    assert registry.unregister_installation("zebra") is False
    assert registry.get_entry("zebra") is None


def test_registry_rejects_duplicate_registration(tmp_path: Path):
    registry = PluginRegistry(tmp_path / "registry.json")
    registry.register_installation("sample", "1.0.0")
    with pytest.raises(PluginRegistryError) as error:
        registry.register_installation("sample", "1.0.1")
    assert error.value.code == "already_registered"


@pytest.mark.parametrize(
    ("plugin_id", "version", "timestamp"),
    [
        ("Bad", "1.0.0", None),
        ("valid", "", None),
        ("valid", "1.0.0", "yesterday"),
        ("valid", "1.0.0", "2026-01-01T12:00:00+01:00"),
    ],
)
def test_registry_rejects_invalid_record_fields(
    tmp_path: Path, plugin_id: str, version: str, timestamp: str | None
):
    registry = PluginRegistry(tmp_path / "registry.json")
    kwargs = {} if timestamp is None else {"installed_at": timestamp}
    with pytest.raises(PluginRegistryError):
        registry.register_installation(plugin_id, version, **kwargs)


def test_registry_rejects_duplicate_json_keys_and_non_finite_numbers(tmp_path: Path):
    path = tmp_path / "registry.json"
    path.write_text(
        '{"schema_version":1,"schema_version":1,"plugins":[]}',
        encoding="utf-8",
    )
    with pytest.raises(PluginRegistryError) as duplicate:
        PluginRegistry(path).list_entries()
    assert duplicate.value.code == "registry_corrupt"

    path.write_text(
        '{"schema_version":1,"plugins":[NaN]}',
        encoding="utf-8",
    )
    with pytest.raises(PluginRegistryError) as non_finite:
        PluginRegistry(path).list_entries()
    assert non_finite.value.code == "registry_corrupt"


def test_registry_rejects_unknown_schema_and_fields(tmp_path: Path):
    path = tmp_path / "registry.json"
    path.write_text(json.dumps({"schema_version": 2, "plugins": []}), encoding="utf-8")
    with pytest.raises(PluginRegistryError) as unsupported:
        PluginRegistry(path).list_entries()
    assert unsupported.value.code == "unsupported_registry"

    path.write_text(json.dumps({
        "schema_version": 1,
        "plugins": [{
            "plugin_id": "sample",
            "plugin_version": "1.0.0",
            "install_dir": "../outside",
            "installed_at": "2026-01-01T00:00:00+00:00",
        }],
    }), encoding="utf-8")
    with pytest.raises(PluginRegistryError) as invalid:
        PluginRegistry(path).list_entries()
    assert invalid.value.code == "invalid_entry"


def test_registry_rejects_oversized_file(tmp_path: Path):
    path = tmp_path / "registry.json"
    path.write_text(" " * (1024 * 1024 + 1), encoding="utf-8")
    with pytest.raises(PluginRegistryError) as error:
        PluginRegistry(path).list_entries()
    assert error.value.code == "registry_too_large"


def test_registry_rejects_symlinked_file_and_directory(tmp_path: Path):
    target = tmp_path / "outside.json"
    target.write_text('{"schema_version":1,"plugins":[]}', encoding="utf-8")
    linked_file = tmp_path / "linked.json"
    try:
        linked_file.symlink_to(target)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable")
    with pytest.raises(PluginRegistryError) as file_error:
        PluginRegistry(linked_file).list_entries()
    assert file_error.value.code == "unsafe_registry_file"

    real_dir = tmp_path / "real"
    real_dir.mkdir()
    linked_dir = tmp_path / "linked-dir"
    try:
        linked_dir.symlink_to(real_dir, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("Directory symbolic links are unavailable")
    with pytest.raises(PluginRegistryError) as dir_error:
        PluginRegistry(linked_dir / "registry.json").register_installation("sample", "1.0.0")
    assert dir_error.value.code == "unsafe_registry_directory"
    assert list(real_dir.iterdir()) == []


def test_registry_file_and_directory_have_private_permissions(tmp_path: Path):
    if os.name != "posix":
        pytest.skip("POSIX permission semantics required")
    directory = tmp_path / "private"
    directory.mkdir(mode=0o755)
    directory.chmod(0o755)
    path = directory / "installed_plugins.json"
    PluginRegistry(path).register_installation("sample", "1.0.0")
    assert stat.S_IMODE(directory.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_default_registry_path_uses_xdg_config_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    assert default_plugin_registry_path() == tmp_path / "xdg" / "bettervramd" / "installed_plugins.json"


def test_registry_entries_are_written_in_stable_order(tmp_path: Path):
    path = tmp_path / "registry.json"
    registry = PluginRegistry(path)
    registry.register_installation("zebra", "1.0.0")
    registry.register_installation("alpha", "1.0.0")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert [item["plugin_id"] for item in data["plugins"]] == ["alpha", "zebra"]
