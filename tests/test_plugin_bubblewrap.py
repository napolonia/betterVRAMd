from __future__ import annotations

from pathlib import Path

import pytest

from vramd.plugins.bubblewrap import BubblewrapError, build_bubblewrap_command
from vramd.plugins.runtime import PluginLaunchSpec
from vramd.plugins.sandbox_policy import (
    FilesystemAccess,
    FilesystemGrant,
    SandboxPolicy,
    SandboxPolicyError,
)


def _fixture(tmp_path: Path):
    runtime = tmp_path / "runtime"
    package = tmp_path / "plugin" / "package"
    data = tmp_path / "plugin" / "data"
    workspace = tmp_path / "plugin" / "workspace"
    for path in (runtime, package, data, workspace):
        path.mkdir(parents=True)
    interpreter = runtime / "python"
    interpreter.write_text("trusted runtime placeholder")
    script = package / "main.py"
    script.write_text("print('plugin')")
    policy = SandboxPolicy(
        filesystem=(
            FilesystemGrant(str(package), FilesystemAccess.READ_ONLY),
            FilesystemGrant(str(data), FilesystemAccess.READ_WRITE),
            FilesystemGrant(str(workspace), FilesystemAccess.READ_WRITE),
        ),
        environment_variables=("LANG", "PLUGIN_MODE"),
    )
    launch = PluginLaunchSpec(
        executable=str(interpreter),
        argv=(str(interpreter), "-I", "-B", str(script)),
        cwd=str(package),
        entrypoint=str(script),
    )
    return runtime, package, data, workspace, policy, launch


def test_bubblewrap_command_builds_minimal_namespace_and_policy_mounts(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)

    command = build_bubblewrap_command(
        "/usr/bin/bwrap",
        launch,
        policy,
        runtime_roots=(runtime,),
        plugin_package=package,
        plugin_data=data,
        plugin_workspace=workspace,
        environment={"LANG": "C.UTF-8"},
    )

    assert command[0] == "/usr/bin/bwrap"
    assert "--die-with-parent" in command
    assert "--new-session" in command
    assert "--unshare-user" in command
    assert "--unshare-pid" in command
    assert "--unshare-ipc" in command
    assert "--unshare-uts" in command
    assert "--unshare-net" in command
    assert "--disable-userns" in command
    assert "--clearenv" in command
    assert command[command.index("--setenv", command.index("--clearenv")) + 1:command.index("--setenv", command.index("--clearenv")) + 3] == ("PATH", __import__("os").defpath)
    for alias, target in (("/lib", "/usr/lib"), ("/lib64", "/usr/lib64")):
        alias_path = Path(alias)
        if alias_path.is_symlink() and alias_path.resolve(strict=True) == Path(target):
            assert ("--symlink", target.lstrip("/"), alias) in tuple(
                tuple(command[index:index + 3])
                for index, value in enumerate(command[:-2])
                if value == "--symlink"
            )
    assert command[command.index("--ro-bind") + 1:command.index("--ro-bind") + 3] == (
        str(runtime), str(runtime)
    )
    assert ("--ro-bind", str(package), str(package)) in tuple(
        tuple(command[index:index + 3]) for index, value in enumerate(command[:-2]) if value == "--ro-bind"
    )
    assert ("--bind", str(data), str(data)) in tuple(
        tuple(command[index:index + 3]) for index, value in enumerate(command[:-2]) if value == "--bind"
    )
    assert ("--bind", str(workspace), str(workspace)) in tuple(
        tuple(command[index:index + 3]) for index, value in enumerate(command[:-2]) if value == "--bind"
    )
    assert command[-4:] == ("--chdir", str(package), "--", *launch.argv[-0:])[-4:] or command[-1] == launch.argv[-1]


def test_bubblewrap_network_namespace_is_not_disabled_when_explicitly_granted(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    policy = SandboxPolicy(
        filesystem=policy.filesystem,
        network_access=True,
        environment_variables=policy.environment_variables,
    )
    command = build_bubblewrap_command(
        "/usr/bin/bwrap", launch, policy, runtime_roots=(runtime,),
        plugin_package=package, plugin_data=data, plugin_workspace=workspace,
    )
    assert "--unshare-net" not in command


def test_bubblewrap_rejects_environment_variables_outside_allowlist(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    with pytest.raises(BubblewrapError, match="not allowed"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, policy, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
            environment={"SECRET_TOKEN": "value"},
        )


def test_bubblewrap_rejects_unmounted_runtime_executable(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    outside = tmp_path / "outside-python"
    outside.write_text("not mounted")
    launch = PluginLaunchSpec(
        executable=str(outside),
        argv=(str(outside), "-I", "-B", str(package / "main.py")),
        cwd=str(package),
        entrypoint=str(package / "main.py"),
    )
    with pytest.raises(BubblewrapError, match="contain the launch executable"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, policy, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
        )


def test_sandbox_policy_rejects_overlapping_mount_roots(tmp_path):
    _, package, data, workspace, _, _ = _fixture(tmp_path)
    with pytest.raises(SandboxPolicyError, match="cannot overlap"):
        SandboxPolicy(
            filesystem=(
                FilesystemGrant(str(tmp_path), FilesystemAccess.READ_ONLY),
                FilesystemGrant(str(package), FilesystemAccess.READ_ONLY),
                FilesystemGrant(str(data), FilesystemAccess.READ_WRITE),
                FilesystemGrant(str(workspace), FilesystemAccess.READ_WRITE),
            ),
        )

def test_bubblewrap_rejects_symlinked_mount_root(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "runtime-link"
    link.symlink_to(target, target_is_directory=True)
    with pytest.raises(BubblewrapError, match="symbolic links"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, policy, runtime_roots=(link,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
        )


def test_bubblewrap_requires_exact_package_data_and_workspace_grants(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    incomplete = SandboxPolicy(filesystem=(
        FilesystemGrant(str(package), FilesystemAccess.READ_ONLY),
        FilesystemGrant(str(data), FilesystemAccess.READ_ONLY),
        FilesystemGrant(str(workspace), FilesystemAccess.READ_WRITE),
    ))
    with pytest.raises(BubblewrapError, match="exact read/write"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, incomplete, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
        )


def test_bubblewrap_fails_closed_for_unimplemented_policy_controls(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    unsupported = SandboxPolicy(
        filesystem=policy.filesystem,
        device_access=True,
    )
    with pytest.raises(BubblewrapError, match="not supported"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, unsupported, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
        )


def test_bubblewrap_fails_closed_for_configured_resource_limits(tmp_path):
    from vramd.plugins.sandbox_policy import SandboxResourceLimits

    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    limited = SandboxPolicy(
        filesystem=policy.filesystem,
        resource_limits=SandboxResourceLimits(memory_bytes=1024 * 1024),
    )
    with pytest.raises(BubblewrapError, match="memory and process-count limits"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, limited, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
        )

def test_bubblewrap_uses_status_fd_and_inherited_credential_descriptor(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    command = build_bubblewrap_command(
        "/usr/bin/bwrap", launch, policy, runtime_roots=(runtime,),
        plugin_package=package, plugin_data=data, plugin_workspace=workspace,
        credential_fd=9,
        status_fd=10,
    )
    status_index = command.index("--json-status-fd")
    assert command[status_index + 1] == "10"
    assert "--preserve-fd" not in command



@pytest.mark.parametrize("status_descriptor", [True, False, -1, 0, 1, 2, "10", 10.0, None])
def test_bubblewrap_rejects_invalid_child_status_descriptor(tmp_path, status_descriptor):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    with pytest.raises(BubblewrapError, match="child-status descriptor"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, policy, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
            credential_fd=9, status_fd=status_descriptor,
        )


def test_bubblewrap_requires_distinct_credential_and_status_descriptors(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    with pytest.raises(BubblewrapError, match="must be distinct"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, policy, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
            credential_fd=9, status_fd=9,
        )


def test_bubblewrap_rejects_status_descriptor_without_credential_channel(tmp_path):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    with pytest.raises(BubblewrapError, match="requires credential IPC"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, policy, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
            status_fd=10,
        )


@pytest.mark.parametrize("descriptor", [True, False, -1, 0, 1, 2, "9", 9.0])
def test_bubblewrap_rejects_invalid_credential_descriptor(tmp_path, descriptor):
    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    with pytest.raises(BubblewrapError, match="descriptor"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, policy, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
            credential_fd=descriptor,
        )

def test_bubblewrap_runs_trusted_sandbox_bootstrap_before_plugin_entrypoint(tmp_path):
    from vramd.plugins.sandbox_bootstrap import build_sandbox_bootstrap_argv

    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    app_package = tmp_path / "application" / "vramd"
    app_package.mkdir(parents=True)
    bootstrap_policy = SandboxPolicy(
        filesystem=policy.filesystem + (
            FilesystemGrant(str(app_package), FilesystemAccess.READ_ONLY),
        )
    )
    bootstrap = build_sandbox_bootstrap_argv(
        launch, bootstrap_policy, application_package=app_package,
        runtime_roots=(runtime,), plugin_id="example.plugin", credential_fd=9,
    )
    command = build_bubblewrap_command(
        "/usr/bin/bwrap", launch, bootstrap_policy, runtime_roots=(runtime,),
        plugin_package=package, plugin_data=data, plugin_workspace=workspace,
        credential_fd=9, status_fd=10, bootstrap_argv=bootstrap,
    )
    separator = command.index("--")
    assert command[separator + 1:separator + 4] == (launch.executable, "-I", "-B")
    assert command[separator + 4] == "-c"
    assert "apply_landlock_policy(policy)" in command[separator + 5]
    assert "apply_seccomp_policy(" in command[separator + 5]
    assert "thread_state_verified=True" in command[separator + 5]
    assert command[separator + 9] == launch.entrypoint

def test_bubblewrap_applies_cpu_and_open_file_limits(tmp_path):
    from vramd.plugins.sandbox_policy import SandboxResourceLimits

    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    limited = SandboxPolicy(
        filesystem=policy.filesystem,
        environment_variables=policy.environment_variables,
        resource_limits=SandboxResourceLimits(open_files=64, cpu_seconds=30),
    )
    command = build_bubblewrap_command(
        "/usr/bin/bwrap", launch, limited, runtime_roots=(runtime,),
        plugin_package=package, plugin_data=data, plugin_workspace=workspace,
    )
    assert command[command.index("--rlimit-cpu") + 1] == "30"
    assert command[command.index("--rlimit-nofile") + 1] == "64"


@pytest.mark.parametrize(
    "limits",
    [
        {"memory_bytes": 1024 * 1024},
        {"process_count": 2},
    ],
)
def test_bubblewrap_rejects_limits_requiring_cgroup_v2(tmp_path, limits):
    from vramd.plugins.sandbox_policy import SandboxResourceLimits

    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    limited = SandboxPolicy(
        filesystem=policy.filesystem,
        resource_limits=SandboxResourceLimits(**limits),
    )
    with pytest.raises(BubblewrapError, match="cgroup v2"):
        build_bubblewrap_command(
            "/usr/bin/bwrap", launch, limited, runtime_roots=(runtime,),
            plugin_package=package, plugin_data=data, plugin_workspace=workspace,
        )



def test_bubblewrap_accepts_cgroup_dependent_limits_only_when_enforced(tmp_path):
    from vramd.plugins.sandbox_policy import SandboxResourceLimits

    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    limited = SandboxPolicy(
        filesystem=policy.filesystem,
        resource_limits=SandboxResourceLimits(memory_bytes=1024 * 1024, process_count=8),
    )
    command = build_bubblewrap_command(
        "/usr/bin/bwrap", launch, limited, runtime_roots=(runtime,),
        plugin_package=package, plugin_data=data, plugin_workspace=workspace,
        cgroup_enforced=True,
    )
    assert command[0] == "/usr/bin/bwrap"



def test_network_enabled_bubblewrap_mounts_only_resolver_configuration(tmp_path, monkeypatch):
    from vramd.plugins import bubblewrap

    runtime, package, data, workspace, policy, launch = _fixture(tmp_path)
    resolver_root = tmp_path / "host-etc"
    resolver_root.mkdir()
    resolver_files = []
    for name in ("resolv.conf", "hosts", "nsswitch.conf"):
        source = resolver_root / name
        source.write_text("test resolver configuration")
        resolver_files.append((source, Path("/etc") / name))
    monkeypatch.setattr(
        bubblewrap,
        "network_configuration_files",
        lambda: tuple(resolver_files),
    )
    network_policy = SandboxPolicy(
        filesystem=policy.filesystem,
        network_access=True,
        environment_variables=policy.environment_variables,
    )

    command = build_bubblewrap_command(
        "/usr/bin/bwrap", launch, network_policy, runtime_roots=(runtime,),
        plugin_package=package, plugin_data=data, plugin_workspace=workspace,
    )

    mounts = {
        tuple(command[index:index + 3])
        for index, value in enumerate(command[:-2])
        if value == "--ro-bind"
    }
    for source, destination in resolver_files:
        assert ("--ro-bind", str(source), str(destination)) in mounts
    assert ("--ro-bind", "/etc", "/etc") not in mounts
