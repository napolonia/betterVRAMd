from __future__ import annotations

import pytest

from vramd.plugins import linux_integration_launcher as launcher_module
from vramd.plugins.integration_launch import IntegrationLaunchSpec
from vramd.plugins.linux_integration_launcher import (
    LinuxBubblewrapIntegrationLauncher,
    LinuxIntegrationLaunchError,
)
from vramd.plugins.linux_sandbox import LinuxSandboxCapabilities
from vramd.plugins.sandbox_policy import SandboxPolicy


def _launcher(tmp_path):
    capabilities = LinuxSandboxCapabilities(
        platform="linux",
        bubblewrap_path="/usr/bin/bwrap",
        bubblewrap_version="bubblewrap 0.11.1",
        namespace_probe_passed=True,
        landlock_abi=7,
        seccomp_library="libseccomp.so.2",
        cgroup2_controllers=("cpu", "memory", "pids"),
    )
    return LinuxBubblewrapIntegrationLauncher(
        application_package=tmp_path,
        runtime_roots=(tmp_path,),
        capabilities=capabilities,
    )


def _launch_spec():
    return IntegrationLaunchSpec(
        executable="/usr/bin/python3",
        argv=("/package/service.py",),
        cwd="/package",
        package_root="/package",
        dependency_root="/package/.bvrplugin-runtime/dependencies",
    )


def test_managed_service_launch_uses_sandbox_without_instance_credentials(tmp_path, monkeypatch):
    launcher = _launcher(tmp_path)
    policy = SandboxPolicy(network_access=True)
    spec = _launch_spec()
    observed = {}
    expected_process = object()

    def build_command(launch_spec, sandbox_policy, **kwargs):
        observed["build"] = (launch_spec, sandbox_policy, kwargs)
        return ("/usr/bin/bwrap", "--", "/usr/bin/python3", "/package/service.py")

    def spawn(command, *, environment, cwd):
        observed["spawn"] = (command, environment, cwd)
        return expected_process

    monkeypatch.setattr(launcher, "build_command", build_command)
    monkeypatch.setattr(launcher_module, "spawn_bubblewrap_integration", spawn)

    result = launcher.launch_service(spec, policy)

    assert result is expected_process
    assert observed["build"] == (spec, policy, {"environment": None})
    assert observed["spawn"] == (
        ("/usr/bin/bwrap", "--", "/usr/bin/python3", "/package/service.py"),
        {},
        "/",
    )


def test_integration_launch_still_requires_instance_bound_credentials(tmp_path):
    launcher = _launcher(tmp_path)

    with pytest.raises(
        LinuxIntegrationLaunchError,
        match="resolved instance-bound credential bundle",
    ):
        launcher.launch(_launch_spec(), SandboxPolicy())
