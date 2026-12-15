"""Application-owned plugin sandbox policy model and fail-closed resolution.

This module computes effective policy only. It does not claim that a policy is
enforced; a platform launcher must translate every granted capability into OS
controls and refuse launch when it cannot enforce the complete policy.
"""
from __future__ import annotations

from dataclasses import dataclass, fields
from enum import StrEnum
import os
from pathlib import Path, PurePath
from typing import Any


class SandboxPolicyError(ValueError):
    """Invalid or unsafe sandbox policy."""


class FilesystemAccess(StrEnum):
    DENIED = "denied"
    READ_ONLY = "read_only"
    READ_WRITE = "read_write"


@dataclass(frozen=True, slots=True)
class FilesystemGrant:
    """One absolute filesystem root and the maximum access granted beneath it."""

    path: str
    access: FilesystemAccess

    def __post_init__(self) -> None:
        if not isinstance(self.path, str) or not self.path or "\x00" in self.path:
            raise SandboxPolicyError("Filesystem grant path must be a non-empty path.")
        candidate = Path(self.path)
        if not candidate.is_absolute():
            raise SandboxPolicyError("Filesystem grant paths must be absolute.")
        if any(part == ".." for part in PurePath(self.path).parts):
            raise SandboxPolicyError("Filesystem grant paths cannot contain parent traversal.")
        if not isinstance(self.access, FilesystemAccess):
            raise SandboxPolicyError("Filesystem grant access is invalid.")


@dataclass(frozen=True, slots=True)
class SandboxResourceLimits:
    """Optional hard limits; None means the platform backend has no configured cap."""

    memory_bytes: int | None = None
    process_count: int | None = None
    open_files: int | None = None
    cpu_seconds: int | None = None

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if value is not None and (isinstance(value, bool) or not isinstance(value, int) or value <= 0):
                raise SandboxPolicyError(f"{field.name} must be a positive integer or None.")


@dataclass(frozen=True, slots=True)
class SandboxPolicy:
    """Complete effective capability policy for one plugin process."""

    filesystem: tuple[FilesystemGrant, ...] = ()
    network_access: bool = False
    process_execution: bool = False
    environment_variables: tuple[str, ...] = ()
    system_information: bool = False
    device_access: bool = False
    clipboard_access: bool = False
    desktop_automation: bool = False
    resource_limits: SandboxResourceLimits = SandboxResourceLimits()

    def __post_init__(self) -> None:
        if not isinstance(self.filesystem, tuple) or not all(
            isinstance(item, FilesystemGrant) for item in self.filesystem
        ):
            raise SandboxPolicyError("filesystem must be a tuple of FilesystemGrant values.")
        for name in (
            "network_access", "process_execution", "system_information",
            "device_access", "clipboard_access", "desktop_automation",
        ):
            if type(getattr(self, name)) is not bool:
                raise SandboxPolicyError(f"{name} must be a boolean.")
        if not isinstance(self.environment_variables, tuple):
            raise SandboxPolicyError("environment_variables must be a tuple.")
        normalized: list[str] = []
        for name in self.environment_variables:
            if (not isinstance(name, str) or not name or len(name) > 128
                    or "=" in name or "\x00" in name):
                raise SandboxPolicyError("Environment variable names must be valid names.")
            if name in normalized:
                raise SandboxPolicyError("Environment variable names must be unique.")
            normalized.append(name)
        if not isinstance(self.resource_limits, SandboxResourceLimits):
            raise SandboxPolicyError("resource_limits must be SandboxResourceLimits.")
        paths = [os.path.normcase(os.path.normpath(item.path)) for item in self.filesystem]
        if len(paths) != len(set(paths)):
            raise SandboxPolicyError("Filesystem grant paths must be unique.")
        for index, first in enumerate(paths):
            for second in paths[index + 1:]:
                try:
                    common = os.path.commonpath((first, second))
                except ValueError:
                    continue
                if common in (first, second):
                    raise SandboxPolicyError("Filesystem grant roots cannot overlap.")


@dataclass(frozen=True, slots=True)
class SandboxPolicyOverrides:
    """Per-plugin optional overrides; None inherits the current global default."""

    filesystem: tuple[FilesystemGrant, ...] | None = None
    network_access: bool | None = None
    process_execution: bool | None = None
    environment_variables: tuple[str, ...] | None = None
    system_information: bool | None = None
    device_access: bool | None = None
    clipboard_access: bool | None = None
    desktop_automation: bool | None = None
    resource_limits: SandboxResourceLimits | None = None

    def __post_init__(self) -> None:
        for field in fields(self):
            value = getattr(self, field.name)
            if value is None:
                continue
            if field.name == "filesystem":
                if not isinstance(value, tuple) or not all(isinstance(item, FilesystemGrant) for item in value):
                    raise SandboxPolicyError("filesystem override must be a tuple of FilesystemGrant values.")
            elif field.name == "environment_variables":
                if not isinstance(value, tuple):
                    raise SandboxPolicyError("environment_variables override must be a tuple.")
            elif field.name == "resource_limits":
                if not isinstance(value, SandboxResourceLimits):
                    raise SandboxPolicyError("resource_limits override must be SandboxResourceLimits.")
            elif type(value) is not bool:
                raise SandboxPolicyError(f"{field.name} override must be a boolean or None.")


def resolve_sandbox_policy(
    global_default: SandboxPolicy,
    plugin_override: SandboxPolicyOverrides | None = None,
) -> SandboxPolicy:
    """Resolve per-plugin values over global defaults without widening implicitly."""
    if not isinstance(global_default, SandboxPolicy):
        raise SandboxPolicyError("A valid global sandbox default is required.")
    if plugin_override is None:
        plugin_override = SandboxPolicyOverrides()
    if not isinstance(plugin_override, SandboxPolicyOverrides):
        raise SandboxPolicyError("Plugin sandbox override is invalid.")

    values: dict[str, Any] = {}
    for field in fields(SandboxPolicy):
        override = getattr(plugin_override, field.name)
        values[field.name] = getattr(global_default, field.name) if override is None else override
    return SandboxPolicy(**values)


def default_sandbox_policy(
    *,
    plugin_package: str,
    plugin_data: str,
    plugin_workspace: str,
) -> SandboxPolicy:
    """Build the restrictive baseline for a plugin package and private workspace."""
    return SandboxPolicy(
        filesystem=(
            FilesystemGrant(plugin_package, FilesystemAccess.READ_ONLY),
            FilesystemGrant(plugin_data, FilesystemAccess.READ_WRITE),
            FilesystemGrant(plugin_workspace, FilesystemAccess.READ_WRITE),
        ),
        network_access=False,
        process_execution=False,
        environment_variables=(),
        system_information=False,
        device_access=False,
        clipboard_access=False,
        desktop_automation=False,
        resource_limits=SandboxResourceLimits(),
    )


__all__ = [
    "FilesystemAccess",
    "FilesystemGrant",
    "SandboxPolicy",
    "SandboxPolicyError",
    "SandboxPolicyOverrides",
    "SandboxResourceLimits",
    "default_sandbox_policy",
    "resolve_sandbox_policy",
]
