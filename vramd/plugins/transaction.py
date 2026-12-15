"""Application-level plugin installation and registry transaction."""
from __future__ import annotations

from dataclasses import dataclass
import os
import shutil
import stat
from pathlib import Path

from .installation import PackageInstallationResult, _is_reparse_point, install_package
from .package import inspect_package
from .registry import PluginRegistry, PluginRegistryEntry


class PluginInstallTransactionError(RuntimeError):
    """A package installation and registry transaction did not complete."""

    __slots__ = ("code", "plugin_id", "registration_error", "rollback_error")

    def __init__(
        self,
        code: str,
        message: str,
        *,
        plugin_id: str | None = None,
        registration_error: Exception | None = None,
        rollback_error: Exception | None = None,
    ) -> None:
        self.code = code
        self.plugin_id = plugin_id
        self.registration_error = registration_error
        self.rollback_error = rollback_error
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class PluginInstallResult:
    """Successful package installation plus its committed registry record."""

    installation: PackageInstallationResult
    registry_entry: PluginRegistryEntry


def _directory_identity(path: Path) -> tuple[int, int, int]:
    info = path.lstat()
    if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise OSError("installed target is no longer a real directory")
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


def _rollback_installation(path: Path, identity: tuple[int, int, int]) -> None:
    current = _directory_identity(path)
    if current != identity:
        raise OSError("installed target changed before rollback; refusing to remove it")
    shutil.rmtree(path)


def install_and_register(
    source_path: str | os.PathLike[str],
    managed_root: str | os.PathLike[str],
    registry: PluginRegistry,
) -> PluginInstallResult:
    """Install a package and register it, rolling back only this install on failure."""
    inspection = inspect_package(source_path)
    plugin = inspection.manifest["plugin"]
    plugin_id = plugin["id"]
    if registry.get_entry(plugin_id) is not None:
        raise PluginInstallTransactionError(
            "already_registered",
            "A plugin with this id is already registered.",
            plugin_id=plugin_id,
        )

    installation = install_package(source_path, managed_root)
    try:
        identity = _directory_identity(installation.install_dir)
    except OSError as exc:
        raise PluginInstallTransactionError(
            "installation_identity_unavailable",
            "Installed package could not be safely identified for registration.",
            plugin_id=plugin_id,
            registration_error=exc,
        ) from exc

    if installation.plugin_id != plugin_id or installation.plugin_version != plugin["version"]:
        try:
            _rollback_installation(installation.install_dir, identity)
        except Exception as rollback_error:
            raise PluginInstallTransactionError(
                "rollback_failed",
                f"Package changed between inspection and installation, and rollback failed: {rollback_error}",
                plugin_id=installation.plugin_id,
                rollback_error=rollback_error,
            ) from rollback_error
        raise PluginInstallTransactionError(
            "source_changed",
            "Package identity or version changed between inspection and installation; the new directory was rolled back.",
            plugin_id=installation.plugin_id,
        )

    try:
        entry = registry.register_installation(installation.plugin_id, installation.plugin_version)
    except Exception as registration_error:
        try:
            _rollback_installation(installation.install_dir, identity)
        except Exception as rollback_error:
            raise PluginInstallTransactionError(
                "rollback_failed",
                f"Plugin registration failed and the new installation could not be safely rolled back: {rollback_error}",
                plugin_id=plugin_id,
                registration_error=registration_error,
                rollback_error=rollback_error,
            ) from registration_error
        raise PluginInstallTransactionError(
            "registration_failed",
            f"Plugin registration failed; the newly installed package was rolled back: {registration_error}",
            plugin_id=plugin_id,
            registration_error=registration_error,
        ) from registration_error

    return PluginInstallResult(installation, entry)


__all__ = [
    "PluginInstallResult",
    "PluginInstallTransactionError",
    "install_and_register",
]
