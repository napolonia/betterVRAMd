"""Contracts for installing validated local plugin packages.

Installation materializes package data only. It never imports, launches, or
executes plugin code and does not mutate the plugin catalog.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .package import PackageFile


class PackageInstallationError(ValueError):
    """A plugin package could not be installed safely.

    The code attribute is a stable machine-readable identifier. Optional
    plugin_id and member fields identify the affected plugin/member when known.
    """

    __slots__ = ("code", "plugin_id", "member")

    def __init__(
        self,
        code: str,
        message: str,
        *,
        plugin_id: str | None = None,
        member: str | None = None,
    ) -> None:
        normalized_code = code.strip() if isinstance(code, str) else ""
        if not normalized_code:
            raise ValueError("package installation error code must be a non-empty string")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("package installation error message must be a non-empty string")
        if plugin_id is not None and (not isinstance(plugin_id, str) or not plugin_id):
            raise ValueError("package installation error plugin_id must be a non-empty string or None")
        if member is not None and (not isinstance(member, str) or not member):
            raise ValueError("package installation error member must be a non-empty string or None")
        self.code = normalized_code
        self.plugin_id = plugin_id
        self.member = member
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class PackageInstallationResult:
    """Immutable result for one committed package installation."""

    plugin_id: str
    plugin_version: str
    install_dir: Path
    files: tuple[PackageFile, ...]


__all__ = ["PackageInstallationError", "PackageInstallationResult"]
