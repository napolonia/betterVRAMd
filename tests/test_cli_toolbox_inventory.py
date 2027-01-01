from __future__ import annotations

import json
import sys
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


def _mock_package_runtime_status(
    monkeypatch, plugin_id, *, state="stopped", cleanup_pending=False,
    package_runtime=True, include_runtime=True,
):
    def get(_self, path):
        if path == "/v1/plugins":
            manifest = {"runtime": {}} if package_runtime else {"components": []}
            return [{"id": plugin_id, "status": "installed", "manifest": manifest}]
        if path == "/v1/plugins/runtime":
            plugins = {}
            if include_runtime:
                plugins[plugin_id] = {
                    "state": state,
                    "cleanup_pending": cleanup_pending,
                }
            return {"plugins": plugins}
        raise AssertionError(f"Unexpected runtime status path: {path}")

    monkeypatch.setattr(ToolboxRuntimeStatusClient, "get", get)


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
    assert "Readiness: unknown (component readiness is owned by the active runtime service" in components


def test_toolbox_manage_show_reports_package_metadata(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)

    assert main(["toolbox", "manage", "show", "sample.search"]) == 0
    output = capsys.readouterr().out
    assert "Sample Search (sample.search)" in output
    assert "Version: 1.0.0" in output
    assert "Search [tool]" in output


def test_toolbox_integrations_list_handles_empty_inventory(monkeypatch, capsys):
    owner = SimpleNamespace(
        list_integration_instances=lambda *_args: {"data": [], "readiness": None}
    )
    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", lambda: owner)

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



def test_toolbox_manage_components_do_not_query_webui_runtime(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        ToolboxRuntimeStatusClient,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Standalone inventory must not query the WebUI API")
        ),
    )

    assert main(["toolbox", "manage", "components", "sample.search"]) == 0
    output = capsys.readouterr().out
    assert "Readiness: unknown (component readiness is owned by the active runtime service)" in output


def test_toolbox_manage_list_does_not_query_webui_runtime(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)
    monkeypatch.setattr(
        ToolboxRuntimeStatusClient,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("Standalone inventory must not query the WebUI API")
        ),
    )

    assert main(["toolbox", "manage", "list"]) == 0
    output = capsys.readouterr().out
    assert "Live runtime state: not queried" in output
    assert "sample.search: running" not in output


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



def test_toolbox_manage_install_command_uses_local_package_service(tmp_path, monkeypatch, capsys):
    package = tmp_path / "sample.bvrplugin"
    package.write_bytes(b"sample")
    observed = {}

    class LocalPackageService:
        def recover(self):
            observed["recovered"] = True
            return []

        def install_package(self, path, *, progress_callback=None):
            observed["path"] = path
            observed["progress_callback"] = progress_callback
            if progress_callback is not None:
                progress_callback("Preparing local transaction")
            return {
                "id": "sample.search",
                "version": "1.0.0",
                "status": "installed",
            }

    monkeypatch.setattr(
        "vramd.cli.toolbox.PackageManagementService",
        LocalPackageService,
    )
    monkeypatch.setattr(
        ToolboxRuntimeStatusClient,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            AssertionError("CLI installation must not call the WebUI API")
        ),
    )

    assert main(["toolbox", "manage", "install", str(package), "--quiet"]) == 0
    output = capsys.readouterr()
    assert observed["recovered"] is True
    assert observed["path"] == package
    assert observed["progress_callback"] is not None
    assert "Plugin sample.search v1.0.0: installed." in output.out
    assert output.err == ""



def test_toolbox_api_client_updates_package_through_active_api(tmp_path, monkeypatch):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement-package")
    config = SimpleNamespace(
        api_enabled=True,
        api_host="0.0.0.0",
        api_port=8765,
        api_authentication=False,
    )
    observed = {}

    class Response:
        def read(self):
            return b'{"data":{"id":"sample.search","version":"2.0.0","status":"updated","cleanup_pending":false}}'

        def close(self):
            observed["closed"] = True

    class Opener:
        def open(self, request, timeout):
            observed["url"] = request.full_url
            observed["method"] = request.get_method()
            observed["payload"] = json.loads(request.data.decode("utf-8"))
            observed["timeout"] = timeout
            return Response()

    monkeypatch.setattr("urllib.request.build_opener", lambda *handlers: Opener())
    result = ToolboxAPIClient(config).update_package("sample.search", package)

    assert result == {
        "id": "sample.search",
        "version": "2.0.0",
        "status": "updated",
        "cleanup_pending": False,
    }
    assert observed["url"] == "http://127.0.0.1:8765/v1/plugins/sample.search/package"
    assert observed["method"] == "PUT"
    assert observed["payload"]["package_base64"] == "cmVwbGFjZW1lbnQtcGFja2FnZQ=="
    assert observed["timeout"] == 120.0
    assert observed["closed"] is True


def test_toolbox_api_client_uninstalls_with_explicit_data_policy(monkeypatch):
    config = SimpleNamespace(
        api_enabled=True,
        api_host="127.0.0.1",
        api_port=8765,
        api_authentication=False,
    )
    observed = {}

    class Response:
        def read(self):
            return b'{"data":{"id":"mock.integration.tool","status":"removed","cleanup_pending":false,"data_policy":"retain"}}'

        def close(self):
            observed["closed"] = True

    class Opener:
        def open(self, request, timeout):
            observed["url"] = request.full_url
            observed["method"] = request.get_method()
            observed["payload"] = json.loads(request.data.decode("utf-8"))
            return Response()

    monkeypatch.setattr("urllib.request.build_opener", lambda *handlers: Opener())
    result = ToolboxAPIClient(config).uninstall_package(
        "mock.integration.tool", data_policy="retain"
    )

    assert result["status"] == "removed"
    assert result["data_policy"] == "retain"
    assert observed["url"] == "http://127.0.0.1:8765/v1/plugins/mock.integration.tool"
    assert observed["method"] == "DELETE"
    assert observed["payload"] == {"data_policy": "retain"}
    assert observed["closed"] is True


def test_toolbox_manage_update_requires_confirmation_and_reports_result(monkeypatch, tmp_path, capsys):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda _prompt: "yes")
    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: SimpleNamespace(api_enabled=True),
    )
    _mock_package_runtime_status(
        monkeypatch, "sample.search", state="running", package_runtime=True
    )
    observed = {}
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxAPIClient.update_package",
        lambda self, plugin_id, package_path: observed.update(
            plugin_id=plugin_id, package_path=package_path
        ) or {
            "id": plugin_id, "version": "2.0.0", "status": "updated",
            "cleanup_pending": False,
        },
    )

    assert main([
        "toolbox", "manage", "update", "sample.search", str(package)
    ]) == 0
    assert observed == {"plugin_id": "sample.search", "package_path": package}
    assert "Plugin sample.search v2.0.0: updated." in capsys.readouterr().out


def test_toolbox_manage_uninstall_requires_typed_confirmation_for_delete_data(
    monkeypatch, capsys
):
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(
        "builtins.input", lambda prompt: "mock.integration.tool"
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: SimpleNamespace(api_enabled=True),
    )
    _mock_package_runtime_status(monkeypatch, "mock.integration.tool", state="stopped")
    observed = {}
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxAPIClient.uninstall_package",
        lambda self, plugin_id, data_policy="retain": observed.update(
            plugin_id=plugin_id, data_policy=data_policy
        ) or {
            "id": plugin_id, "status": "removed_cleanup_pending",
            "cleanup_pending": True, "cleanup_name": "mock.integration.tool",
            "data_policy": data_policy,
        },
    )

    assert main([
        "toolbox", "manage", "uninstall", "mock.integration.tool", "--delete-data"
    ]) == 0
    assert observed == {
        "plugin_id": "mock.integration.tool", "data_policy": "delete"
    }
    output = capsys.readouterr().out
    assert "Data policy: delete." in output
    assert "cleanup is pending" in output


def test_toolbox_manage_uninstall_cancel_does_not_call_api(monkeypatch, capsys):
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda _prompt: "no")
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxAPIClient.uninstall_package",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("API must not be called")),
    )

    assert main([
        "toolbox", "manage", "uninstall", "sample.search", "--keep-data"
    ]) == 1
    assert "Uninstall cancelled." in capsys.readouterr().out



def test_toolbox_manage_update_and_uninstall_help(capsys):
    assert main(["toolbox", "manage", "update", "--help"]) == 0
    update_help = capsys.readouterr().out
    assert "PLUGIN" in update_help
    assert "PACKAGE_FILE" in update_help
    assert "--yes" in update_help

    assert main(["toolbox", "manage", "uninstall", "--help"]) == 0
    uninstall_help = capsys.readouterr().out
    assert "--keep-data" in uninstall_help
    assert "--delete-data" in uninstall_help
    assert "--yes" in uninstall_help


def test_toolbox_manage_uninstall_fails_closed_without_terminal_or_yes(
    monkeypatch, capsys
):
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: False))
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxAPIClient.uninstall_package",
        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("API must not be called")),
    )

    assert main([
        "toolbox", "manage", "uninstall", "sample.search", "--delete-data"
    ]) == 1
    assert "requires confirmation" in capsys.readouterr().err



def test_toolbox_manage_update_refuses_transitioning_or_cleanup_pending_runtime(
    monkeypatch, capsys, tmp_path
):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement")
    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: SimpleNamespace(api_enabled=True),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxAPIClient.update_package",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Update API must not be called when preflight blocks")
        ),
    )

    for state, cleanup_pending, expected in (
        ("starting", False, "runtime is starting"),
        ("stopping", False, "runtime is stopping"),
        ("running", True, "runtime cleanup is pending"),
    ):
        _mock_package_runtime_status(
            monkeypatch, "sample.search", state=state,
            cleanup_pending=cleanup_pending,
        )
        assert main([
            "toolbox", "manage", "update", "sample.search", str(package), "--yes"
        ]) == 1
        assert expected in capsys.readouterr().err


def test_toolbox_manage_uninstall_requires_stopped_runtime_and_no_pending_cleanup(
    monkeypatch, capsys
):
    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: SimpleNamespace(api_enabled=True),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxAPIClient.uninstall_package",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Uninstall API must not be called when preflight blocks")
        ),
    )

    for state, cleanup_pending, expected in (
        ("running", False, "runtime is running"),
        ("starting", False, "runtime is starting"),
        ("stopping", False, "runtime is stopping"),
        ("failed", False, "runtime is failed"),
        ("stopped", True, "runtime cleanup is pending"),
    ):
        _mock_package_runtime_status(
            monkeypatch, "sample.search", state=state,
            cleanup_pending=cleanup_pending,
        )
        assert main([
            "toolbox", "manage", "uninstall", "sample.search", "--yes"
        ]) == 1
        assert expected in capsys.readouterr().err


def test_toolbox_package_preflight_fails_closed_when_component_runtime_is_missing(
    monkeypatch, capsys
):
    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: SimpleNamespace(api_enabled=True),
    )
    _mock_package_runtime_status(
        monkeypatch, "sample.integration", package_runtime=False, include_runtime=False
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxAPIClient.uninstall_package",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Uninstall API must not be called without authoritative state")
        ),
    )

    assert main([
        "toolbox", "manage", "uninstall", "sample.integration", "--yes"
    ]) == 1
    assert "could not determine the live runtime state" in capsys.readouterr().err


def test_toolbox_package_preflight_fails_closed_when_api_is_unavailable(
    monkeypatch, capsys
):
    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: SimpleNamespace(api_enabled=True),
    )
    monkeypatch.setattr(
        ToolboxRuntimeStatusClient,
        "get",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(
            RuntimeError("API unavailable")
        ),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxAPIClient.update_package",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            AssertionError("Update API must not be called without live state")
        ),
    )

    assert main([
        "toolbox", "manage", "update", "sample.search", "package.bvrplugin", "--yes"
    ]) == 1
    assert "API unavailable" in capsys.readouterr().err


def test_toolbox_manage_list_runs_local_package_recovery_first(
    tmp_path, monkeypatch, capsys
):
    _install_toolbox_fixture(tmp_path, monkeypatch)
    calls = []

    monkeypatch.setattr(
        "vramd.cli.toolbox.PackageManagementService.recover",
        lambda _self: calls.append("recover") or [],
    )

    assert main(["toolbox", "manage", "list"]) == 0
    assert calls == ["recover"]
    assert "Sample Search (sample.search)" in capsys.readouterr().out


def test_toolbox_integrations_list_and_show_use_runtime_owner(monkeypatch, capsys):
    from vramd.cli.toolbox import handle_integrations_list
    calls = []
    record = {
        "plugin_id": "sample.integration",
        "component_id": "provider",
        "instance_id": "personal",
        "integration_type": "sample.provider",
        "adapter_type": "mcp.stdio",
        "enabled": True,
        "config": {"endpoint": "https://example.test"},
        "config_valid": True,
        "config_needs_migration": False,
        "config_issues": [],
    }

    class Owner:
        def list_integration_instances(self, plugin_id=None, component_id=None):
            calls.append(("list", plugin_id, component_id))
            return {"data": [record], "readiness": {
                "status": "ready", "error": None,
            }}

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", Owner)
    assert main(["toolbox", "integrations", "list", "--plugin", "sample.integration",
                 "--component", "provider"]) == 0
    output = capsys.readouterr().out
    assert "sample.integration/provider/personal" in output
    assert "Configuration: valid" in output
    assert "Component readiness: ready" in output
    assert calls == [("list", "sample.integration", "provider")]

    assert main(["toolbox", "integrations", "show",
                 "sample.integration/provider/personal"]) == 0
    output = capsys.readouterr().out
    assert "https://example.test" in output
    assert "Credential values and bindings are not displayed." in output


def test_toolbox_integrations_add_and_update_use_owner_and_preserve_unmodified_fields(
    tmp_path, monkeypatch, capsys
):
    from vramd.cli.toolbox import ToolboxRuntimeStatusUnavailable
    calls = []
    record = {
        "plugin_id": "sample.integration",
        "component_id": "provider",
        "instance_id": "personal",
        "enabled": True,
        "config": {"endpoint": "https://old.example", "region": "eu"},
    }

    class Owner:
        def create_integration_instance(self, *args):
            calls.append(("create", *args))
            return {"enabled": args[-1]}

        def list_integration_instances(self, plugin_id, component_id):
            return {"data": [record], "readiness": {"status": "ready"}}

        def update_integration_instance(self, *args):
            calls.append(("update", *args))
            return {"enabled": args[-1]}

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", Owner)
    config_path = tmp_path / "integration.json"
    config_path.write_text(json.dumps({"endpoint": "https://new.example"}), encoding="utf-8")

    assert main([
        "toolbox", "integrations", "add", "sample.integration/provider",
        "--instance", "personal", "--config-file", str(config_path), "--disabled",
    ]) == 0
    assert calls[0] == (
        "create", "sample.integration", "provider", "personal",
        {"endpoint": "https://new.example"}, False,
    )
    capsys.readouterr()

    assert main([
        "toolbox", "integrations", "update", "sample.integration/provider/personal",
        "--config-file", str(config_path), "--disable",
    ]) == 0
    assert calls[1] == (
        "update", "sample.integration", "provider", "personal",
        {"endpoint": "https://new.example"}, False,
    )


def test_toolbox_integrations_enable_disable_and_remove_use_owner(monkeypatch, capsys):
    calls = []
    record = {
        "plugin_id": "sample.integration", "component_id": "provider",
        "instance_id": "personal", "enabled": False,
        "config": {"endpoint": "https://example.test"},
    }

    class Owner:
        def list_integration_instances(self, plugin_id, component_id):
            return {"data": [record], "readiness": None}

        def update_integration_instance(self, *args):
            calls.append(("update", *args))
            return {"enabled": args[-1]}

        def remove_integration_instance(self, *args):
            calls.append(("remove", *args))
            return {"removed": True}

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", Owner)
    reference = "sample.integration/provider/personal"
    assert main(["toolbox", "integrations", "enable", reference]) == 0
    capsys.readouterr()
    assert main(["toolbox", "integrations", "disable", reference]) == 0
    capsys.readouterr()
    assert main(["toolbox", "integrations", "remove", reference]) == 0
    assert calls == [
        ("update", "sample.integration", "provider", "personal",
         {"endpoint": "https://example.test"}, True),
        ("update", "sample.integration", "provider", "personal",
         {"endpoint": "https://example.test"}, False),
        ("remove", "sample.integration", "provider", "personal"),
    ]


def test_toolbox_integrations_reject_invalid_reference_and_non_object_config(
    tmp_path, monkeypatch, capsys
):
    from vramd.cli.toolbox import _runtime_owner
    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: (_ for _ in ()).throw(AssertionError("owner must not be contacted")),
    )
    assert main(["toolbox", "integrations", "remove", "not-a-reference"]) == 1
    assert "PLUGIN/COMPONENT/INSTANCE" in capsys.readouterr().err

    config_path = tmp_path / "invalid.json"
    config_path.write_text("[]", encoding="utf-8")
    assert main([
        "toolbox", "integrations", "add", "sample.integration/provider",
        "--instance", "personal", "--config-file", str(config_path),
    ]) == 1
    assert "JSON object" in capsys.readouterr().err


def test_toolbox_integrations_defaults_list_uses_runtime_owner(monkeypatch, capsys):
    records = [{
        "tool": {
            "plugin_id": "sample.search", "component_id": "search",
            "status": "ready",
        },
        "integration": {
            "plugin_id": "sample.provider", "component_id": "web",
            "status": "ready",
        },
        "instances": [{"instance_id": "personal", "enabled": True}],
        "global_selection": {
            "status": "selected", "instance_id": "personal",
            "source": "global", "error": None,
        },
    }]
    calls = []

    class Owner:
        def list_global_integration_selections(self):
            calls.append("list")
            return {"data": records}

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", Owner)
    assert main(["toolbox", "integrations", "defaults", "list"]) == 0
    output = capsys.readouterr().out
    assert "sample.search/search -> sample.provider/web" in output
    assert "Global default: selected/personal [source: global]" in output
    assert calls == ["list"]


def test_toolbox_integrations_defaults_set_and_clear_use_runtime_owner(monkeypatch, capsys):
    calls = []

    class Owner:
        def set_global_integration_selection(self, *args):
            calls.append(("set", *args))
            return {"saved": True, "instance_id": args[-1], "source": "global"}

        def clear_global_integration_selection(self, *args):
            calls.append(("clear", *args))
            return {"cleared": True}

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", Owner)
    assert main([
        "toolbox", "integrations", "defaults", "set",
        "sample.search/search", "sample.provider/web", "personal",
    ]) == 0
    assert "Set global default" in capsys.readouterr().out
    assert main([
        "toolbox", "integrations", "defaults", "clear",
        "sample.search/search", "sample.provider/web",
    ]) == 0
    assert "Cleared" in capsys.readouterr().out
    assert calls == [
        ("set", "sample.search", "search", "sample.provider", "web", "personal"),
        ("clear", "sample.search", "search", "sample.provider", "web"),
    ]


def test_toolbox_integrations_defaults_reject_malformed_references_before_owner(
    monkeypatch, capsys
):
    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: (_ for _ in ()).throw(AssertionError("owner must not be contacted")),
    )
    assert main([
        "toolbox", "integrations", "defaults", "set",
        "bad-reference", "sample.provider/web", "personal",
    ]) == 1
    assert "PLUGIN/COMPONENT" in capsys.readouterr().err


def test_toolbox_settings_mutations_use_runtime_owner_and_require_any_chat_confirmation(
    monkeypatch, capsys
):
    calls = []
    owner = SimpleNamespace(
        set_auto_start_enabled=lambda enabled: calls.append(("master", enabled))
        or {"auto_start_enabled": enabled},
        set_tool_global_availability=lambda plugin, component, enabled:
            calls.append(("availability", plugin, component, enabled))
            or {"global_enabled": enabled},
        set_tool_auto_start_preference=lambda plugin, component, enabled:
            calls.append(("auto-start", plugin, component, enabled))
            or {"auto_start": enabled},
        set_tool_summary_preference=lambda plugin, component, enabled:
            calls.append(("summary", plugin, component, enabled))
            or {"summary_enabled": enabled},
        set_tool_any_chat_authorization=lambda plugin, component, enabled:
            calls.append(("any-chat", plugin, component, enabled))
            or {"any_chat_authorized": enabled},
    )
    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", lambda: owner)

    assert main(["toolbox", "settings", "auto-start", "enable"]) == 0
    assert main([
        "toolbox", "settings", "tool", "availability", "disable",
        "sample.search/search",
    ]) == 0
    assert main([
        "toolbox", "settings", "tool", "auto-start", "enable",
        "sample.search/search",
    ]) == 0
    assert main([
        "toolbox", "settings", "tool", "summary", "default",
        "sample.search/search",
    ]) == 0
    assert main([
        "toolbox", "settings", "tool", "any-chat", "authorize",
        "sample.search/search", "--confirm",
    ]) == 0
    output = capsys.readouterr().out
    assert "WARNING: any-chat authorization" in output

    assert main([
        "toolbox", "settings", "tool", "any-chat", "revoke",
        "sample.search/search",
    ]) == 0
    assert calls == [
        ("master", True),
        ("availability", "sample.search", "search", False),
        ("auto-start", "sample.search", "search", True),
        ("summary", "sample.search", "search", None),
        ("any-chat", "sample.search", "search", True),
        ("any-chat", "sample.search", "search", False),
    ]


def test_toolbox_settings_any_chat_authorization_requires_explicit_confirmation(
    monkeypatch, capsys
):
    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: (_ for _ in ()).throw(AssertionError("must not connect without confirmation")),
    )
    assert main([
        "toolbox", "settings", "tool", "any-chat", "authorize",
        "sample.search/search",
    ]) == 2
    assert "--confirm" in capsys.readouterr().err


def test_toolbox_tool_config_show_reads_through_runtime_owner(capsys, monkeypatch):
    calls = []
    owner = SimpleNamespace(
        get_plugin_config=lambda plugin_id: calls.append(plugin_id) or {
            "endpoint": "https://example.invalid",
            "bettervramd_auto_start_tools": {"search": True},
        }
    )
    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", lambda: owner)

    assert main([
        "toolbox", "settings", "tool", "config", "show", "sample.search/search"
    ]) == 0
    output = capsys.readouterr().out
    assert '"endpoint": "https://example.invalid"' in output
    assert '"bettervramd_auto_start_tools"' in output
    assert calls == ["sample.search"]


def test_toolbox_tool_config_set_merges_patch_and_preserves_reserved_fields(
    tmp_path, monkeypatch, capsys
):
    config_file = tmp_path / "settings.json"
    config_file.write_text(
        '{"endpoint":"https://new.example.invalid","timeout":30}',
        encoding="utf-8",
    )
    calls = []
    current = {
        "endpoint": "https://old.example.invalid",
        "unrelated_setting": "keep-me",
        "bettervramd_auto_start_tools": {"search": True},
        "other_host_field": {"preserve": True},
    }

    class Owner:
        def get_plugin_config(self, plugin_id):
            calls.append(("get", plugin_id))
            return dict(current)

        def set_plugin_config(self, plugin_id, config):
            calls.append(("set", plugin_id, config))
            return config

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", Owner)

    assert main([
        "toolbox", "settings", "tool", "config", "set",
        "sample.search/search", str(config_file),
    ]) == 0
    output = capsys.readouterr().out
    assert "unrelated and host-managed settings were preserved" in output
    assert calls == [
        ("get", "sample.search"),
        ("set", "sample.search", {
            "endpoint": "https://new.example.invalid",
            "timeout": 30,
            "unrelated_setting": "keep-me",
            "bettervramd_auto_start_tools": {"search": True},
            "other_host_field": {"preserve": True},
        }),
    ]


def test_toolbox_tool_config_rejects_non_object_patch_before_owner(
    tmp_path, monkeypatch, capsys
):
    config_file = tmp_path / "settings.json"
    config_file.write_text('["not", "an", "object"]', encoding="utf-8")
    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: (_ for _ in ()).throw(AssertionError("owner must not be contacted")),
    )

    assert main([
        "toolbox", "settings", "tool", "config", "set",
        "sample.search/search", str(config_file),
    ]) == 1
    assert "must contain a JSON object" in capsys.readouterr().err
