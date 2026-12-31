from __future__ import annotations

import json
import os
from pathlib import Path
import stat

import pytest

from vramd.plugins.configuration import (
    MAX_PLUGIN_CONFIG_BYTES,
    PluginConfigError,
    PluginConfigStore,
    default_plugin_config_root,
)
from vramd.plugins.registry import PluginRegistry


def make_store(tmp_path: Path) -> tuple[PluginConfigStore, PluginRegistry, Path]:
    registry = PluginRegistry(tmp_path / "registry" / "installed_plugins.json")
    registry.register_installation("sample", "1.0.0")
    registry.register_installation("other", "1.0.0")
    root = tmp_path / "plugin-config"
    return PluginConfigStore(root, registry), registry, root


def test_missing_configuration_reads_as_empty_object(tmp_path: Path):
    store, _, root = make_store(tmp_path)
    assert store.get_config("sample") == {}
    assert not root.exists()


def test_configuration_isolated_per_plugin_and_replace_is_complete(tmp_path: Path):
    store, _, root = make_store(tmp_path)
    assert store.set_config("sample", {"theme": "green", "enabled": True}) == {
        "theme": "green", "enabled": True
    }
    store.set_config("other", {"theme": "blue"})
    assert store.get_config("sample") == {"theme": "green", "enabled": True}
    assert store.get_config("other") == {"theme": "blue"}
    store.set_config("sample", {"theme": "amber"})
    assert store.get_config("sample") == {"theme": "amber"}
    assert (root / "sample" / "config.json").is_file()
    assert "green" not in (root / "other" / "config.json").read_text(encoding="utf-8")


def test_clear_config_writes_empty_object(tmp_path: Path):
    store, _, _ = make_store(tmp_path)
    store.set_config("sample", {"enabled": True})
    store.clear_config("sample")
    assert store.get_config("sample") == {}


def test_unregistered_plugin_is_rejected(tmp_path: Path):
    store, _, _ = make_store(tmp_path)
    with pytest.raises(PluginConfigError) as error:
        store.get_config("missing")
    assert error.value.code == "not_registered"


@pytest.mark.parametrize("plugin_id", ["", "../outside", "Bad", "x/y"])
def test_invalid_plugin_ids_are_rejected(tmp_path: Path, plugin_id: str):
    store, _, _ = make_store(tmp_path)
    with pytest.raises(PluginConfigError) as error:
        store.get_config(plugin_id)
    assert error.value.code == "invalid_plugin_id"


def test_rejects_non_object_non_finite_and_non_json_values(tmp_path: Path):
    store, _, _ = make_store(tmp_path)
    for value in ([], {"bad": float("nan")}, {"bad": object()}):
        with pytest.raises(PluginConfigError):
            store.set_config("sample", value)


def test_rejects_excessive_depth_and_size(tmp_path: Path):
    store, _, _ = make_store(tmp_path)
    nested = value = {}
    for _ in range(40):
        nested["next"] = {}
        nested = nested["next"]
    with pytest.raises(PluginConfigError) as depth:
        store.set_config("sample", value)
    assert depth.value.code == "config_too_deep"
    with pytest.raises(PluginConfigError) as size:
        store.set_config("sample", {"data": "x" * MAX_PLUGIN_CONFIG_BYTES})
    assert size.value.code == "config_too_large"


def test_rejects_duplicate_keys_and_non_finite_json_without_reset(tmp_path: Path):
    store, _, root = make_store(tmp_path)
    directory = root / "sample"
    directory.mkdir(parents=True)
    path = directory / "config.json"
    path.write_text('{"value":1,"value":2}', encoding="utf-8")
    with pytest.raises(PluginConfigError) as duplicate:
        store.get_config("sample")
    assert duplicate.value.code == "config_corrupt"
    assert path.read_text(encoding="utf-8") == '{"value":1,"value":2}'
    with pytest.raises(PluginConfigError) as overwrite:
        store.set_config("sample", {"replacement": True})
    assert overwrite.value.code == "config_corrupt"
    assert path.read_text(encoding="utf-8") == '{"value":1,"value":2}'
    path.write_text('{"value":NaN}', encoding="utf-8")
    with pytest.raises(PluginConfigError) as non_finite:
        store.get_config("sample")
    assert non_finite.value.code == "config_corrupt"


def test_rejects_symlinked_root_plugin_directory_and_config_file(tmp_path: Path):
    store, _, root = make_store(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    try:
        root.symlink_to(outside, target_is_directory=True)
    except (NotImplementedError, OSError):
        pytest.skip("Symbolic links are unavailable")
    with pytest.raises(PluginConfigError) as root_error:
        store.set_config("sample", {"value": 1})
    assert root_error.value.code == "unsafe_config_directory"
    root.unlink()

    root.mkdir()
    (root / "sample").symlink_to(outside, target_is_directory=True)
    with pytest.raises(PluginConfigError) as directory_error:
        store.get_config("sample")
    assert directory_error.value.code == "unsafe_config_directory"
    (root / "sample").unlink()

    directory = root / "sample"
    directory.mkdir()
    target = tmp_path / "outside.json"
    target.write_text('{"untouched":true}', encoding="utf-8")
    (directory / "config.json").symlink_to(target)
    with pytest.raises(PluginConfigError) as file_error:
        store.get_config("sample")
    assert file_error.value.code == "unsafe_config_file"
    assert target.read_text(encoding="utf-8") == '{"untouched":true}'


def test_atomic_write_failure_preserves_previous_configuration(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    store, _, _ = make_store(tmp_path)
    store.set_config("sample", {"value": "original"})

    def fail_replace(source, destination):
        raise OSError("simulated replace failure")

    monkeypatch.setattr("vramd.plugins.configuration.os.replace", fail_replace)
    with pytest.raises(PluginConfigError) as error:
        store.set_config("sample", {"value": "replacement"})
    assert error.value.code == "config_write_failed"
    assert store.get_config("sample") == {"value": "original"}


def test_config_directory_and_file_permissions_are_private(tmp_path: Path):
    if os.name != "posix":
        pytest.skip("POSIX permission semantics required")
    store, _, root = make_store(tmp_path)
    store.set_config("sample", {"private": True})
    assert stat.S_IMODE(root.stat().st_mode) == 0o700
    assert stat.S_IMODE((root / "sample").stat().st_mode) == 0o700
    assert stat.S_IMODE((root / "sample" / "config.json").stat().st_mode) == 0o600


def test_default_config_root_uses_platform_environment(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    if os.name == "nt":
        monkeypatch.setenv("APPDATA", str(tmp_path / "roaming"))
        assert default_plugin_config_root() == tmp_path / "roaming" / "betterVRAMd" / "plugin-config"
    else:
        monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
        assert default_plugin_config_root() == tmp_path / "xdg" / "bettervramd" / "plugin-config"


def test_configuration_is_retained_when_plugin_is_unregistered(tmp_path: Path):
    store, registry, root = make_store(tmp_path)
    store.set_config("sample", {"retain": "this"})
    path = root / "sample" / "config.json"
    assert registry.unregister_installation("sample") is True
    assert path.read_text(encoding="utf-8").find("retain") >= 0
    with pytest.raises(PluginConfigError) as error:
        store.get_config("sample")
    assert error.value.code == "not_registered"


def test_delete_plugin_config_works_after_registry_removal_and_is_idempotent(tmp_path: Path):
    store, registry, root = make_store(tmp_path)
    store.set_config("sample", {"private": "value"})
    assert registry.unregister_installation("sample") is True
    assert store._delete_plugin_config_after_uninstall("sample") is True
    assert not (root / "sample").exists()
    assert store._delete_plugin_config_after_uninstall("sample") is False


def test_delete_plugin_config_refuses_symlinked_directory(tmp_path: Path):
    store, registry, root = make_store(tmp_path)
    root.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    marker = outside / "keep.txt"
    marker.write_text("keep", encoding="utf-8")
    (root / "sample").symlink_to(outside, target_is_directory=True)
    registry.unregister_installation("sample")
    with pytest.raises(PluginConfigError) as error:
        store._delete_plugin_config_after_uninstall("sample")
    assert error.value.code == "unsafe_config_directory"
    assert marker.read_text(encoding="utf-8") == "keep"


def test_update_config_atomically_preserves_unrelated_fields(tmp_path: Path):
    store, _, _ = make_store(tmp_path)
    store.set_config("sample", {
        "theme": "green",
        "bettervramd_auto_start_tools": {"first.tool": True},
        "provider_settings": {"endpoint": "https://example.test"},
    })

    updated = store.update_config(
        "sample",
        lambda config: {
            **config,
            "bettervramd_auto_start_tools": {
                **config["bettervramd_auto_start_tools"],
                "second.tool": False,
            },
        },
    )

    assert updated == {
        "theme": "green",
        "bettervramd_auto_start_tools": {
            "first.tool": True,
            "second.tool": False,
        },
        "provider_settings": {"endpoint": "https://example.test"},
    }
    assert store.get_config("sample") == updated


def test_update_config_rejects_non_object_result_without_mutating(tmp_path: Path):
    store, _, _ = make_store(tmp_path)
    original = {"theme": "green"}
    store.set_config("sample", original)

    with pytest.raises(PluginConfigError) as error:
        store.update_config("sample", lambda _config: [])

    assert error.value.code == "invalid_config"
    assert store.get_config("sample") == original
