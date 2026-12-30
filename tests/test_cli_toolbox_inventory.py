from __future__ import annotations

import json
import urllib.request
from types import SimpleNamespace

from vramd.cli.main import main
from vramd.cli.toolbox import ToolboxAPIClient, ToolboxRuntimeStatusClient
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
    assert "Readiness: unknown (the HTTP API is disabled" in components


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



def test_toolbox_manage_components_uses_active_api_readiness(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxReadOnlyService.live_component_statuses",
        lambda self: ({
            ("sample.search", "search"): {
                "plugin_id": "sample.search",
                "component_id": "search",
                "status": "ready",
                "error": None,
            }
        }, None),
    )

    assert main(["toolbox", "manage", "components", "sample.search"]) == 0
    output = capsys.readouterr().out
    assert "Readiness: ready" in output
    assert "Readiness: unknown" not in output


def test_toolbox_manage_list_uses_active_api_runtime_snapshot(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxReadOnlyService.live_data",
        lambda self, path: ({
            "plugins": {"sample.search": {"state": "running"}}
        }, None) if path == "/v1/plugins/runtime" else (None, "unexpected endpoint"),
    )

    assert main(["toolbox", "manage", "list"]) == 0
    output = capsys.readouterr().out
    assert "Live runtime state (active application API):" in output
    assert "sample.search: running" in output


def test_runtime_status_client_uses_configured_api_and_bearer_token(tmp_path, monkeypatch):
    token_file = tmp_path / "api-token"
    token_file.write_text("test-secret-token", encoding="utf-8")
    config = SimpleNamespace(
        api_enabled=True,
        api_host="0.0.0.0",
        api_port=8765,
        api_authentication=True,
        api_api_key_file=token_file,
    )
    observed = {}

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def read(self):
            return b'{"data":{"plugins":{"sample.search":{"state":"running"}}}}'

    class Opener:
        def open(self, request, timeout):
            observed["url"] = request.full_url
            observed["authorization"] = request.get_header("Authorization")
            observed["timeout"] = timeout
            return Response()

    def fake_build_opener(*handlers):
        observed["proxy_disabled"] = any(
            isinstance(handler, urllib.request.ProxyHandler)
            and handler.proxies == {}
            for handler in handlers
        )
        return Opener()

    monkeypatch.setattr("urllib.request.build_opener", fake_build_opener)

    result = ToolboxRuntimeStatusClient(config).get("/v1/plugins/runtime")

    assert result == {"plugins": {"sample.search": {"state": "running"}}}
    assert observed == {
        "url": "http://127.0.0.1:8765/v1/plugins/runtime",
        "authorization": "Bearer test-secret-token",
        "timeout": 1.5,
        "proxy_disabled": True,
    }



def test_toolbox_api_client_streams_package_install_progress_and_result(tmp_path, monkeypatch):
    package = tmp_path / "sample.bvrplugin"
    package.write_bytes(b"sample-package-bytes")
    config = SimpleNamespace(
        api_enabled=True,
        api_host="0.0.0.0",
        api_port=8765,
        api_authentication=True,
        api_api_key_file=tmp_path / "api-token",
    )
    config.api_api_key_file.write_text("install-token", encoding="utf-8")
    observed = {}
    frames = [
        b"event: progress\\n",
        b'data: {"message":"Preparing transaction"}\\n',
        b"\\n",
        b"event: complete\\n",
        b'data: {"data":{"id":"sample.search","version":"1.0.0","status":"installed"}}\\n',
        b"\\n",
    ]

    class Response:
        headers = {"Content-Type": "text/event-stream; charset=utf-8"}

        def __init__(self):
            self.lines = iter(frames)
            self.closed = False

        def readline(self):
            return next(self.lines, b"")

        def close(self):
            self.closed = True

    response = Response()

    class Opener:
        def open(self, request, timeout):
            observed["url"] = request.full_url
            observed["method"] = request.get_method()
            observed["headers"] = dict(request.header_items())
            observed["payload"] = json.loads(request.data.decode("utf-8"))
            observed["timeout"] = timeout
            return response

    def fake_build_opener(*handlers):
        observed["proxy_disabled"] = any(
            isinstance(handler, urllib.request.ProxyHandler)
            and handler.proxies == {}
            for handler in handlers
        )
        return Opener()

    monkeypatch.setattr("urllib.request.build_opener", fake_build_opener)
    progress = []
    result = ToolboxAPIClient(config).install_package(
        package, progress_callback=progress.append
    )

    assert result == {
        "id": "sample.search",
        "version": "1.0.0",
        "status": "installed",
    }
    assert progress == ["Preparing transaction"]
    assert response.closed is True
    assert observed["url"] == "http://127.0.0.1:8765/v1/plugins/install/stream"
    assert observed["method"] == "POST"
    assert observed["headers"]["Accept"] == "text/event-stream"
    assert observed["headers"]["Authorization"] == "Bearer install-token"
    assert observed["payload"]["package_base64"] == "c2FtcGxlLXBhY2thZ2UtYnl0ZXM="
    assert observed["timeout"] == 120.0
    assert observed["proxy_disabled"] is True


def test_toolbox_api_client_does_not_report_incomplete_install_as_success(tmp_path, monkeypatch):
    package = tmp_path / "sample.bvrplugin"
    package.write_bytes(b"sample")

    class Response:
        headers = {"Content-Type": "text/event-stream"}

        def __init__(self):
            self.lines = iter([
                b"event: progress\\n",
                b'data: {"message":"Started"}\\n',
                b"\\n",
            ])

        def readline(self):
            return next(self.lines, b"")

        def close(self):
            pass

    class Opener:
        def open(self, request, timeout):
            return Response()

    monkeypatch.setattr(
        "urllib.request.build_opener",
        lambda *handlers: Opener(),
    )
    config = SimpleNamespace(
        api_enabled=True,
        api_host="127.0.0.1",
        api_port=8765,
        api_authentication=False,
    )

    from vramd.cli.toolbox import ToolboxRuntimeStatusUnavailable
    import pytest

    with pytest.raises(ToolboxRuntimeStatusUnavailable, match="before completion"):
        ToolboxAPIClient(config).install_package(package)


def test_toolbox_manage_install_command_reports_success(tmp_path, monkeypatch, capsys):
    package = tmp_path / "sample.bvrplugin"
    package.write_bytes(b"sample")
    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: SimpleNamespace(api_enabled=True),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxAPIClient.install_package",
        lambda self, path, progress_callback=None: {
            "id": "sample.search",
            "version": "1.0.0",
            "status": "installed",
        },
    )

    assert main(["toolbox", "manage", "install", str(package), "--quiet"]) == 0
    output = capsys.readouterr()
    assert "Plugin sample.search v1.0.0: installed." in output.out
    assert output.err == ""
