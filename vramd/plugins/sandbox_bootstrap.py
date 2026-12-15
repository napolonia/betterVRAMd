"""Trusted single-process bootstrap for Linux plugin sandbox enforcement.

Bubblewrap executes this bootstrap instead of executing the plugin entrypoint
directly. The bootstrap applies Landlock and seccomp before running plugin code
in-process, so process-execution denial can remain active without needing a
post-filter execve. The application package directory is mounted read-only.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Sequence

from .runtime import PluginLaunchSpec
from .sandbox_policy import (
    FilesystemAccess,
    FilesystemGrant,
    SandboxPolicy,
    SandboxResourceLimits,
)


class SandboxBootstrapError(ValueError):
    """The trusted sandbox bootstrap command could not be constructed."""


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
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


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
from vramd.plugins.seccomp import apply_seccomp_policy
from vramd.plugins.unix_credential_channel import announce_unix_credential_channel

# Install filesystem restrictions before syscall restrictions. Do not import
# or execute plugin code until both have succeeded.
apply_landlock_policy(policy)
apply_seccomp_policy(policy)

fd = int(credential_fd)
endpoint = socket.socket(fileno=fd)
announce_unix_credential_channel(endpoint, plugin_id)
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
    if (
        not isinstance(plugin_id, str)
        or not plugin_id
        or len(plugin_id) > 64
        or not plugin_id[0].islower()
        or any(char not in "abcdefghijklmnopqrstuvwxyz0123456789._-" for char in plugin_id)
    ):
        raise SandboxBootstrapError("Plugin identifier is invalid.")
    if isinstance(credential_fd, bool) or not isinstance(credential_fd, int) or credential_fd < 3:
        raise SandboxBootstrapError("Credential descriptor must be an integer >= 3.")

    app_package = Path(application_package)
    if not app_package.is_absolute() or not app_package.is_dir() or app_package.is_symlink():
        raise SandboxBootstrapError("Application package directory must be an existing absolute real directory.")
    runtime = tuple(Path(item) for item in runtime_roots)
    if not runtime:
        raise SandboxBootstrapError("At least one runtime root is required.")
    for root in runtime:
        if not root.is_absolute() or not root.is_dir() or root.is_symlink():
            raise SandboxBootstrapError("Runtime roots must be existing absolute real directories.")

    effective = _with_bootstrap_read_grants(
        policy, application_package=app_package, runtime_roots=runtime
    )
    # Validate that the application package and runtime grants do not widen or
    # overlap any existing policy grant.
    effective.__post_init__()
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


__all__ = [
    "SandboxBootstrapError",
    "build_sandbox_bootstrap_argv",
]
