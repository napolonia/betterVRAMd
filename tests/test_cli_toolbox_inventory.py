from __future__ import annotations

import json
from types import SimpleNamespace

from vramd.cli.main import main
from vramd.plugins.registry import PluginRegistry


def _install_toolbox_fixture(tmp_path, monkeypatch):
    config_root = tmp_path / "config"
    data_root = tmp_path / "data"
    plugin_data = tmp_path / "plugin-data"
    config_root.mkdir()
    data_root.mkdir()
    monkeypatch.setenv("XDG_CONFIG_HOME", str(config_root))
    monkeypatch.setenv("XDG_DATA_HOME", str(data_root))

    plugin_root = data_root / "bettervramd" / "plugins"
    plugin_root.mkdir(parents=True)
    package = plugin_root / "sample.search"
    package.mkdir()
    manifest = {
        "manifest_version": 1,
        "plugin": {
            "id": "sample.search",
            "name": "Sample Search",
            "version": "1.0.0",
        },
        "components": [{
            "id": "search",
            "type": "tool",
            "name": "Search",
            "description": "Search the web",
            "dependencies": [],
            "summary_enabled": True,
            "actions": [{
                "id": "query",
                "name": "Search",
                "description": "Search for a query",
                "permissions": ["network.search"],
            }],
        }],
    }
    (package / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    PluginRegistry().register_installation("sample.search", "1.0.0")

    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: SimpleNamespace(plugin_data_directory=plugin_data),
    )
    return plugin_data


def test_toolbox_help_lists_read_only_administration_groups(capsys):
    assert main(["toolbox", "--help"]) == 0
    output = capsys.readouterr().out
    assert "package" in output
    assert "manage" in output
    assert "integrations" in output
    assert "settings" in output


def test_toolbox_manage_list_and_components_are_read_only(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)
    (tmp_path / "data" / "bettervramd" / "plugins" / "unregistered-package").mkdir()

    assert main(["toolbox", "manage", "list"]) == 0
    listing = capsys.readouterr().out
    assert "Sample Search (sample.search) v1.0.0 [installed]" in listing
    assert "unregistered-package [orphan]" in listing
    assert "Live runtime state: not queried" in listing

    assert main(["toolbox", "manage", "components", "sample.search"]) == 0
    components = capsys.readouterr().out
    assert "Search (sample.search/search) [tool]" in components
    assert "Depends on: none" in components
    assert "Live dependency readiness: not queried" in components


def test_toolbox_manage_show_reports_package_metadata(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)

    assert main(["toolbox", "manage", "show", "sample.search"]) == 0
    output = capsys.readouterr().out
    assert "Sample Search (sample.search)" in output
    assert "Version: 1.0.0" in output
    assert "Search [tool]" in output


def test_toolbox_integrations_list_handles_empty_inventory(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)

    assert main(["toolbox", "integrations", "list"]) == 0
    output = capsys.readouterr().out
    assert "No configured Integration instances found." in output


def test_toolbox_settings_show_reads_shared_tool_preferences(tmp_path, monkeypatch, capsys):
    plugin_data = _install_toolbox_fixture(tmp_path, monkeypatch)

    from vramd.plugins.configuration import PluginConfigStore
    from vramd.plugins.tool_availability import ToolAvailabilityStore
    from vramd.plugins.tool_summary_preferences import ToolSummaryPreferenceStore

    PluginConfigStore().set_config(
        "sample.search",
        {"bettervramd_auto_start_tools": {"search": True}},
    )
    availability = ToolAvailabilityStore(plugin_data / "tool-availability.sqlite3")
    availability.set_auto_start_enabled(True)
    availability.set_global("sample.search", "search", True, "default")
    availability.set_any_chat_authorized("sample.search", "search", True, "default")
    summary = ToolSummaryPreferenceStore(plugin_data / "tool-summary-preferences.sqlite3")
    summary.set_override("sample.search", "search", False)

    # The installed_at identity is stable for the lifetime of this installation.
    entry = PluginRegistry().get_entry("sample.search")
    availability.set_global("sample.search", "search", True, entry.installed_at)
    availability.set_any_chat_authorized("sample.search", "search", True, entry.installed_at)

    assert main(["toolbox", "settings", "show"]) == 0
    output = capsys.readouterr().out
    assert "Global Tool Auto-start: enabled" in output
    assert "Search (sample.search/search)" in output
    assert "Global availability: enabled" in output
    assert "Auto-start: enabled" in output
    assert "Any-chat authorization: enabled" in output
    assert "Tool-result summary: disabled (effective disabled)" in output
    assert "Global package-runtime sandbox defaults:" in output


def test_toolbox_integrations_requires_plugin_and_component_filters(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)

    assert main([
        "toolbox", "integrations", "list", "--plugin", "sample.search"
    ]) == 1
    error = capsys.readouterr().err
    assert "Specify both --plugin and --component" in error
