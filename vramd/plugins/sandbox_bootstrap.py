"""Trusted single-process bootstrap for Linux plugin sandbox enforcement.

Bubblewrap executes this bootstrap instead of executing the plugin entrypoint
directly. The bootstrap applies Landlock and seccomp before running plugin code
in-process, so process-execution denial can remain active without needing a
post-filter execve. The application package directory is mounted read-only.
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
import stat
from typing import Sequence

from .runtime import PluginLaunchSpec
from .sandbox_policy import (
    FilesystemAccess,
    FilesystemGrant,
    SandboxPolicy,
    SandboxResourceLimits,
)
from .sandbox_network import network_configuration_files


_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_MAX_POLICY_PAYLOAD_BYTES = 128 * 1024


class SandboxBootstrapError(ValueError):
    """The trusted sandbox bootstrap command could not be constructed."""


def _real_directory(raw: str | Path, *, label: str) -> Path:
    path = Path(raw)
    if not path.is_absolute():
        raise SandboxBootstrapError(f"{label} must be an absolute path.")
    try:
        current = Path(path.anchor)
        for part in path.parts[1:]:
            current = current / part
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise SandboxBootstrapError(f"{label} cannot contain symlinks or non-directory components.")
        return path.resolve(strict=True)
    except SandboxBootstrapError:
        raise
    except OSError as exc:
        raise SandboxBootstrapError(f"{label} is unavailable.") from exc

def _policy_payload(policy: SandboxPolicy) -> str:
    value = {
        "filesystem": [
            {"path": grant.path, "access": grant.access.value}
            for grant in policy.filesystem
        ],
        "network_access": policy.network_access,
        "process_execution": policy.process_execution,
        "environment_variables": list(policy.environment_variables),
        "system_information": policy.system_information,
        "device_access": policy.device_access,
        "clipboard_access": policy.clipboard_access,
        "desktop_automation": policy.desktop_automation,
        "resource_limits": {
            "memory_bytes": policy.resource_limits.memory_bytes,
            "process_count": policy.resource_limits.process_count,
            "open_files": policy.resource_limits.open_files,
            "cpu_seconds": policy.resource_limits.cpu_seconds,
        },
    }
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    if len(payload.encode("ascii")) > _MAX_POLICY_PAYLOAD_BYTES:
        raise SandboxBootstrapError("Effective sandbox policy exceeds the bootstrap argument limit.")
    return payload


def _with_bootstrap_read_grants(
    policy: SandboxPolicy,
    *,
    application_package: Path,
    runtime_roots: Sequence[Path],
) -> SandboxPolicy:
    grants = list(policy.filesystem)
    existing = {Path(item.path) for item in grants}
    for root in (application_package, *runtime_roots):
        if root not in existing:
            grants.append(FilesystemGrant(str(root), FilesystemAccess.READ_ONLY))
            existing.add(root)
    if policy.network_access:
        for _source, destination in network_configuration_files():
            if destination not in existing:
                grants.append(FilesystemGrant(str(destination), FilesystemAccess.READ_ONLY))
                existing.add(destination)
    return SandboxPolicy(
        filesystem=tuple(grants),
        network_access=policy.network_access,
        process_execution=policy.process_execution,
        environment_variables=policy.environment_variables,
        system_information=policy.system_information,
        device_access=policy.device_access,
        clipboard_access=policy.clipboard_access,
        desktop_automation=policy.desktop_automation,
        resource_limits=policy.resource_limits,
    )


_BOOTSTRAP_SOURCE = r'''
import json
import os
import runpy
import socket
import sys

application_package, policy_json, plugin_id, entrypoint, credential_fd = sys.argv[1:6]
application_root = os.path.dirname(application_package)
sys.path.insert(0, application_root)

from vramd.plugins.sandbox_policy import (
    FilesystemAccess, FilesystemGrant, SandboxPolicy, SandboxResourceLimits
)
from vramd.plugins.unix_credential_channel import (
    announce_unix_credential_channel, receive_unix_credential_frame
)
from vramd.plugins.credential_channel import decode_credential_frame

credential_endpoint = (
    socket.socket(fileno=int(credential_fd)) if credential_fd != "-1" else None
)

raw = json.loads(policy_json)
policy = SandboxPolicy(
    filesystem=tuple(
        FilesystemGrant(item["path"], FilesystemAccess(item["access"]))
        for item in raw["filesystem"]
    ),
    network_access=raw["network_access"],
    process_execution=raw["process_execution"],
    environment_variables=tuple(raw["environment_variables"]),
    system_information=raw["system_information"],
    device_access=raw["device_access"],
    clipboard_access=raw["clipboard_access"],
    desktop_automation=raw["desktop_automation"],
    resource_limits=SandboxResourceLimits(**raw["resource_limits"]),
)

from vramd.plugins.landlock import apply_landlock_policy
from vramd.plugins.seccomp import (
    apply_seccomp_policy, load_seccomp_library, verify_single_threaded_bootstrap
)
from vramd.plugins.unix_credential_channel import announce_unix_credential_channel

# Load all trusted bootstrap modules before installing irreversible controls.
# Plugin code itself is not imported or executed until both controls succeed.
# Wrap the inherited descriptor before seccomp blocks socket metadata operations.
fd = int(credential_fd)
endpoint = socket.socket(fileno=fd)

# Verify the bootstrap is single-threaded while procfs task metadata is still
# readable. Landlock intentionally removes access to /proc/self/task.
verify_single_threaded_bootstrap()
# ctypes.util.find_library may invoke a compiler and create temporary files.
# Resolve and load libseccomp before Landlock removes write access to /tmp.
seccomp_library = load_seccomp_library()
apply_landlock_policy(policy)

# Complete the one-time trusted-process handshake before seccomp removes
# socket metadata and creation operations. No plugin code has run at this point.
announce_unix_credential_channel(endpoint, plugin_id)

apply_seccomp_policy(
    policy, thread_state_verified=True, library=seccomp_library
)
os.environ["BVR_CREDENTIAL_FD"] = str(fd)
sys.argv = [entrypoint]
runpy.run_path(entrypoint, run_name="__main__")
'''


def build_sandbox_bootstrap_argv(
    launch_spec: PluginLaunchSpec,
    policy: SandboxPolicy,
    *,
    application_package: str | Path,
    runtime_roots: Sequence[str | Path],
    plugin_id: str,
    credential_fd: int,
) -> tuple[str, ...]:
    """Build the trusted Python command that enforces policy before plugin code."""
    if not isinstance(launch_spec, PluginLaunchSpec):
        raise TypeError("launch_spec must be a PluginLaunchSpec.")
    if not isinstance(policy, SandboxPolicy):
        raise TypeError("policy must be a SandboxPolicy.")
    if not isinstance(plugin_id, str) or not _PLUGIN_ID.fullmatch(plugin_id):
        raise SandboxBootstrapError("Plugin identifier is invalid.")
    if isinstance(credential_fd, bool) or not isinstance(credential_fd, int) or credential_fd < 3:
        raise SandboxBootstrapError("Credential descriptor must be an integer >= 3.")

    app_package = _real_directory(application_package, label="Application package directory")
    raw_runtime_roots = tuple(runtime_roots)
    if not raw_runtime_roots:
        raise SandboxBootstrapError("At least one runtime root is required.")
    try:
        runtime = tuple(_real_directory(item, label="Runtime root") for item in raw_runtime_roots)
    except SandboxBootstrapError as exc:
        raise SandboxBootstrapError("runtime roots must be existing absolute real directories.") from exc
    effective = _with_bootstrap_read_grants(
        policy, application_package=app_package, runtime_roots=runtime
    )
    # Validate that the application package and runtime grants do not widen or
    # overlap any existing policy grant.
    return (
        launch_spec.executable,
        "-I",
        "-B",
        "-c",
        _BOOTSTRAP_SOURCE,
        str(app_package),
        _policy_payload(effective),
        plugin_id,
        launch_spec.entrypoint,
        str(credential_fd),
    )


_INTEGRATION_BOOTSTRAP_SOURCE = r'''
import json
import os
import runpy
import socket
import sys

application_package, policy_json, argv_json, cwd, package_root, dependency_root, provider_root, provider_purelib, provider_platlib, credential_fd, plugin_id, component_id, instance_id = sys.argv[1:14]
provider_real_root = os.path.realpath(provider_root) if provider_root else None
base_sys_path = [
    item for item in sys.path
    if item
    and "site-packages" not in item
    and "dist-packages" not in item
    and not (
        provider_real_root
        and (
            os.path.realpath(item) == provider_real_root
            or os.path.realpath(item).startswith(provider_real_root + os.sep)
        )
    )
]
application_root = os.path.dirname(application_package)
sys.path.insert(0, application_root)

from vramd.plugins.sandbox_policy import (
    FilesystemAccess, FilesystemGrant, SandboxPolicy, SandboxResourceLimits
)
from vramd.plugins.unix_credential_channel import (
    announce_unix_credential_channel, receive_unix_credential_frame
)
from vramd.plugins.credential_channel import decode_credential_frame

credential_endpoint = (
    socket.socket(fileno=int(credential_fd)) if credential_fd != "-1" else None
)

raw = json.loads(policy_json)
policy = SandboxPolicy(
    filesystem=tuple(
        FilesystemGrant(item["path"], FilesystemAccess(item["access"]))
        for item in raw["filesystem"]
    ),
    network_access=raw["network_access"],
    process_execution=raw["process_execution"],
    environment_variables=tuple(raw["environment_variables"]),
    system_information=raw["system_information"],
    device_access=raw["device_access"],
    clipboard_access=raw["clipboard_access"],
    desktop_automation=raw["desktop_automation"],
    resource_limits=SandboxResourceLimits(**raw["resource_limits"]),
)

from vramd.plugins.landlock import apply_landlock_policy
from vramd.plugins.seccomp import (
    apply_seccomp_policy, load_seccomp_library, verify_single_threaded_bootstrap
)

verify_single_threaded_bootstrap()
seccomp_library = load_seccomp_library()
apply_landlock_policy(policy)

# Complete the private handshake and receive the bounded frame before seccomp
# removes socket metadata operations. No Integration entrypoint code has run.
__bettervramd_credentials__ = {}
if credential_endpoint is not None:
    try:
        announce_unix_credential_channel(credential_endpoint, plugin_id)
        credential_frame = receive_unix_credential_frame(credential_endpoint, timeout=15.0)
        try:
            frame_plugin, frame_component, frame_instance, credential_values = decode_credential_frame(
                credential_frame,
                expected_plugin_id=plugin_id,
                expected_component_id=component_id,
                expected_instance_id=instance_id,
            )
            __bettervramd_credentials__ = credential_values
        finally:
            credential_frame[:] = bytes(len(credential_frame))
    finally:
        credential_endpoint.close()

apply_seccomp_policy(
    policy, thread_state_verified=True, library=seccomp_library
)

# -I -S starts without environment, user-site, or site-package injection.
# Restore the interpreter-only path, then add only the selected dependency source.
argv = json.loads(argv_json)
entrypoint_root = os.path.dirname(argv[0])
if provider_root:
    sys.path[:] = [provider_purelib, provider_platlib, entrypoint_root, package_root, *base_sys_path]
else:
    sys.path[:] = [dependency_root, entrypoint_root, package_root, *base_sys_path]

os.chdir(cwd)
sys.argv = argv
runpy.run_path(
    argv[0],
    run_name="__main__",
    init_globals={"__bettervramd_credentials__": __bettervramd_credentials__},
)
'''


def build_integration_sandbox_bootstrap_argv(
    launch_spec: "IntegrationLaunchSpec",
    policy: SandboxPolicy,
    *,
    application_package: str | Path,
    runtime_roots: Sequence[str | Path],
    credential_fd: int | None = None,
    plugin_id: str = "",
    component_id: str = "",
    instance_id: str = "",
) -> tuple[str, ...]:
    """Build the trusted bootstrap for a package- or provider-backed Integration."""
    from .integration_launch import IntegrationLaunchSpec

    if not isinstance(launch_spec, IntegrationLaunchSpec):
        raise TypeError("launch_spec must be an IntegrationLaunchSpec.")
    if not isinstance(policy, SandboxPolicy):
        raise TypeError("policy must be a SandboxPolicy.")
    if credential_fd is not None and (
        isinstance(credential_fd, bool) or not isinstance(credential_fd, int) or credential_fd < 3
    ):
        raise SandboxBootstrapError("A valid private credential descriptor is required.")
    if credential_fd is not None and not all(
        isinstance(value, str) and value for value in (plugin_id, component_id, instance_id)
    ):
        raise SandboxBootstrapError("Integration credential identity is incomplete.")

    app_package = _real_directory(
        application_package, label="Application package directory"
    )
    raw_runtime_roots = tuple(runtime_roots)
    if not raw_runtime_roots:
        raise SandboxBootstrapError("At least one runtime root is required.")
    runtime = tuple(
        _real_directory(item, label="Runtime root")
        for item in raw_runtime_roots
    )
    package_root = _real_directory(
        launch_spec.package_root, label="Integration package root"
    )
    provider_root: Path | None = None
    provider_libraries: tuple[Path, Path] | None = None
    if launch_spec.provider_environment_root is None:
        dependency_root = _real_directory(
            launch_spec.dependency_root, label="Integration dependency root"
        )
        if not dependency_root.is_relative_to(package_root) or dependency_root == package_root:
            raise SandboxBootstrapError(
                "Integration dependencies must be inside their installed package."
            )
    else:
        provider_root = _real_directory(
            launch_spec.provider_environment_root,
            label="Python provider environment",
        )
        libraries = (
            _real_directory(launch_spec.provider_purelib, label="Python provider purelib"),
            _real_directory(launch_spec.provider_platlib, label="Python provider platlib"),
        )
        if any(not item.is_relative_to(provider_root) or item == provider_root for item in libraries):
            raise SandboxBootstrapError("Provider library directories must be inside their provider environment.")
        if provider_root == package_root or provider_root.is_relative_to(package_root) or package_root.is_relative_to(provider_root):
            raise SandboxBootstrapError("Provider environment and Integration package cannot overlap.")
        if any(provider_root.is_relative_to(root) or root.is_relative_to(provider_root) for root in (*runtime, app_package)):
            raise SandboxBootstrapError("Provider environment cannot overlap application or interpreter runtime roots.")
        executable_path = Path(launch_spec.executable)
        try:
            executable_info = executable_path.lstat()
            executable_target = executable_path.resolve(strict=True)
        except OSError as exc:
            raise SandboxBootstrapError("Provider Python interpreter is unavailable.") from exc
        if not stat.S_ISLNK(executable_info.st_mode):
            raise SandboxBootstrapError("Provider Python interpreter must be the manager-validated venv symlink.")
        if not executable_path.is_relative_to(provider_root):
            raise SandboxBootstrapError("Provider Python interpreter must be inside its provider environment.")
        if not any(executable_target.is_relative_to(root) for root in runtime):
            raise SandboxBootstrapError("Provider Python base interpreter must be inside an approved runtime root.")
        dependency_root = ""
        provider_libraries = libraries
    if package_root == app_package or package_root.is_relative_to(app_package) or app_package.is_relative_to(package_root):
        raise SandboxBootstrapError(
            "Integration package and application package roots cannot overlap."
        )
    if any(package_root.is_relative_to(root) or root.is_relative_to(package_root) for root in runtime):
        raise SandboxBootstrapError(
            "Integration package and shared interpreter runtime roots cannot overlap."
        )

    script = Path(launch_spec.argv[0])
    try:
        resolved_script = script.resolve(strict=True)
        executable_target = Path(launch_spec.executable).resolve(strict=True)
    except OSError as exc:
        raise SandboxBootstrapError("Integration entrypoint or interpreter is unavailable.") from exc
    if not script.is_file() or script.is_symlink() or resolved_script != script:
        raise SandboxBootstrapError(
            "Integration entrypoint must be an existing regular, non-symlink file."
        )
    if not resolved_script.is_relative_to(package_root):
        raise SandboxBootstrapError(
            "Integration entrypoint must be inside its installed package."
        )
    executable_path = Path(launch_spec.executable)
    if launch_spec.provider_environment_root is None:
        if not any(executable_path.is_relative_to(root) for root in runtime):
            raise SandboxBootstrapError(
                "Integration Python executable path must be inside an approved runtime root."
            )
        if not any(executable_target.is_relative_to(root) for root in runtime):
            raise SandboxBootstrapError(
                "Integration Python executable target must be inside an approved runtime root."
            )
    if not executable_target.is_file() or not os.access(executable_target, os.X_OK):
        raise SandboxBootstrapError(
            "Integration Python executable must be an executable regular file."
        )
    cwd = _real_directory(launch_spec.cwd, label="Integration working directory")
    if not cwd.is_relative_to(package_root):
        raise SandboxBootstrapError(
            "Integration working directory must be inside its installed package."
        )

    effective = _with_bootstrap_read_grants(
        policy,
        application_package=app_package,
        runtime_roots=(*runtime, package_root, *((provider_root,) if provider_root is not None else ())),
    )
    argv_json = json.dumps(
        list(launch_spec.argv), separators=(",", ":"), ensure_ascii=True
    )
    return (
        launch_spec.executable,
        "-I",
        "-S",
        "-B",
        "-c",
        _INTEGRATION_BOOTSTRAP_SOURCE,
        str(app_package),
        _policy_payload(effective),
        argv_json,
        str(cwd),
        str(package_root),
        str(dependency_root),
        "" if provider_root is None else str(provider_root),
        "" if provider_libraries is None else str(provider_libraries[0]),
        "" if provider_libraries is None else str(provider_libraries[1]),
        str(credential_fd if credential_fd is not None else -1),
        plugin_id,
        component_id,
        instance_id,
    )


__all__ = [
    "SandboxBootstrapError",
    "build_sandbox_bootstrap_argv",
    "build_integration_sandbox_bootstrap_argv",
]
