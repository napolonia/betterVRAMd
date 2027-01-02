from __future__ import annotations

import importlib
import json
import sys
from types import SimpleNamespace

from vramd.cli.main import main
from vramd.plugins.registry import PluginRegistry

import pytest


@pytest.fixture(autouse=True)
def _avoid_real_runtime_owner_process_in_cli_unit_tests(monkeypatch):
    cli_main = importlib.import_module("vramd.cli.main")

    class Manager:
        def __init__(self):
            self.registered = []

        def register_component(self, name, component):
            self.registered.append((name, component))

    def run_with_manager(operation, manager=None, **kwargs):
        active_manager = manager or Manager()
        configure_manager = kwargs.get("configure_manager")
        if configure_manager is not None:
            active_manager._toolbox_runtime_owner_process_component = None
            configure_manager(active_manager)
        try:
            return operation(active_manager)
        except Exception as exc:
            from vramd.cli.execution import report_error
            report_error(exc, False)
            return 1

    monkeypatch.setattr(cli_main, "run_with_manager", run_with_manager)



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
    assert "Installed packages:" in listing
    assert "  Sample Search (sample.search) v1.0.0 [installed]" in listing
    assert "Unregistered directories:" in listing
    assert "  unregistered-package [orphan]" in listing
    assert "Live runtime: not queried (standalone CLI inventory does not attach to a runtime owner)." in listing

    assert main(["toolbox", "manage", "components", "sample.search"]) == 0
    components = capsys.readouterr().out
    assert "Search (sample.search/search) [tool]" in components
    assert "Depends on: none" in components
    assert "Live readiness: not queried (component readiness is owned by the active runtime service)." in components
    assert "Declared components:" in components
    assert "    Depends on: none" in components
    assert "    Live readiness:" not in components


def test_toolbox_manage_show_reports_package_metadata(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)

    assert main(["toolbox", "manage", "show", "sample.search"]) == 0
    output = capsys.readouterr().out
    assert "Package: Sample Search (sample.search)" in output
    assert "  Version: 1.0.0" in output
    assert "Declared components:" in output
    assert "  Search [tool]" in output
    assert "    Depends on:" not in output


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
    assert main(["toolbox", "manage", "components", "sample.search"]) == 0
    output = capsys.readouterr().out
    assert "Live readiness: not queried (component readiness is owned by the active runtime service)." in output
    assert "    Live readiness:" not in output


def test_toolbox_manage_components_explains_unqueried_readiness_once(
    tmp_path, monkeypatch, capsys
):
    from types import SimpleNamespace

    _install_toolbox_fixture(tmp_path, monkeypatch)
    components = tuple(
        SimpleNamespace(
            component_name=f"Component {index}",
            ref=SimpleNamespace(
                plugin_id="sample.search",
                component_id=f"component-{index}",
            ),
            component_type="tool",
            dependencies=(),
        )
        for index in (1, 2)
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxReadOnlyService.components",
        lambda _self, _plugin_id=None: components,
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.ToolboxReadOnlyService.live_component_statuses",
        lambda _self: ({}, "component readiness is owned by the active runtime service"),
    )

    assert main(["toolbox", "manage", "components", "sample.search"]) == 0
    output = capsys.readouterr().out
    assert output.count(
        "Live readiness: not queried (component readiness is owned by the active runtime service)."
    ) == 1
    assert output.count("    Live readiness:") == 0
    assert output.count("    Depends on: none") == 2


def test_toolbox_manage_list_does_not_query_webui_runtime(tmp_path, monkeypatch, capsys):
    _install_toolbox_fixture(tmp_path, monkeypatch)
    assert main(["toolbox", "manage", "list"]) == 0
    output = capsys.readouterr().out
    assert "Live runtime: not queried (standalone CLI inventory does not attach to a runtime owner)." in output
    assert "sample.search: running" not in output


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
    assert main(["toolbox", "manage", "install", str(package), "--quiet"]) == 0
    output = capsys.readouterr()
    assert observed["recovered"] is True
    assert observed["path"] == package
    assert observed["progress_callback"] is not None
    assert "Plugin sample.search v1.0.0: installed." in output.out
    assert "[install] Preparing local transaction" in output.err
    assert "[ready] Package installation completed." in output.err



def _mock_manage_package_recovery(monkeypatch, calls):
    class PackageService:
        def ensure_package_cleanup_ready(self, plugin_id):
            calls.append(("cleanup-ready", plugin_id))

    def recover():
        calls.append(("recover",))
        return PackageService()

    monkeypatch.setattr(
        "vramd.cli.toolbox._recover_manage_package_state", recover
    )


def test_toolbox_manage_update_uses_runtime_owner_without_webui(
    monkeypatch, tmp_path, capsys
):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    _mock_uninstall_inventory(monkeypatch, "mock.integration.tool")
    calls = []

    def confirm(prompt):
        calls.append(("prompt", prompt))
        return "yes"

    monkeypatch.setattr("builtins.input", confirm)
    _mock_manage_package_recovery(monkeypatch, calls)

    class Owner:
        def update_package(self, plugin_id, package_path):
            calls.append(("update", plugin_id, package_path))
            return {
                "plugin_id": plugin_id,
                "version": "2.0.0",
                "status": "updated",
                "cleanup_pending": False,
            }

    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: calls.append(("attach-owner",)) or Owner(),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: (_ for _ in ()).throw(
            AssertionError("Package update must not read WebUI/API configuration")
        ),
    )

    assert main([
        "toolbox", "manage", "update", "sample.search", str(package)
    ]) == 0
    assert [item[0] for item in calls] == [
        "prompt", "prompt", "recover", "cleanup-ready", "attach-owner", "update"
    ]
    assert "Update sample.search from package" in calls[0][1]
    assert "orderly-stop" in calls[1][1]
    assert calls[-1] == (
        "update", "sample.search", str(package.absolute())
    )
    captured = capsys.readouterr()
    assert "Plugin sample.search v2.0.0: updated." in captured.out
    assert "[update] Updating package sample.search." in captured.err
    assert "[ready] Package update completed." in captured.err


def _mock_uninstall_inventory(monkeypatch, *plugin_ids):
    plugins = [
        SimpleNamespace(
            entry=SimpleNamespace(plugin_id=plugin_id),
            manifest={"plugin": {"name": plugin_id}},
        )
        for plugin_id in plugin_ids
    ]
    discovery = SimpleNamespace(plugins=plugins)
    service = SimpleNamespace(
        discovery=discovery,
        plugin=lambda plugin_id: next(
            (item for item in plugins if item.entry.plugin_id == plugin_id),
            None,
        ),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox._uninstall_inventory_service",
        lambda: service,
    )


def test_toolbox_manage_uninstall_uses_runtime_owner_and_reports_cleanup_pending(
    monkeypatch, capsys
):
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    _mock_uninstall_inventory(monkeypatch, "mock.integration.tool")
    calls = []

    def confirm(prompt):
        calls.append(("prompt", prompt))
        return "mock.integration.tool"

    monkeypatch.setattr("builtins.input", confirm)
    _mock_manage_package_recovery(monkeypatch, calls)

    class Owner:
        def uninstall_package(self, plugin_id, *, data_policy="retain"):
            calls.append(("uninstall", plugin_id, data_policy))
            return {
                "plugin_id": plugin_id,
                "status": "removed_cleanup_pending",
                "cleanup_pending": True,
                "cleanup_name": "mock.integration.tool",
                "data_policy": data_policy,
            }

    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: calls.append(("attach-owner",)) or Owner(),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox.load_config",
        lambda: (_ for _ in ()).throw(
            AssertionError("Package uninstall must not read WebUI/API configuration")
        ),
    )

    assert main([
        "toolbox", "manage", "uninstall", "mock.integration.tool", "--delete-data"
    ]) == 0
    assert [item[0] for item in calls] == [
        "prompt", "recover", "cleanup-ready", "attach-owner", "uninstall"
    ]
    assert "DELETE configuration and credentials" in calls[0][1]
    assert "Type the exact Plugin ID" in calls[0][1]
    assert calls[-1] == (
        "uninstall", "mock.integration.tool", "delete"
    )
    captured = capsys.readouterr()
    assert "Data policy: delete." in captured.out
    assert "cleanup is pending" in captured.out
    assert "[uninstall] Uninstalling package mock.integration.tool." in captured.err
    assert "[ready] Package uninstall completed." in captured.err


def test_toolbox_manage_uninstall_cancel_does_not_attach_runtime_owner(
    monkeypatch, capsys
):
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    _mock_uninstall_inventory(monkeypatch, "sample.search")
    monkeypatch.setattr("builtins.input", lambda _prompt: "no")
    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: (_ for _ in ()).throw(
            AssertionError("Cancelled uninstall must not attach to Runtime Owner")
        ),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox._recover_manage_package_state",
        lambda: (_ for _ in ()).throw(
            AssertionError("Cancelled uninstall must not run recovery")
        ),
    )

    assert main([
        "toolbox", "manage", "uninstall", "sample.search", "--keep-data"
    ]) == 1
    assert "Uninstall cancelled." in capsys.readouterr().out


def test_toolbox_manage_update_yes_allows_deliberate_noninteractive_owner_call(
    monkeypatch, tmp_path, capsys
):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: False))
    calls = []
    _mock_manage_package_recovery(monkeypatch, calls)

    class Owner:
        def update_package(self, plugin_id, package_path):
            calls.append(("update", plugin_id, package_path))
            return {
                "plugin_id": plugin_id, "version": "2.0.0",
                "status": "updated", "cleanup_pending": False,
            }

    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: calls.append(("attach-owner",)) or Owner(),
    )

    assert main([
        "toolbox", "manage", "update", "sample.search",
        str(package), "--yes",
    ]) == 0
    assert [item[0] for item in calls] == [
        "recover", "cleanup-ready", "attach-owner", "update"
    ]
    assert "Plugin sample.search v2.0.0: updated." in capsys.readouterr().out


def test_toolbox_manage_update_guides_active_integration_use_and_retries_once(
    monkeypatch, tmp_path, capsys
):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    answers = iter(["yes", "yes"])
    prompts = []
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: prompts.append(prompt) or next(answers),
    )
    calls = []
    _mock_manage_package_recovery(monkeypatch, calls)

    class ActiveUseError(RuntimeError):
        code = "integration_in_use"

    class Owner:
        def update_package(self, plugin_id, package_path):
            calls.append(("update", plugin_id, package_path))
            if len([item for item in calls if item[0] == "update"]) == 1:
                raise ActiveUseError(
                    "Integration cannot be stopped while an operation is using its instance."
                )
            return {
                "plugin_id": plugin_id, "version": "2.0.0",
                "status": "updated", "cleanup_pending": False,
            }

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", lambda: Owner())

    assert main([
        "toolbox", "manage", "update", "sample.search", str(package)
    ]) == 0
    assert len(prompts) == 2
    assert "orderly-stop" in prompts[1]
    assert len([item for item in calls if item[0] == "update"]) == 2
    error_output = capsys.readouterr().err
    assert "Update blocked:" in error_output
    assert "Retrying once automatically" in error_output


def test_toolbox_manage_update_reports_committed_dependency_without_retry(
    monkeypatch, tmp_path, capsys
):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    answers = iter(["yes", "yes"])
    prompts = []
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: prompts.append(prompt) or next(answers),
    )
    calls = []
    _mock_manage_package_recovery(monkeypatch, calls)

    class DependencyBlocker(RuntimeError):
        code = "dependency_removal_blocked"

    class Owner:
        def update_package(self, plugin_id, package_path):
            calls.append(("update", plugin_id, package_path))
            raise DependencyBlocker(
                "Package update is blocked by dependency ownership."
            )

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", lambda: Owner())

    assert main([
        "toolbox", "manage", "update", "sample.search", str(package)
    ]) == 1
    assert len(prompts) == 2
    assert len([item for item in calls if item[0] == "update"]) == 1
    error_output = capsys.readouterr().err
    assert "Update blocked:" in error_output
    assert "committed dependency" in error_output
    assert "Stopping the target package cannot release it" in error_output
    assert "No dependent package or process was force-stopped" not in error_output


def test_toolbox_manage_update_rejects_missing_package_path_without_runtime_owner(
    monkeypatch, tmp_path, capsys
):
    missing = tmp_path / "does-not-exist.bvrplugin"
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(
        "builtins.input",
        lambda _prompt: (_ for _ in ()).throw(
            AssertionError("A missing package must be rejected before confirmation")
        ),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox._recover_manage_package_state",
        lambda: (_ for _ in ()).throw(
            AssertionError("A missing package must be rejected before recovery")
        ),
    )
    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: (_ for _ in ()).throw(
            AssertionError("A missing package must not attach to Runtime Owner")
        ),
    )

    assert main([
        "toolbox", "manage", "update", "sample.search", str(missing)
    ]) == 1
    output = capsys.readouterr().err
    assert "Error: Unable to read plugin package file" in output
    assert "No such file or directory" in output
    assert "Traceback" not in output


def test_toolbox_manage_update_guides_dependency_blocker_without_forced_stop(
    monkeypatch, tmp_path, capsys
):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: True))
    answers = iter(["yes", "yes"])
    prompts = []
    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: prompts.append(prompt) or next(answers),
    )
    calls = []
    _mock_manage_package_recovery(monkeypatch, calls)

    class DependencyBlocker(RuntimeError):
        code = "dependency_removal_blocked"

    class Owner:
        def update_package(self, plugin_id, package_path):
            calls.append(("update", plugin_id, package_path))
            if len([item for item in calls if item[0] == "update"]) == 1:
                raise DependencyBlocker(
                    "Package update is blocked: supplier_provider_active_use "
                    "[service-1]: Stop the consumer before replacing this provider."
                )
            return {
                "plugin_id": plugin_id, "version": "2.0.0",
                "status": "updated", "cleanup_pending": False,
            }

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", lambda: Owner())

    assert main([
        "toolbox", "manage", "update", "sample.search", str(package)
    ]) == 0
    assert len([item for item in calls if item[0] == "update"]) == 2
    error_output = capsys.readouterr().err
    assert "service-1" in error_output
    assert "Retrying once automatically" in error_output
    assert "No dependent package or process was force-stopped." not in error_output


def test_toolbox_manage_update_noninteractive_blocker_does_not_retry(
    monkeypatch, tmp_path, capsys
):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: False))
    calls = []
    _mock_manage_package_recovery(monkeypatch, calls)

    class ActiveUseError(RuntimeError):
        code = "integration_in_use"

    class Owner:
        def update_package(self, plugin_id, package_path):
            calls.append(("update", plugin_id, package_path))
            raise ActiveUseError("Integration is in use.")

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", lambda: Owner())

    assert main([
        "toolbox", "manage", "update", "sample.search",
        str(package), "--yes",
    ]) == 1
    assert len([item for item in calls if item[0] == "update"]) == 2
    error_output = capsys.readouterr().err
    assert "Update remains blocked after retry:" in error_output
    assert "No dependent package or process was force-stopped" in error_output


def test_toolbox_manage_update_fails_closed_without_terminal_or_yes(
    monkeypatch, capsys, tmp_path
):
    package = tmp_path / "replacement.bvrplugin"
    package.write_bytes(b"replacement")
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: False))
    _mock_uninstall_inventory(monkeypatch, "sample.search")
    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: (_ for _ in ()).throw(
            AssertionError("Unconfirmed update must not attach to Runtime Owner")
        ),
    )

    assert main([
        "toolbox", "manage", "update", "sample.search", str(package)
    ]) == 1
    assert "requires confirmation" in capsys.readouterr().err


def test_toolbox_manage_uninstall_fails_closed_without_terminal_or_yes(
    monkeypatch, capsys
):
    monkeypatch.setattr(sys, "stdin", SimpleNamespace(isatty=lambda: False))
    _mock_uninstall_inventory(monkeypatch, "sample.search")
    monkeypatch.setattr(
        "vramd.cli.toolbox._runtime_owner",
        lambda: (_ for _ in ()).throw(
            AssertionError("Unconfirmed uninstall must not attach to Runtime Owner")
        ),
    )

    assert main([
        "toolbox", "manage", "uninstall", "sample.search", "--delete-data"
    ]) == 1
    assert "requires confirmation" in capsys.readouterr().err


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


def test_toolbox_integrations_list_shows_blocked_configured_instances(monkeypatch, capsys):
    class Owner:
        def list_integration_instances(self, plugin_id=None, component_id=None):
            return {
                "data": [
                    {
                        "plugin_id": "web.search",
                        "component_id": "searxng-mcp",
                        "instance_id": "default",
                        "enabled": True,
                        "config_valid": True,
                    }
                ],
                "readiness": None,
                "readiness_by_component": {
                    "web.search/searxng-mcp": {
                        "status": "blocked",
                        "error": "provider service unavailable",
                        "blockers": ["web.search/searxng-engine"],
                    }
                },
            }

    monkeypatch.setattr("vramd.cli.toolbox._runtime_owner", Owner)
    assert main(["toolbox", "integrations", "list"]) == 0
    output = capsys.readouterr().out
    assert "web.search/searxng-mcp/default" in output
    assert (
        "Component readiness: blocked (provider service unavailable; "
        "blocked by web.search/searxng-engine)"
    ) in output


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


def test_live_toolbox_cli_commands_use_manager_scoped_runtime_owner():
    from vramd.cli.main import command_requires_toolbox_runtime_owner, create_parser

    parser = create_parser()
    live_commands = [
        ["chat"],
        ["toolbox", "integrations", "list"],
        ["toolbox", "integrations", "defaults", "list"],
        ["toolbox", "manage", "update", "sample.plugin", "replacement.bvrplugin"],
        ["toolbox", "manage", "uninstall", "sample.plugin", "--yes"],
        ["toolbox", "settings", "auto-start", "enable"],
        ["toolbox", "settings", "tool", "config", "show", "sample.plugin/search"],
        ["toolbox", "settings", "tool", "availability", "enable", "sample.plugin/search"],
        ["toolbox", "settings", "tool", "any-chat", "revoke", "sample.plugin/search"],
    ]
    for command in live_commands:
        assert command_requires_toolbox_runtime_owner(
            parser.parse_args(command)
        ), command

    offline_commands = [
        ["toolbox", "package", "inspect", "sample.bvrplugin"],
        ["toolbox", "manage", "list"],
        ["toolbox", "manage", "components"],
        ["toolbox", "settings", "show"],
    ]
    for command in offline_commands:
        assert not command_requires_toolbox_runtime_owner(
            parser.parse_args(command)
        ), command



def test_toolbox_integration_and_settings_help_explain_arguments_and_actions(capsys):
    assert main(["toolbox", "integrations", "add", "--help"]) == 0
    add_help = ' '.join(capsys.readouterr().out.split())
    assert "Installed Integration component to configure" in add_help
    assert "Unique connection name within this component" in add_help
    assert "JSON object containing the connection configuration" in add_help
    assert "enabled by default" in add_help

    assert main(["toolbox", "integrations", "update", "--help"]) == 0
    update_help = " ".join(' '.join(capsys.readouterr().out.split()).split())
    assert "Exact connection reference shown by 'integrations list'." in update_help
    assert "Replace the connection configuration using a JSON object" in update_help
    assert "Enable the connection after updating it" in update_help
    assert "Disable the connection after updating it" in update_help

    assert main(["toolbox", "integrations", "defaults", "set", "--help"]) == 0
    defaults_help = ' '.join(capsys.readouterr().out.split())
    assert "Tool dependency that needs an Integration" in defaults_help
    assert "Integration component selected for this Tool" in defaults_help
    assert "Named connection belonging to the selected Integration component" in defaults_help

    assert main(["toolbox", "settings", "tool", "summary", "--help"]) == 0
    summary_help = ' '.join(capsys.readouterr().out.split())
    assert "Enable Tool-result summaries for this Tool" in summary_help
    assert "Disable Tool-result summaries for this Tool" in summary_help
    assert "Use the Tool's manifest summary default" in summary_help

    assert main(["toolbox", "settings", "tool", "any-chat", "authorize", "--help"]) == 0
    authorization_help = ' '.join(capsys.readouterr().out.split())
    assert "Tool to authorize across all conversations" in authorization_help
    assert "broad authorization removes per-chat action approval prompts" in authorization_help
