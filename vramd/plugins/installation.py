"""Safe local installation of validated plugin package contents.

This module is deliberately filesystem-only. It does not register, enable,
import, launch, or execute installed plugin code.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import stat
import tempfile
from pathlib import Path

from .package import PackageFile


_STAGE_PREFIX = ".bvrplugin-staging-"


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


def default_plugin_root() -> Path:
    """Return the platform application-data directory for installed plugins."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base).expanduser() / "betterVRAMd" / "plugins"
        return Path.home() / "AppData" / "Local" / "betterVRAMd" / "plugins"

    data_home = os.environ.get("XDG_DATA_HOME")
    if data_home:
        return Path(data_home).expanduser() / "bettervramd" / "plugins"
    return Path.home() / ".local" / "share" / "bettervramd" / "plugins"


def _is_reparse_point(info: os.stat_result) -> bool:
    """Return whether metadata identifies a symlink or Windows reparse point."""
    if stat.S_ISLNK(info.st_mode):
        return True
    attributes = getattr(info, "st_file_attributes", 0)
    reparse_flag = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)
    return bool(attributes & reparse_flag)


def _ensure_managed_root(path: str | os.PathLike[str]) -> Path:
    """Create and validate the managed root without accepting a linked root."""
    try:
        root = Path(path).expanduser().absolute()
    except (OSError, TypeError, ValueError) as exc:
        raise PackageInstallationError(
            "invalid_managed_root", f"managed plugin root is not a valid path: {exc}"
        ) from exc

    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        info = root.lstat()
    except OSError as exc:
        raise PackageInstallationError(
            "managed_root_unavailable",
            f"managed plugin root could not be created or inspected: {exc}",
        ) from exc

    if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise PackageInstallationError(
            "unsafe_managed_root",
            "managed plugin root must be a real directory, not a link or reparse point",
        )

    if os.name == "posix":
        try:
            os.chmod(root, 0o700)
        except OSError as exc:
            raise PackageInstallationError(
                "managed_root_unavailable",
                f"managed plugin root permissions could not be secured: {exc}",
            ) from exc
    return root


def _create_staging_directory(managed_root: Path) -> Path:
    """Create a private staging directory directly beneath the managed root."""
    try:
        staging = Path(tempfile.mkdtemp(prefix=_STAGE_PREFIX, dir=managed_root))
        info = staging.lstat()
    except OSError as exc:
        raise PackageInstallationError(
            "staging_unavailable", f"could not create a plugin staging directory: {exc}"
        ) from exc

    if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise PackageInstallationError(
            "unsafe_staging_directory", "created staging path is not a real directory"
        )
    if os.name == "posix":
        try:
            os.chmod(staging, 0o700)
        except OSError as exc:
            try:
                staging.rmdir()
            except OSError:
                pass
            raise PackageInstallationError(
                "staging_unavailable",
                f"staging directory permissions could not be secured: {exc}",
            ) from exc
    return staging


__all__ = [
    "PackageInstallationError",
    "PackageInstallationResult",
    "default_plugin_root",
]
