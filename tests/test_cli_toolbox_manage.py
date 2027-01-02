from types import SimpleNamespace

import pytest

from vramd.cli import toolbox


def test_uninstall_checks_package_exists_before_confirmation(monkeypatch):
    calls = []

    class PackageService:
        def ensure_package_cleanup_ready(self, plugin_id):
            calls.append(("cleanup_ready", plugin_id))

    class ReadOnlyService:
        def plugin(self, plugin_id):
            calls.append(("lookup", plugin_id))
            return None

    monkeypatch.setattr(
        toolbox, "_recover_manage_package_state", lambda: PackageService()
    )
    monkeypatch.setattr(toolbox, "_uninstall_inventory_service", lambda: ReadOnlyService())
    monkeypatch.setattr(
        toolbox,
        "_confirm_package_operation",
        lambda *args, **kwargs: pytest.fail("must not prompt for an unknown package"),
    )

    args = SimpleNamespace(
        plugin_id="asdad",
        delete_data=False,
        yes=False,
    )

    with pytest.raises(ValueError, match="Toolbox package 'asdad' was not found"):
        toolbox.handle_manage_uninstall(args)

    assert calls == [("lookup", "asdad")]



def test_uninstall_menu_selects_installed_package(monkeypatch, capsys):
    from types import SimpleNamespace

    plugins = [
        SimpleNamespace(entry=SimpleNamespace(plugin_id="web.search"), manifest={"plugin": {"name": "Web Search"}}),
        SimpleNamespace(entry=SimpleNamespace(plugin_id="mock-test-tool"), manifest={"plugin": {"name": "Mock Tool"}}),
    ]
    class Service:
        discovery = SimpleNamespace(plugins=plugins)

        def plugin(self, plugin_id):
            return next((item for item in plugins if item.entry.plugin_id == plugin_id), None)

    monkeypatch.setattr(toolbox.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1")
    assert toolbox._select_uninstall_plugin(None, Service()) == "mock-test-tool"
    output = capsys.readouterr().err
    assert "1. Mock Tool (mock-test-tool)" in output
    assert "2. Web Search (web.search)" in output


def test_uninstall_menu_requires_explicit_id_without_tty(monkeypatch, capsys):
    from types import SimpleNamespace

    plugins = [
        SimpleNamespace(entry=SimpleNamespace(plugin_id="web.search"), manifest={}),
    ]
    service = SimpleNamespace(discovery=SimpleNamespace(plugins=plugins))
    monkeypatch.setattr(toolbox.sys, "stdin", SimpleNamespace(isatty=lambda: False))

    with pytest.raises(ValueError, match="PLUGIN is required in non-interactive mode"):
        toolbox._select_uninstall_plugin(None, service)

    assert "web.search" in capsys.readouterr().err


def test_uninstall_menu_can_be_cancelled(monkeypatch):
    from types import SimpleNamespace

    plugins = [
        SimpleNamespace(entry=SimpleNamespace(plugin_id="web.search"), manifest={}),
    ]
    service = SimpleNamespace(discovery=SimpleNamespace(plugins=plugins))
    monkeypatch.setattr(toolbox.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda _prompt="": "0")

    assert toolbox._select_uninstall_plugin(None, service) is None


def test_uninstall_handler_returns_cleanly_when_selection_is_cancelled(monkeypatch, capsys):
    from types import SimpleNamespace

    calls = []

    class PackageService:
        def ensure_package_cleanup_ready(self, plugin_id):
            calls.append(plugin_id)

    plugins = [
        SimpleNamespace(entry=SimpleNamespace(plugin_id="web.search"), manifest={"plugin": {"name": "Web Search"}}),
    ]
    service = SimpleNamespace(
        discovery=SimpleNamespace(plugins=plugins),
        plugin=lambda plugin_id: next(
            (item for item in plugins if item.entry.plugin_id == plugin_id), None
        ),
    )
    monkeypatch.setattr(toolbox, "_recover_manage_package_state", lambda: PackageService())
    monkeypatch.setattr(toolbox, "_service", lambda: service)
    monkeypatch.setattr(toolbox.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda _prompt="": "0")

    args = SimpleNamespace(plugin_id=None, delete_data=False, yes=False)
    assert toolbox.handle_manage_uninstall(args) == 0
    assert "Uninstall cancelled." in capsys.readouterr().out
    assert calls == []


def test_uninstall_menu_filters_by_package_name_or_id(monkeypatch, capsys):
    from types import SimpleNamespace

    plugins = [
        SimpleNamespace(entry=SimpleNamespace(plugin_id="web.search"), manifest={"plugin": {"name": "Web Search"}}),
        SimpleNamespace(entry=SimpleNamespace(plugin_id="mock.integration"), manifest={"plugin": {"name": "Mock Integration"}}),
        SimpleNamespace(entry=SimpleNamespace(plugin_id="mock-test-tool"), manifest={"plugin": {"name": "Mock Test Tool"}}),
    ]
    service = SimpleNamespace(discovery=SimpleNamespace(plugins=plugins))
    monkeypatch.setattr(toolbox.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    choices = iter(["mock", "2"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(choices))

    assert toolbox._select_uninstall_plugin(None, service) == "mock.integration"
    output = capsys.readouterr().err
    matching_output = output.split("Matching Toolbox packages:", 1)[1]
    assert "1. Mock Test Tool (mock-test-tool)" in matching_output
    assert "2. Mock Integration (mock.integration)" in matching_output
    assert "Web Search" not in matching_output


def test_uninstall_filter_is_preserved_until_explicitly_cleared(monkeypatch, capsys):
    from types import SimpleNamespace

    plugins = [
        SimpleNamespace(entry=SimpleNamespace(plugin_id="mock.integration"), manifest={"plugin": {"name": "Mock Integration"}}),
        SimpleNamespace(entry=SimpleNamespace(plugin_id="mock-test-tool"), manifest={"plugin": {"name": "Mock Test Tool"}}),
        SimpleNamespace(entry=SimpleNamespace(plugin_id="web.search"), manifest={"plugin": {"name": "Web Search"}}),
    ]
    service = SimpleNamespace(
        discovery=SimpleNamespace(plugins=plugins),
        plugin=lambda plugin_id: next(
            (item for item in plugins if item.entry.plugin_id == plugin_id), None
        ),
    )
    monkeypatch.setattr(toolbox.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    choices = iter(["asd", "", "1"])
    monkeypatch.setattr("builtins.input", lambda _prompt="": next(choices))

    assert toolbox._select_uninstall_plugin("web.sea", service) == "mock-test-tool"
    output = capsys.readouterr().err
    assert "No installed Toolbox packages match 'asd'." in output
    assert "Enter another filter, or press Enter to clear it." in output
    assert "Installed Toolbox packages:" in output


def test_uninstall_partial_plugin_id_filters_interactive_menu(monkeypatch, capsys):
    from types import SimpleNamespace

    plugins = [
        SimpleNamespace(entry=SimpleNamespace(plugin_id="mock.integration"), manifest={"plugin": {"name": "Mock Integration"}}),
        SimpleNamespace(entry=SimpleNamespace(plugin_id="mock-test-tool"), manifest={"plugin": {"name": "Mock Test Tool"}}),
        SimpleNamespace(entry=SimpleNamespace(plugin_id="web.search"), manifest={"plugin": {"name": "Web Search"}}),
    ]
    service = SimpleNamespace(
        discovery=SimpleNamespace(plugins=plugins),
        plugin=lambda plugin_id: next(
            (item for item in plugins if item.entry.plugin_id == plugin_id), None
        ),
    )
    monkeypatch.setattr(toolbox.sys, "stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr("builtins.input", lambda _prompt="": "1")

    assert toolbox._select_uninstall_plugin("mock", service) == "mock-test-tool"
    output = capsys.readouterr().err
    assert "Matching Toolbox packages:" in output
    assert "Web Search" not in output
