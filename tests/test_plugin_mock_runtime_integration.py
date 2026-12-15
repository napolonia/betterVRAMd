from __future__ import annotations

from pathlib import Path
import sys
import time
import zipfile

import pytest

from vramd.plugins.installation import install_package
from vramd.plugins.linux_sandbox import probe_linux_sandbox
from vramd.plugins.registry import PluginRegistry
from vramd.plugins.runtime_service import PluginRuntimeService


@pytest.mark.skipif(sys.platform != "linux", reason="Requires real Linux namespaces, Landlock, and seccomp")
def test_mock_test_tool_survives_real_sandbox_and_invokes_declared_actions(tmp_path, caplog):
    """Exercise the installed fixture through the real sandbox and JSON-RPC host."""
    capabilities = probe_linux_sandbox()
    if not capabilities.ready_for_backend:
        pytest.skip(
            "Real Bubblewrap sandbox prerequisites unavailable: "
            f"{capabilities.namespace_error or capabilities.failure_code}"
        )

    repository_root = Path(__file__).resolve().parents[1]
    fixture_root = repository_root / "examples" / "mock_test_tool"
    archive_path = tmp_path / "mock-test-tool.bvrplugin"
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.write(fixture_root / "manifest.json", "manifest.json")
        archive.write(fixture_root / "plugin.py", "plugin.py")

    plugin_root = tmp_path / "installed"
    installed = install_package(archive_path, plugin_root)
    registry = PluginRegistry(tmp_path / "registry.json")
    registry.register_installation(installed.plugin_id, installed.plugin_version)

    application_package = repository_root / "vramd"
    runtime_roots = tuple(dict.fromkeys((Path(sys.prefix), Path(sys.base_prefix))))
    service = PluginRuntimeService.from_application(
        enabled=True,
        registry=registry,
        plugin_root=plugin_root,
        python_executable=sys.executable,
        application_package=application_package,
        runtime_roots=runtime_roots,
        data_root=tmp_path / "plugin-data",
        workspace_root=tmp_path / "plugin-workspaces",
    )

    try:
        assert service.availability.available is True, service.availability.reason
        started = service.start("mock-test-tool")
        assert started["state"] == "running", started

        # The reported WSL failure occurred shortly after a successful
        # initialize handshake. Hold the real process before invoking anything
        # so this test catches spontaneous post-start exits as well.
        time.sleep(2.5)
        status = service.status("mock-test-tool")
        assert status["state"] == "running", f"{status}; runtime logs: {caplog.text}"

        echoed = service.invoke_action(
            "mock-test-tool",
            "test_tool",
            "echo",
            {"message": "sandbox integration works", "label": "real-runtime"},
        )
        assert echoed == {
            "ok": True,
            "result": {
                "message": "sandbox integration works",
                "label": "real-runtime",
                "fixture": "mock-test-tool",
                "note": "This result was generated locally by the harmless test fixture.",
            },
        }

        failed = service.invoke_action(
            "mock-test-tool",
            "test_tool",
            "controlled_failure",
            {"reason": "exercise error path"},
        )
        assert failed == {
            "ok": False,
            "error": {
                "code": "mock_test_failure",
                "message": "Plugin action failed.",
            },
        }
        assert service.status("mock-test-tool")["state"] == "running"
        stopped = service.stop("mock-test-tool")
        assert stopped["state"] == "stopped"
    finally:
        service.close()
