from __future__ import annotations

import json

from pathlib import Path

from vramd.cli.main import main


def test_toolbox_package_cli_builds_bvrplugin(tmp_path, capsys):
    source = tmp_path / "source"
    source.mkdir()
    manifest = {
        "manifest_version": 1,
        "plugin": {"id": "sample.search", "name": "Sample Search", "version": "1.0.0"},
        "components": [{
            "id": "search",
            "type": "tool",
            "name": "Search",
            "description": "Search the web",
            "dependencies": [],
            "actions": [{
                "id": "query",
                "name": "Search",
                "description": "Search for a query",
                "permissions": ["network.search"],
            }],
        }],
    }
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (source / "tool.py").write_text("def run():\n    return 'ok'\n", encoding="utf-8")
    output = tmp_path / "dist" / "sample-search.bvrplugin"
    output.parent.mkdir()

    assert main([
        "toolbox", "package", str(source), "--output", str(output),
    ]) == 0
    captured = capsys.readouterr()

    assert output.is_file()
    assert "Built " in captured.out
    assert "sample.search" in captured.out
    assert captured.err == ""

    assert main(["toolbox", "package", "inspect", str(output)]) == 0
    inspected = capsys.readouterr()
    assert "Plugin: Sample Search (sample.search)" in inspected.out
    assert "Version: 1.0.0" in inspected.out
    assert "Search (search) [tool]" in inspected.out
    assert "manifest.json" in inspected.out
    assert "tool.py" in inspected.out
    assert "no files extracted and no package code executed" in inspected.out


def test_toolbox_package_cli_help_describes_package_build(capsys):
    assert main(["toolbox", "package", "--help"]) == 0
    output = capsys.readouterr().out

    assert "SOURCE_DIR" in output
    assert "--output" in output
    assert "--force" in output
    assert "never executes package code" in output



def test_toolbox_package_cli_supports_explicit_build_spelling(tmp_path, capsys):
    source = tmp_path / "source"
    source.mkdir()
    manifest = {
        "manifest_version": 1,
        "plugin": {"id": "sample.explicit", "name": "Explicit Build", "version": "1.0.0"},
        "components": [{
            "id": "sample-tool",
            "type": "tool",
            "name": "Sample Tool",
            "description": "A sample Tool component",
            "dependencies": [],
            "actions": [{
                "id": "run",
                "name": "Run",
                "description": "Run the sample Tool",
                "permissions": [],
            }],
        }],
    }
    (source / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    output = tmp_path / "sample-explicit.bvrplugin"

    assert main([
        "toolbox", "package", "build", str(source), "--output", str(output),
    ]) == 0
    captured = capsys.readouterr()
    assert output.is_file()
    assert "sample.explicit" in captured.out
    assert captured.err == ""


def test_toolbox_package_inspect_rejects_invalid_archive(tmp_path, capsys):
    invalid = tmp_path / "not-a-package.bvrplugin"
    invalid.write_bytes(b"not a zip archive")

    assert main(["toolbox", "package", "inspect", str(invalid)]) == 1
    captured = capsys.readouterr()
    assert "package" in captured.err.lower()


def test_manage_install_runs_local_recovery_before_install_without_api(
    tmp_path, monkeypatch, capsys
):
    from types import SimpleNamespace
    import vramd.cli.toolbox as toolbox

    package = tmp_path / "sample.bvrplugin"
    package.write_bytes(b"package")
    calls = []

    class _PackageService:
        def recover(self):
            calls.append("recover")
            return []

        def install_package(self, package_path, *, progress_callback=None):
            calls.append(("install", Path(package_path)))
            return {
                "id": "sample.search",
                "version": "1.0.0",
                "status": "installed",
            }

    monkeypatch.setattr(toolbox, "PackageManagementService", _PackageService)
    result = toolbox.handle_manage_install(
        SimpleNamespace(package_file=package, quiet=True)
    )

    assert result == 0
    assert calls == ["recover", ("install", package)]
    assert "Plugin sample.search v1.0.0: installed." in capsys.readouterr().out


def test_manage_update_recovers_and_checks_cleanup_before_api_preflight(
    monkeypatch
):
    from types import SimpleNamespace
    import vramd.cli.toolbox as toolbox

    calls = []

    class _PackageService:
        def recover(self):
            calls.append("recover")
            return []

        def ensure_package_cleanup_ready(self, plugin_id):
            calls.append(("cleanup-ready", plugin_id))

    class _APIClient:
        def __init__(self, _config):
            pass

        def update_package(self, plugin_id, package_path):
            calls.append(("update", plugin_id, package_path))
            return {"id": plugin_id, "version": "2.0.0", "status": "updated"}

    monkeypatch.setattr(toolbox, "PackageManagementService", _PackageService)
    monkeypatch.setattr(toolbox, "ToolboxAPIClient", _APIClient)
    monkeypatch.setattr(toolbox, "load_config", lambda: object())
    monkeypatch.setattr(
        toolbox, "_require_package_runtime_preflight",
        lambda _config, plugin_id, operation: calls.append(("runtime", plugin_id, operation)),
    )

    result = toolbox.handle_manage_update(
        SimpleNamespace(yes=True, plugin_id="sample.search", package_file=Path("new.bvrplugin"))
    )

    assert result == 0
    assert calls == [
        "recover",
        ("cleanup-ready", "sample.search"),
        ("runtime", "sample.search", "update"),
        ("update", "sample.search", Path("new.bvrplugin")),
    ]


def test_manage_update_blocks_when_local_recovery_leaves_cleanup_pending(
    monkeypatch
):
    from types import SimpleNamespace
    import pytest
    from vramd.plugins.package_management import PackageManagementServiceError
    import vramd.cli.toolbox as toolbox

    calls = []

    class _PackageService:
        def recover(self):
            calls.append("recover")
            return [{
                "operation_id": "remove-pending",
                "plugin_id": "sample.search",
                "phase": "cleanup_pending",
            }]

        def ensure_package_cleanup_ready(self, plugin_id):
            calls.append(("cleanup-ready", plugin_id))
            raise PackageManagementServiceError(
                "cleanup_pending",
                "Cannot change Plugin sample.search: removal operation remove-pending remains cleanup_pending.",
            )

    monkeypatch.setattr(toolbox, "PackageManagementService", _PackageService)
    monkeypatch.setattr(
        toolbox, "_require_package_runtime_preflight",
        lambda *_args: (_ for _ in ()).throw(AssertionError("API preflight must not run")),
    )

    with pytest.raises(PackageManagementServiceError, match="remove-pending"):
        toolbox.handle_manage_update(
            SimpleNamespace(yes=True, plugin_id="sample.search", package_file=Path("new.bvrplugin"))
        )

    assert calls == ["recover", ("cleanup-ready", "sample.search")]
