from __future__ import annotations

import os
from pathlib import Path

import pytest

from vramd.plugins.linux_sandbox import LinuxSandboxCapabilities
from vramd.plugins.linux_sandbox_launcher import (
    LinuxBubblewrapPluginLauncher,
    LinuxPluginLaunchContext,
)
from vramd.plugins.runtime import PluginLaunchSpec
from vramd.plugins.sandbox_policy import default_sandbox_policy


def _directory(path: Path) -> Path:
    path.mkdir(parents=True)
    return path


def _context(root: Path) -> tuple[LinuxPluginLaunchContext, object]:
    app_package = _directory(root / "application" / "vramd")
    runtime = _directory(root / "runtime")
    executable = runtime / "python"
    executable.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    executable.chmod(0o700)
    package = _directory(root / "plugins" / "example.plugin")
    (package / "main.py").write_text("raise SystemExit(0)\n", encoding="utf-8")
    data = _directory(root / "data" / "example.plugin")
    workspace = _directory(root / "workspace" / "example.plugin")
    spec = PluginLaunchSpec(
        executable=str(executable),
        argv=(str(executable), "-I", "-B", str(package / "main.py")),
        cwd=str(package),
        entrypoint=str(package / "main.py"),
    )
    context = LinuxPluginLaunchContext(
        launch_spec=spec,
        application_package=str(app_package),
        runtime_roots=(str(runtime),),
        plugin_package=str(package),
        plugin_data=str(data),
        plugin_workspace=str(workspace),
        environment={},
    )
    policy = default_sandbox_policy(
        plugin_package=str(package),
        plugin_data=str(data),
        plugin_workspace=str(workspace),
    )
    return context, policy


def _capabilities(bwrap: Path) -> LinuxSandboxCapabilities:
    return LinuxSandboxCapabilities(
        platform="linux",
        bubblewrap_path=str(bwrap),
        bubblewrap_version="bubblewrap 0.11.1",
        namespace_probe_passed=True,
        landlock_abi=7,
        seccomp_library="libseccomp.so.2",
        cgroup2_controllers=("cpu", "memory", "pids"),
    )


def test_concrete_launcher_builds_bootstrap_and_preserves_exact_credential_fd(tmp_path):
    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bwrap.chmod(0o700)
    context, policy = _context(tmp_path)
    launcher = LinuxBubblewrapPluginLauncher(
        lambda plugin_id: context,
        capabilities=_capabilities(bwrap),
    )

    command = launcher._build_command("example.plugin", policy, context, 17)

    assert command[0] == str(bwrap)
    assert command[command.index("--preserve-fd") + 1] == "17"
    assert command[-5] == "-c"
    assert "apply_landlock_policy(policy)" in command[-4]
    assert "apply_seccomp_policy(policy)" in command[-4]
    assert command[-1] == "17"
    assert "--unshare-net" in command
    assert "--ro-bind" in command


def test_concrete_launcher_fails_closed_when_prerequisites_are_missing(tmp_path):
    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bwrap.chmod(0o700)
    unavailable = LinuxSandboxCapabilities(
        platform="linux",
        bubblewrap_path=str(bwrap),
        bubblewrap_version="bubblewrap 0.11.1",
        namespace_probe_passed=False,
        landlock_abi=7,
        seccomp_library="libseccomp.so.2",
        cgroup2_controllers=(),
        failure_code="required_namespaces_unavailable",
    )
    with pytest.raises(RuntimeError, match="prerequisites are unavailable"):
        LinuxBubblewrapPluginLauncher(lambda plugin_id: None, capabilities=unavailable)


def test_concrete_launcher_rejects_environment_not_allowed_by_policy(tmp_path):
    bwrap = tmp_path / "bwrap"
    bwrap.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    bwrap.chmod(0o700)
    context, policy = _context(tmp_path)
    context = LinuxPluginLaunchContext(
        launch_spec=context.launch_spec,
        application_package=context.application_package,
        runtime_roots=context.runtime_roots,
        plugin_package=context.plugin_package,
        plugin_data=context.plugin_data,
        plugin_workspace=context.plugin_workspace,
        environment={"HOME": "/tmp"},
    )
    launcher = LinuxBubblewrapPluginLauncher(
        lambda plugin_id: context,
        capabilities=_capabilities(bwrap),
    )
    with pytest.raises(ValueError, match="Environment contains"):
        launcher._build_command("example.plugin", policy, context, 17)
