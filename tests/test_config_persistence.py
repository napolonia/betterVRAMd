"""Tests for private, persistent user configuration overrides."""

import json
import pytest

import vramd.core.config as config_module
from vramd.core.config import load_config, save_user_config_overrides


def test_persistent_overrides_are_loaded_before_environment(monkeypatch, tmp_path):
    base = tmp_path / "default.toml"
    base.write_text(
        '[gpu]\nmax_vram_mb = 1200\n'
        '[paths]\nmodel_directory = "/models/from-toml"\n',
        encoding="utf-8",
    )
    override = tmp_path / "user" / "config-overrides.json"
    monkeypatch.setattr(config_module, "DEFAULT_CONFIG", base)
    monkeypatch.setattr(config_module, "USER_CONFIG_OVERRIDE_FILE", override)
    save_user_config_overrides({
        "max_vram_mb": 2400,
        "model_directory": str(tmp_path / "user-models"),
    }, override)

    loaded = load_config(base)
    assert loaded.max_vram_mb == 2400
    assert loaded.model_directory == tmp_path / "user-models"

    monkeypatch.setenv("VRAMD_MAX_VRAM_MB", "3000")
    assert load_config(base).max_vram_mb == 3000


def test_explicit_alternative_toml_does_not_load_user_overrides(monkeypatch, tmp_path):
    base = tmp_path / "default.toml"
    alternate = tmp_path / "alternate.toml"
    base.write_text("[gpu]\nmax_vram_mb = 1200\n", encoding="utf-8")
    alternate.write_text("[gpu]\nmax_vram_mb = 900\n", encoding="utf-8")
    override = tmp_path / "config-overrides.json"
    monkeypatch.setattr(config_module, "DEFAULT_CONFIG", base)
    monkeypatch.setattr(config_module, "USER_CONFIG_OVERRIDE_FILE", override)
    save_user_config_overrides({"max_vram_mb": 2400}, override)

    assert load_config(alternate).max_vram_mb == 900
    assert load_config(base).max_vram_mb == 2400


def test_default_override_path_is_resolved_at_call_time(monkeypatch, tmp_path):
    path = tmp_path / "config-overrides.json"
    monkeypatch.setattr(config_module, "USER_CONFIG_OVERRIDE_FILE", path)
    save_user_config_overrides({"threads": 9})
    assert json.loads(path.read_text(encoding="utf-8")) == {"threads": 9}


def test_persistent_overrides_merge_without_losing_existing_values(tmp_path):
    path = tmp_path / "config-overrides.json"
    save_user_config_overrides({"max_vram_mb": 2200}, path)
    save_user_config_overrides({"threads": 8, "kv_cache_placement": "ram"}, path)

    stored = json.loads(path.read_text(encoding="utf-8"))
    assert stored == {"max_vram_mb": 2200, "threads": 8, "kv_cache_placement": "ram"}


def test_persistent_overrides_reject_invalid_or_internal_settings(tmp_path):
    path = tmp_path / "config-overrides.json"
    with pytest.raises(ValueError, match="cannot be persisted"):
        save_user_config_overrides({"project_root": "/tmp"}, path)
    with pytest.raises(ValueError):
        save_user_config_overrides({"max_vram_mb": -1}, path)
    assert not path.exists()


def test_invalid_update_does_not_replace_existing_override_file(tmp_path):
    path = tmp_path / "config-overrides.json"
    save_user_config_overrides({"max_vram_mb": 2200}, path)
    original = path.read_bytes()

    with pytest.raises(ValueError):
        save_user_config_overrides({"max_vram_mb": -1}, path)

    assert path.read_bytes() == original


def test_override_file_has_private_permissions(tmp_path):
    path = tmp_path / "private" / "config-overrides.json"
    save_user_config_overrides({"api_port": 9000}, path)

    assert path.stat().st_mode & 0o777 == 0o600
    assert path.parent.stat().st_mode & 0o777 == 0o700


def test_override_reader_rejects_symbolic_links(tmp_path):
    target = tmp_path / "target.json"
    target.write_text('{"threads": 8}', encoding="utf-8")
    link = tmp_path / "config-overrides.json"
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip("Symbolic links are unavailable on this platform")

    with pytest.raises(ValueError, match="symbolic link|regular file"):
        config_module._read_user_config_overrides(link)


def test_persistent_field_allowlist_excludes_internal_fields_but_allows_token_file_path():
    assert "max_vram_mb" in config_module._CONFIG_PERSISTENT_FIELDS
    assert "project_root" not in config_module._CONFIG_PERSISTENT_FIELDS
    assert "app_name" not in config_module._CONFIG_PERSISTENT_FIELDS
    assert "api_api_key_file" in config_module._CONFIG_PERSISTENT_FIELDS



def test_reset_selected_override_preserves_other_settings_and_is_idempotent(tmp_path):
    path = tmp_path / "config-overrides.json"
    save_user_config_overrides(
        {"max_vram_mb": 2200, "threads": 8, "model_directory": "/models/custom"},
        path,
    )

    result = config_module.reset_user_config_overrides(["threads"], path)

    assert result["reset"] == ["threads"]
    assert result["settings"] == {
        "max_vram_mb": 2200,
        "model_directory": "/models/custom",
    }
    assert json.loads(path.read_text(encoding="utf-8")) == result["settings"]

    repeated = config_module.reset_user_config_overrides(["threads"], path)
    assert repeated["reset"] == []
    assert repeated["settings"] == result["settings"]


def test_reset_last_override_removes_private_file(tmp_path):
    path = tmp_path / "config-overrides.json"
    save_user_config_overrides({"threads": 8}, path)

    result = config_module.reset_user_config_overrides(["threads"], path)

    assert result["reset"] == ["threads"]
    assert result["settings"] == {}
    assert not path.exists()


def test_reset_rejects_empty_or_internal_field_selection(tmp_path):
    path = tmp_path / "config-overrides.json"
    save_user_config_overrides({"threads": 8}, path)

    with pytest.raises(ValueError, match="must be selected"):
        config_module.reset_user_config_overrides([], path)
    with pytest.raises(ValueError, match="cannot be reset"):
        config_module.reset_user_config_overrides(["project_root"], path)

    assert json.loads(path.read_text(encoding="utf-8")) == {"threads": 8}



def test_config_inventory_marks_only_saved_persistent_overrides(monkeypatch, tmp_path):
    path = tmp_path / "config-overrides.json"
    monkeypatch.setattr(config_module, "USER_CONFIG_OVERRIDE_FILE", path)
    save_user_config_overrides({
        "threads": 8,
        "api_port": 9000,
        "api_api_key_file": str(tmp_path / "api-key"),
    }, path)

    inventory = {
        field["name"]: field
        for field in config_module.get_config_field_inventory()
    }

    assert inventory["threads"]["persisted"] is True
    assert inventory["api_port"]["persisted"] is True
    assert inventory["max_vram_mb"]["persisted"] is False
    assert inventory["project_root"]["persisted"] is False
    assert inventory["api_api_key_file"]["persisted"] is True
    assert inventory["api_api_key_file"]["persisted_value"] == str(tmp_path / "api-key")
    assert "token contents are never returned or rendered" in inventory["api_api_key_file"]["description"]



def test_shipped_context_management_defaults_are_managed():
    defaults = config_module.tomllib.loads(
        config_module.DEFAULT_CONFIG.read_text(encoding="utf-8")
    )
    assert defaults["context"]["management_mode"] == "managed"
    assert defaults["context"]["safety_margin_percent"] == 5.0
    assert defaults["context"]["history_retention"] == "maximum"
    assert defaults["context"]["protected_recent_turns"] == 0
    assert defaults["context"]["message_summaries_enabled"] is False


def test_context_management_mode_is_loaded_persisted_and_exposed_as_advanced_setting(
    monkeypatch, tmp_path
):
    base = tmp_path / "default.toml"
    base.write_text(
        '[context]\nmanagement_mode = "pass_through"\n',
        encoding="utf-8",
    )
    override = tmp_path / "user" / "config-overrides.json"
    monkeypatch.setattr(config_module, "DEFAULT_CONFIG", base)
    monkeypatch.setattr(config_module, "USER_CONFIG_OVERRIDE_FILE", override)

    save_user_config_overrides({
        "context_management_mode": "fail_closed",
        "context_safety_margin_percent": 7.5,
        "context_history_retention": "protect_recent",
        "context_protected_recent_turns": 3,
    }, override)
    loaded = load_config(base)
    assert loaded.context_management_mode == "fail_closed"
    assert loaded.context_safety_margin_percent == 7.5
    assert loaded.context_history_retention == "protect_recent"
    assert loaded.context_protected_recent_turns == 3

    inventory = {
        field["name"]: field
        for field in config_module.get_config_field_inventory()
    }
    setting = inventory["context_management_mode"]
    assert setting["group"] == "Context Management"
    assert setting["editable"] is False
    assert setting["disposition"] == "restart_required"
    assert setting["constraints"]["enum"] == ["fail_closed", "pass_through", "managed"]
    assert "returns the native candidate unchanged" in setting["description"]
    assert "oldest-first" in setting["description"]
    assert "shipped template defaults to managed" in setting["description"]
    assert "currently fails closed" not in setting["description"]

    margin = inventory["context_safety_margin_percent"]
    assert margin["group"] == "Context Management"
    assert margin["default"] == 5.0
    assert margin["constraints"]["minimum"] == 0.0
    assert margin["constraints"]["maximum"] == 100.0
    assert margin["disposition"] == "restart_required"
    assert "effective native per-slot context capacity" in margin["description"]

    retention = inventory["context_history_retention"]
    assert retention["default"] == "maximum"
    assert retention["constraints"]["enum"] == ["maximum", "protect_recent"]
    assert "oldest eligible complete" in retention["description"]
    protected = inventory["context_protected_recent_turns"]
    assert protected["default"] == 0
    assert protected["constraints"]["minimum"] == 0
    assert protected["constraints"]["maximum"] == 1000
    assert "newest completed canonical exchanges" in protected["description"]

    with pytest.raises(ValueError):
        save_user_config_overrides({"context_management_mode": "automatic"}, override)
    with pytest.raises(ValueError):
        save_user_config_overrides({"context_safety_margin_percent": 101}, override)
    with pytest.raises(ValueError):
        save_user_config_overrides({"context_safety_margin_percent": True}, override)
    with pytest.raises(ValueError):
        save_user_config_overrides({"context_history_retention": "summarize"}, override)
    with pytest.raises(ValueError):
        save_user_config_overrides({"context_protected_recent_turns": -1}, override)



def test_legacy_strategy4_config_names_migrate_to_dedicated_ipc(
    monkeypatch, tmp_path
):
    base = tmp_path / "default.toml"
    base.write_text(
        '[context]\nmanagement_mode = "managed"\n'
        'message_summaries_enabled = true\n'
        'summary_strategy4_enabled = true\n',
        encoding="utf-8",
    )
    override = tmp_path / "user" / "config-overrides.json"
    override.parent.mkdir(parents=True)
    override.write_text(
        json.dumps({"context_summary_strategy4_enabled": False}),
        encoding="utf-8",
    )
    monkeypatch.setattr(config_module, "DEFAULT_CONFIG", base)
    monkeypatch.setattr(config_module, "USER_CONFIG_OVERRIDE_FILE", override)

    # The legacy persisted override takes precedence over the legacy TOML key.
    loaded = load_config(base)
    assert loaded.context_dedicated_ipc_enabled is False

    # The legacy TOML key remains readable when no persisted override exists.
    override.unlink()
    assert load_config(base).context_dedicated_ipc_enabled is True

    # A subsequent save stores only the canonical field name.
    save_user_config_overrides(
        {"context_dedicated_ipc_enabled": True}, override
    )
    stored = json.loads(override.read_text(encoding="utf-8"))
    assert stored == {"context_dedicated_ipc_enabled": True}
    assert load_config(base).context_dedicated_ipc_enabled is True

    # Existing launch scripts using the old environment-variable name remain valid.
    monkeypatch.setenv("VRAMD_CONTEXT_SUMMARY_STRATEGY4_ENABLED", "false")
    assert load_config(base).context_dedicated_ipc_enabled is False
    monkeypatch.setenv("VRAMD_CONTEXT_DEDICATED_IPC_ENABLED", "true")
    assert load_config(base).context_dedicated_ipc_enabled is True


def test_message_summary_master_switch_loads_persists_and_is_described(
    monkeypatch, tmp_path
):
    base = tmp_path / "default.toml"
    base.write_text(
        '[context]\nmanagement_mode = "managed"\nmessage_summaries_enabled = true\ndedicated_ipc_enabled = true\n',
        encoding="utf-8",
    )
    override = tmp_path / "user" / "config-overrides.json"
    monkeypatch.setattr(config_module, "DEFAULT_CONFIG", base)
    monkeypatch.setattr(config_module, "USER_CONFIG_OVERRIDE_FILE", override)

    loaded = load_config(base)
    assert loaded.context_message_summaries_enabled is True
    assert loaded.context_dedicated_ipc_enabled is True

    save_user_config_overrides(
        {
            "context_message_summaries_enabled": False,
            "context_dedicated_ipc_enabled": False,
        },
        override,
    )
    reloaded = load_config(base)
    assert reloaded.context_message_summaries_enabled is False
    assert reloaded.context_dedicated_ipc_enabled is False

    setting = {
        item["name"]: item
        for item in config_module.get_config_field_inventory()
    }["context_message_summaries_enabled"]
    assert setting["group"] == "Context Management"
    assert setting["default"] is False
    assert setting["editable"] is False
    assert setting["disposition"] == "restart_required"
    assert "Disabling restores the full-history context path." in setting["description"]

    dedicated_ipc = {
        item["name"]: item
        for item in config_module.get_config_field_inventory()
    }["context_dedicated_ipc_enabled"]
    assert dedicated_ipc["group"] == "Context Management"
    assert dedicated_ipc["default"] is False
    assert dedicated_ipc["editable"] is False
    assert dedicated_ipc["disposition"] == "restart_required"
    assert "Dedicated IPC" in dedicated_ipc["description"] and "Tool-result" in dedicated_ipc["description"]
