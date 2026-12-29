"""Fail-closed Bubblewrap command construction for Linux sandboxed processes.

This module only builds an argument vector. It does not execute Bubblewrap or
claim that a sandbox is active. The caller must validate the executable,
execute the command transactionally, and independently apply Landlock/seccomp
before plugin code is imported.
"""
from __future__ import annotations

from pathlib import Path
import os
import stat
from typing import Mapping, Sequence

from .runtime import PluginLaunchSpec
from .sandbox_policy import FilesystemAccess, SandboxPolicy
from .sandbox_network import network_configuration_files


class BubblewrapError(ValueError):
    """The requested filesystem view cannot be represented safely."""


def _trusted_directory(raw: str | os.PathLike[str], *, label: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        raise BubblewrapError(f"{label} must be an absolute path.")
    try:
        current = Path(path.anchor)
        for part in path.parts[1:]:
            current = current / part
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode):
                raise BubblewrapError(f"{label} cannot contain symbolic links.")
            if not stat.S_ISDIR(info.st_mode):
                raise BubblewrapError(f"{label} must resolve to a directory.")
        resolved = path.resolve(strict=True)
        if not resolved.is_dir():
            raise BubblewrapError(f"{label} must be a directory.")
        return resolved
    except BubblewrapError:
        raise
    except OSError as exc:
        raise BubblewrapError(f"{label} is unavailable.") from exc


def _is_ancestor(first: Path, second: Path) -> bool:
    try:
        second.relative_to(first)
        return True
    except ValueError:
        return False


def _add_destination_parents(args: list[str], destination: Path, created: set[str]) -> None:
    parents = list(reversed(destination.parents))
    for parent in parents:
        value = str(parent)
        if value == "/" or value in created:
            continue
        args.extend(("--dir", value))
        created.add(value)



def _build_base_bubblewrap_command(
    bubblewrap_executable: Path,
    policy: SandboxPolicy,
    *,
    mounts: Sequence[tuple[Path, FilesystemAccess]],
    cwd: str,
    command_argv: Sequence[str],
    environment: Mapping[str, str] | None,
    status_fd: int | None = None,
    cgroup_enforced: bool = False,
) -> tuple[str, ...]:
    """Build the shared namespace, mount, environment, and exec portion."""
    if any((policy.system_information, policy.device_access, policy.clipboard_access, policy.desktop_automation)):
        raise BubblewrapError("Requested system/device/clipboard/desktop capabilities are not supported by this Linux namespace builder.")
    if type(cgroup_enforced) is not bool:
        raise BubblewrapError("cgroup_enforced must be a boolean.")
    limits = policy.resource_limits
    if (limits.memory_bytes is not None or limits.process_count is not None) and not cgroup_enforced:
        raise BubblewrapError(
            "Configured memory and process-count limits require a prepared delegated cgroup v2 resource scope."
        )
    if not bubblewrap_executable.is_absolute():
        raise BubblewrapError("Bubblewrap executable must be an absolute path.")
    if not isinstance(cwd, str) or not Path(cwd).is_absolute():
        raise BubblewrapError("Launch working directory must be absolute.")
    if not command_argv or not Path(command_argv[0]).is_absolute():
        raise BubblewrapError("Sandbox command must begin with an absolute executable.")
    if any(not isinstance(item, str) or chr(0) in item for item in command_argv):
        raise BubblewrapError("Sandbox command arguments must be NUL-free strings.")

    paths = [root for root, _ in mounts]
    for index, first in enumerate(paths):
        for second in paths[index + 1:]:
            if _is_ancestor(first, second) or _is_ancestor(second, first):
                raise BubblewrapError("Runtime and filesystem mount roots cannot overlap.")
    if not any(_is_ancestor(root, Path(command_argv[0])) for root in paths):
        raise BubblewrapError("Trusted runtime roots must contain the sandbox executable.")
    if not any(_is_ancestor(root, Path(cwd)) for root in paths):
        raise BubblewrapError("The launch working directory must be inside an approved mount.")

    if status_fd is not None and (
        isinstance(status_fd, bool) or not isinstance(status_fd, int) or status_fd < 3
    ):
        raise BubblewrapError("A valid Bubblewrap child-status descriptor is required.")

    supplied_env = {} if environment is None else dict(environment)
    if any(not isinstance(key, str) or key not in policy.environment_variables for key in supplied_env):
        raise BubblewrapError("Environment contains a variable not allowed by the sandbox policy.")
    if any(not isinstance(value, str) or chr(0) in value for value in supplied_env.values()):
        raise BubblewrapError("Environment values must be NUL-free strings.")

    args: list[str] = [
        str(bubblewrap_executable),
        "--die-with-parent",
        "--new-session",
        "--unshare-user",
        "--unshare-pid",
        "--unshare-ipc",
        "--unshare-uts",
        "--disable-userns",
    ]
    if not policy.network_access:
        args.append("--unshare-net")
    if limits.cpu_seconds is not None:
        args.extend(("--rlimit-cpu", str(limits.cpu_seconds)))
    if limits.open_files is not None:
        args.extend(("--rlimit-nofile", str(limits.open_files)))
    if status_fd is not None:
        args.extend(("--json-status-fd", str(status_fd)))
    args.extend(("--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp", "--clearenv"))
    created: set[str] = {"/", "/proc", "/dev", "/tmp"}

    # A network namespace also needs the host's DNS resolver configuration.
    # Expose only resolver metadata, never the host's complete /etc tree.
    if policy.network_access:
        for source, destination in network_configuration_files():
            _add_destination_parents(args, destination, created)
            args.extend(("--ro-bind", str(source), str(destination)))

    for alias, target in (("/lib", "/usr/lib"), ("/lib64", "/usr/lib64")):
        alias_path = Path(alias)
        try:
            if alias_path.is_symlink() and alias_path.resolve(strict=True) == Path(target):
                args.extend(("--symlink", target.lstrip("/"), alias))
        except OSError:
            continue

    for root, access in sorted(mounts, key=lambda item: len(item[0].parts)):
        _add_destination_parents(args, root, created)
        if str(root) not in created:
            args.extend(("--dir", str(root)))
        created.add(str(root))
        option = "--ro-bind" if access == FilesystemAccess.READ_ONLY else "--bind"
        args.extend((option, str(root), str(root)))

    # Bubblewrap starts from an empty environment. Provide the standard
    # executable search path expected by Python applications and their
    # dependencies; it resolves only against files visible in the sandbox.
    args.extend(("--setenv", "PATH", os.defpath))
    for name, value in sorted(supplied_env.items()):
        args.extend(("--setenv", name, value))
    args.extend(("--chdir", cwd, "--", *command_argv))
    return tuple(args)

def build_bubblewrap_command(
    bubblewrap_executable: str | os.PathLike[str],
    launch_spec: PluginLaunchSpec,
    policy: SandboxPolicy,
    *,
    runtime_roots: Sequence[str | os.PathLike[str]],
    plugin_package: str | os.PathLike[str],
    plugin_data: str | os.PathLike[str],
    plugin_workspace: str | os.PathLike[str],
    environment: Mapping[str, str] | None = None,
    credential_fd: int | None = None,
    status_fd: int | None = None,
    bootstrap_argv: Sequence[str] | None = None,
    cgroup_enforced: bool = False,
) -> tuple[str, ...]:
    """Build a minimal Bubblewrap argv for a resolved plugin launch.

    All bind roots must be existing real directories. The runtime roots and
    plugin package are read-only; policy grants determine access for data,
    workspace, and any additional approved directory roots. File-level grants
    are rejected here rather than widened to their parent directory.
    """
    if not isinstance(launch_spec, PluginLaunchSpec):
        raise TypeError("launch_spec must be a PluginLaunchSpec.")
    if not isinstance(policy, SandboxPolicy):
        raise TypeError("policy must be a SandboxPolicy.")
    executable = Path(bubblewrap_executable)
    if not executable.is_absolute():
        raise BubblewrapError("Bubblewrap executable must be an absolute path.")
    if not launch_spec.argv or launch_spec.argv[0] != launch_spec.executable:
        raise BubblewrapError("Launch specification argv must begin with its executable.")
    if not Path(launch_spec.executable).is_absolute() or not Path(launch_spec.cwd).is_absolute():
        raise BubblewrapError("Launch executable and working directory must be absolute.")

    package = _trusted_directory(plugin_package, label="Plugin package")
    data = _trusted_directory(plugin_data, label="Plugin data directory")
    workspace = _trusted_directory(plugin_workspace, label="Plugin workspace")
    runtime = tuple(
        _trusted_directory(item, label="Runtime root") for item in runtime_roots
    )
    if not runtime:
        raise BubblewrapError("At least one trusted runtime root is required.")

    grants: dict[Path, FilesystemAccess] = {}
    for grant in policy.filesystem:
        if grant.access == FilesystemAccess.DENIED:
            continue
        root = _trusted_directory(grant.path, label="Filesystem grant")
        if root in grants:
            raise BubblewrapError("Filesystem grant roots must be unique after resolution.")
        grants[root] = grant.access

    if grants.get(package) != FilesystemAccess.READ_ONLY:
        raise BubblewrapError("Plugin package must have an exact read-only filesystem grant.")
    if grants.get(data) != FilesystemAccess.READ_WRITE:
        raise BubblewrapError("Plugin data directory must have an exact read/write filesystem grant.")
    if grants.get(workspace) != FilesystemAccess.READ_WRITE:
        raise BubblewrapError("Plugin workspace must have an exact read/write filesystem grant.")

    mounts: list[tuple[Path, FilesystemAccess]] = [
        (root, FilesystemAccess.READ_ONLY) for root in runtime
    ]
    mounts.extend(grants.items())

    if launch_spec.argv != (
        launch_spec.executable, "-I", "-B", launch_spec.entrypoint
    ):
        raise BubblewrapError("Launch specification arguments do not match the trusted Python runtime contract.")
    command_argv = launch_spec.argv
    if bootstrap_argv is not None:
        command_argv = tuple(bootstrap_argv)
        if (
            len(command_argv) != 10
            or command_argv[0] != launch_spec.executable
            or command_argv[1:4] != ("-I", "-B", "-c")
            or not isinstance(command_argv[4], str)
            or "apply_landlock_policy(policy)" not in command_argv[4]
            or "apply_seccomp_policy(" not in command_argv[4]
            or "library=seccomp_library" not in command_argv[4]
            or "runpy.run_path(entrypoint, run_name=\"__main__\")" not in command_argv[4]
            or command_argv[5] not in ({str(root) for root in runtime} | {str(root) for root, access in grants.items() if access == FilesystemAccess.READ_ONLY})
            or command_argv[7] == ""
            or command_argv[8] != launch_spec.entrypoint
            or credential_fd is None
            or command_argv[9] != str(credential_fd)
        ):
            raise BubblewrapError("Bootstrap arguments do not match the trusted sandbox bootstrap contract.")
    entrypoint = Path(launch_spec.entrypoint)
    if not _is_ancestor(package, entrypoint):
        raise BubblewrapError("Plugin entrypoint must be inside the read-only package mount.")
    if not any(_is_ancestor(root, Path(launch_spec.executable)) for root in runtime):
        raise BubblewrapError("Trusted runtime roots must contain the launch executable.")
    if not any(_is_ancestor(root, Path(launch_spec.cwd)) for root, _ in mounts):
        raise BubblewrapError("The launch working directory must be inside an approved mount.")

    if credential_fd is not None and (
        isinstance(credential_fd, bool)
        or not isinstance(credential_fd, int)
        or credential_fd < 3
    ):
        raise BubblewrapError("Credential descriptor must be an openable descriptor number >= 3.")

    if credential_fd is not None and (
        isinstance(status_fd, bool) or not isinstance(status_fd, int) or status_fd < 3
    ):
        raise BubblewrapError("A valid Bubblewrap child-status descriptor is required with credential IPC.")
    if credential_fd is None and status_fd is not None:
        raise BubblewrapError("A child-status descriptor requires credential IPC.")
    if credential_fd is not None and status_fd == credential_fd:
        raise BubblewrapError("Credential and child-status descriptors must be distinct.")

    return _build_base_bubblewrap_command(
        executable,
        policy,
        mounts=mounts,
        cwd=launch_spec.cwd,
        command_argv=command_argv,
        environment=environment,
        status_fd=status_fd,
        cgroup_enforced=cgroup_enforced,
    )


def build_integration_bubblewrap_command(
    bubblewrap_executable: str | os.PathLike[str],
    launch_spec: "IntegrationLaunchSpec",
    policy: SandboxPolicy,
    *,
    runtime_roots: Sequence[str | os.PathLike[str]],
    application_package: str | os.PathLike[str],
    bootstrap_argv: Sequence[str],
    environment: Mapping[str, str] | None = None,
    credential_fd: int | None = None,
    status_fd: int | None = None,
    plugin_id: str = "",
    component_id: str = "",
    instance_id: str = "",
    cgroup_enforced: bool = False,
) -> tuple[str, ...]:
    """Build Bubblewrap argv for a package- or provider-backed Integration."""
    from .integration_launch import IntegrationLaunchSpec

    if not isinstance(launch_spec, IntegrationLaunchSpec):
        raise TypeError("launch_spec must be an IntegrationLaunchSpec.")
    if not isinstance(policy, SandboxPolicy):
        raise TypeError("policy must be a SandboxPolicy.")
    executable = Path(bubblewrap_executable)
    if not executable.is_absolute():
        raise BubblewrapError("Bubblewrap executable must be an absolute path.")

    runtime = tuple(
        _trusted_directory(item, label="Runtime root") for item in runtime_roots
    )
    if not runtime:
        raise BubblewrapError("At least one trusted runtime root is required.")
    app_package = _trusted_directory(
        application_package, label="Application package"
    )
    integration_package = _trusted_directory(
        launch_spec.package_root, label="Integration package"
    )
    provider_environment = None
    if launch_spec.provider_environment_root is not None:
        provider_environment = _trusted_directory(
            launch_spec.provider_environment_root,
            label="Python provider environment",
        )
    if any(
        _is_ancestor(root, app_package) or _is_ancestor(app_package, root)
        or _is_ancestor(root, integration_package) or _is_ancestor(integration_package, root)
        for root in runtime
    ):
        raise BubblewrapError("Application, Integration package, and runtime roots cannot overlap.")
    if _is_ancestor(app_package, integration_package) or _is_ancestor(integration_package, app_package):
        raise BubblewrapError("Application and Integration package roots cannot overlap.")
    if provider_environment is not None and any(
        _is_ancestor(root, provider_environment) or _is_ancestor(provider_environment, root)
        for root in (*runtime, app_package, integration_package)
    ):
        raise BubblewrapError("Provider environment cannot overlap application, Integration package, or interpreter runtime roots.")

    grants: dict[Path, FilesystemAccess] = {}
    for grant in policy.filesystem:
        if grant.access == FilesystemAccess.DENIED:
            continue
        root = _trusted_directory(grant.path, label="Filesystem grant")
        if root in grants:
            raise BubblewrapError("Filesystem grant roots must be unique after resolution.")
        grants[root] = grant.access

    mounts: list[tuple[Path, FilesystemAccess]] = [
        (root, FilesystemAccess.READ_ONLY) for root in runtime
    ]
    mounts.append((app_package, FilesystemAccess.READ_ONLY))
    mounts.append((integration_package, FilesystemAccess.READ_ONLY))
    if provider_environment is not None:
        mounts.append((provider_environment, FilesystemAccess.READ_ONLY))
    mounts.extend(grants.items())

    from .sandbox_bootstrap import build_integration_sandbox_bootstrap_argv

    if credential_fd is not None and (
        isinstance(credential_fd, bool) or not isinstance(credential_fd, int) or credential_fd < 3
    ):
        raise BubblewrapError("Credential descriptor must be an openable descriptor number >= 3.")
    if credential_fd is not None and (
        isinstance(status_fd, bool) or not isinstance(status_fd, int) or status_fd < 3
    ):
        raise BubblewrapError("A valid Bubblewrap child-status descriptor is required with credential IPC.")
    if credential_fd is None and status_fd is not None:
        raise BubblewrapError("A child-status descriptor requires credential IPC.")
    if credential_fd is not None and status_fd == credential_fd:
        raise BubblewrapError("Credential and child-status descriptors must be distinct.")
    if credential_fd is not None and not all(
        isinstance(value, str) and value for value in (plugin_id, component_id, instance_id)
    ):
        raise BubblewrapError("Integration credential identity is incomplete.")

    bootstrap = tuple(bootstrap_argv)
    expected_bootstrap = build_integration_sandbox_bootstrap_argv(
        launch_spec,
        policy,
        application_package=app_package,
        runtime_roots=runtime,
        credential_fd=credential_fd,
        plugin_id=plugin_id,
        component_id=component_id,
        instance_id=instance_id,
    )
    if bootstrap != expected_bootstrap:
        raise BubblewrapError(
            "Integration bootstrap arguments do not match the trusted sandbox bootstrap contract."
        )

    executable_path = Path(launch_spec.executable)
    if provider_environment is None:
        if not any(_is_ancestor(root, executable_path) for root in runtime):
            raise BubblewrapError("Trusted runtime roots must contain the Integration interpreter.")
    elif not _is_ancestor(provider_environment, executable_path):
        raise BubblewrapError("Provider environment must contain the Integration interpreter.")
    if not Path(launch_spec.argv[0]).is_relative_to(integration_package):
        raise BubblewrapError("Integration entrypoint must be inside its installed package.")
    cwd_path = _trusted_directory(
        launch_spec.cwd, label="Integration working directory"
    )
    if not any(_is_ancestor(root, cwd_path) for root, _ in mounts):
        raise BubblewrapError("Integration working directory must be inside an approved mount.")

    return _build_base_bubblewrap_command(
        executable,
        policy,
        mounts=mounts,
        cwd=launch_spec.cwd,
        command_argv=bootstrap,
        environment=environment,
        status_fd=status_fd,
        cgroup_enforced=cgroup_enforced,
    )


__all__ = ["BubblewrapError", "build_bubblewrap_command", "build_integration_bubblewrap_command"]
