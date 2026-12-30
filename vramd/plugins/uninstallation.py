"""Safe application-level removal of registered plugin packages.

Uninstallation never imports or executes plugin code. It uses a same-root
quarantine rename so registry persistence can be rolled back safely.
"""
from __future__ import annotations

from dataclasses import dataclass
import os
import re
from pathlib import Path
import shutil
import stat
import uuid
from collections.abc import Callable

from .installation import _INSTALL_LOCK, _is_reparse_point
from .registry import PluginRegistry, PluginRegistryError
from .configuration import PluginConfigError
from .credentials import PluginCredentialError

_UNINSTALL_PREFIX = ".bvrplugin-uninstall-"


class PluginUninstallError(RuntimeError):
    """A plugin uninstall could not safely complete."""

    __slots__ = ("code", "plugin_id", "recovery_path")

    def __init__(
        self, code: str, message: str, *, plugin_id: str | None = None,
        recovery_path: Path | None = None,
    ) -> None:
        self.code = code
        self.plugin_id = plugin_id
        self.recovery_path = recovery_path
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class PluginUninstallResult:
    """Outcome of an uninstall after the registry commit decision."""

    plugin_id: str
    status: str
    cleanup_path: Path | None = None
    data_policy: str = "retain"
    configuration_cleanup: str = "retained"
    credentials_cleanup: str = "retained"


def _identity(path: Path) -> tuple[int, int, int]:
    info = path.lstat()
    if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise OSError("path is not a real directory")
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


def _assert_plain_tree(root: Path) -> None:
    """Reject links, reparse points, and special files anywhere in the tree."""
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if _is_reparse_point(info):
                    raise PluginUninstallError(
                        "unsafe_package_entry",
                        "Installed package contains a symlink or reparse point; refusing recursive removal.",
                    )
                if stat.S_ISDIR(info.st_mode):
                    pending.append(Path(entry.path))
                elif not stat.S_ISREG(info.st_mode):
                    raise PluginUninstallError(
                        "unsafe_package_entry",
                        "Installed package contains a non-regular filesystem entry; refusing removal.",
                    )


def _restore(quarantine: Path, destination: Path, identity: tuple[int, int, int]) -> None:
    if destination.exists() or destination.is_symlink():
        raise OSError("original installation path is occupied; refusing to overwrite it")
    if _identity(quarantine) != identity:
        raise OSError("quarantined directory identity changed; refusing to restore it")
    os.rename(quarantine, destination)


def _acquire_lock(root: Path) -> tuple[Path, int]:
    lock_path = root / _INSTALL_LOCK
    try:
        descriptor = os.open(
            lock_path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        )
    except FileExistsError as exc:
        raise PluginUninstallError("plugin_manager_busy", "Another plugin package operation is in progress.") from exc
    except OSError as exc:
        raise PluginUninstallError("plugin_lock_failed", "Could not acquire the plugin package operation lock.") from exc
    return lock_path, descriptor


def uninstall_plugin(
    plugin_id: str,
    managed_root: str | os.PathLike[str],
    registry: PluginRegistry,
    *,
    data_policy: str = "retain",
    config_store=None,
    credential_store=None,
    before_registry_commit: Callable[[Path | None], None] | None = None,
) -> PluginUninstallResult:
    """Unregister and remove one package, then apply an explicit data policy."""
    if not isinstance(data_policy, str) or data_policy not in {"retain", "delete"}:
        raise PluginUninstallError("invalid_data_policy", "Data policy must be 'retain' or 'delete'.")
    
    def cleanup_data(status: str, cleanup_path: Path | None = None) -> PluginUninstallResult:
        config_result = "retained" if data_policy == "retain" else "complete"
        credentials_result = "retained" if data_policy == "retain" else "complete"
        if data_policy == "delete":
            if config_store is not None:
                try:
                    config_store._delete_plugin_config_after_uninstall(plugin_id)
                except PluginConfigError:
                    config_result = "failed"
                except Exception:
                    config_result = "failed"
            else:
                config_result = "pending"
            if credential_store is not None:
                try:
                    credential_store._delete_plugin_credentials_after_uninstall(plugin_id)
                except PluginCredentialError:
                    credentials_result = "failed"
                except Exception:
                    credentials_result = "failed"
            else:
                credentials_result = "pending"
        return PluginUninstallResult(
            plugin_id, status, cleanup_path, data_policy,
            config_result, credentials_result,
        )
    try:
        entry = registry.get_entry(plugin_id)
    except PluginRegistryError as exc:
        raise PluginUninstallError(exc.code, str(exc), plugin_id=plugin_id) from exc
    if entry is None:
        raise PluginUninstallError("not_registered", "Plugin is not registered as installed.", plugin_id=plugin_id)

    root = Path(managed_root).expanduser().absolute()
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        root_info = root.lstat()
    except OSError as exc:
        raise PluginUninstallError(
            "managed_root_unavailable", "Managed plugin root could not be created or inspected.",
            plugin_id=plugin_id,
        ) from exc

    if _is_reparse_point(root_info) or not stat.S_ISDIR(root_info.st_mode):
        raise PluginUninstallError("unsafe_managed_root", "Managed plugin root must be a real, non-linked directory.", plugin_id=plugin_id)
    if os.name == "posix":
        try:
            os.chmod(root, 0o700)
        except OSError as exc:
            raise PluginUninstallError("managed_root_unavailable", "Managed plugin root permissions could not be secured.", plugin_id=plugin_id) from exc

    lock_path, lock_descriptor = _acquire_lock(root)
    try:
        # Re-read after acquiring the shared install/uninstall lock.
        try:
            entry = registry.get_entry(plugin_id)
        except PluginRegistryError as exc:
            raise PluginUninstallError(exc.code, str(exc), plugin_id=plugin_id) from exc
        if entry is None:
            raise PluginUninstallError("not_registered", "Plugin is not registered as installed.", plugin_id=plugin_id)

        destination = root / entry.install_dir
        try:
            identity = _identity(destination)
        except FileNotFoundError:
            if before_registry_commit is not None:
                try:
                    before_registry_commit(None)
                except Exception:
                    raise
            try:
                registry.unregister_installation(plugin_id)
            except Exception as exc:
                if before_registry_commit is not None:
                    raise PluginUninstallError(
                        "recovery_required",
                        "Dependency graph removal committed, but stale registry removal is pending.",
                        plugin_id=plugin_id,
                        recovery_path=None,
                    ) from exc
                raise PluginUninstallError(
                    "registry_update_failed", "The missing installation could not be removed from the registry.",
                    plugin_id=plugin_id,
                ) from exc
            return cleanup_data("removed_missing")
        except OSError as exc:
            raise PluginUninstallError(
                "unsafe_installation", "Registered installation is not a safe real directory.",
                plugin_id=plugin_id,
            ) from exc

        try:
            _assert_plain_tree(destination)
        except PluginUninstallError:
            raise
        except OSError as exc:
            raise PluginUninstallError(
                "package_inspection_failed", "Installed package contents could not be safely inspected.",
                plugin_id=plugin_id,
            ) from exc
        quarantine: Path | None = None
        for _attempt in range(8):
            candidate = root / f"{_UNINSTALL_PREFIX}{plugin_id}-{uuid.uuid4().hex}"
            try:
                candidate.lstat()
            except FileNotFoundError:
                quarantine = candidate
                break
            except OSError as exc:
                raise PluginUninstallError(
                    "quarantine_unavailable", "Could not safely inspect a quarantine destination.",
                    plugin_id=plugin_id,
                ) from exc
        if quarantine is None:
            raise PluginUninstallError(
                "quarantine_collision", "Could not allocate a unique uninstall quarantine name.",
                plugin_id=plugin_id,
            )
        try:
            os.rename(destination, quarantine)
        except OSError as exc:
            raise PluginUninstallError(
                "quarantine_failed", "Could not move the package into its private uninstall quarantine.",
                plugin_id=plugin_id,
            ) from exc

        try:
            if _identity(quarantine) != identity:
                raise OSError("quarantined directory identity changed during rename")
            _assert_plain_tree(quarantine)
        except Exception as exc:
            try:
                _restore(quarantine, destination, identity)
            except Exception as restore_error:
                raise PluginUninstallError(
                    "recovery_required",
                    f"Package was quarantined but could not be safely restored: {restore_error}",
                    plugin_id=plugin_id, recovery_path=quarantine,
                ) from exc
            if isinstance(exc, PluginUninstallError):
                raise
            raise PluginUninstallError("unsafe_installation", "Package changed during quarantine; uninstall was aborted.", plugin_id=plugin_id) from exc

        graph_committed = False
        if before_registry_commit is not None:
            try:
                before_registry_commit(quarantine)
                graph_committed = True
            except Exception:
                try:
                    _restore(quarantine, destination, identity)
                except Exception as restore_error:
                    raise PluginUninstallError(
                        "recovery_required",
                        f"Dependency graph commit failed and the package could not be restored: {restore_error}",
                        plugin_id=plugin_id, recovery_path=quarantine,
                    )
                raise

        try:
            removed = registry.unregister_installation(plugin_id)
            if not removed:
                raise PluginRegistryError("not_registered", "Plugin registry entry disappeared during uninstall.")
        except Exception as registry_error:
            if graph_committed:
                raise PluginUninstallError(
                    "recovery_required",
                    "Dependency graph removal committed, but registry removal is pending; the package remains quarantined.",
                    plugin_id=plugin_id, recovery_path=quarantine,
                ) from registry_error
            try:
                _restore(quarantine, destination, identity)
            except Exception as restore_error:
                raise PluginUninstallError(
                    "recovery_required",
                    f"Registry update failed and the package could not be restored: {restore_error}",
                    plugin_id=plugin_id, recovery_path=quarantine,
                ) from registry_error
            raise PluginUninstallError(
                "registry_update_failed", "Registry update failed; the package was restored.",
                plugin_id=plugin_id,
            ) from registry_error

        # Registry removal is committed. A cleanup failure must not resurrect
        # the registry record; expose the quarantine path for later recovery.
        try:
            if _identity(quarantine) != identity:
                raise OSError("quarantined directory identity changed before cleanup")
            _assert_plain_tree(quarantine)
            shutil.rmtree(quarantine)
        except Exception:
            return cleanup_data("removed_cleanup_pending", quarantine)
        return cleanup_data("removed")
    finally:
        os.close(lock_descriptor)
        try:
            lock_path.unlink()
        except OSError:
            pass


def recover_committed_uninstall(
    plugin_id: str,
    managed_root: str | os.PathLike[str],
    registry: PluginRegistry,
    *,
    quarantine_path: str | os.PathLike[str] | None,
    quarantine_identity: list[int] | tuple[int, int, int] | None,
) -> None:
    """Finish registry/quarantine cleanup after the dependency graph committed."""
    if not isinstance(plugin_id, str) or not re.fullmatch(r"^[a-z][a-z0-9._-]{1,63}$", plugin_id):
        raise PluginUninstallError("invalid_plugin_id", "Plugin identity is invalid.", plugin_id=plugin_id)
    root = Path(managed_root).expanduser().absolute()
    try:
        root.mkdir(parents=True, exist_ok=True, mode=0o700)
        root_info = root.lstat()
    except OSError as exc:
        raise PluginUninstallError(
            "recovery_required", "Managed plugin root is unavailable during uninstall recovery.",
            plugin_id=plugin_id,
        ) from exc
    if _is_reparse_point(root_info) or not stat.S_ISDIR(root_info.st_mode):
        raise PluginUninstallError(
            "recovery_required", "Managed plugin root is not a real directory during uninstall recovery.",
            plugin_id=plugin_id,
        )

    lock_path, lock_descriptor = _acquire_lock(root)
    try:
        quarantine = None
        expected_identity = None
        if quarantine_identity is not None:
            if (
                not isinstance(quarantine_identity, (list, tuple))
                or len(quarantine_identity) != 3
                or any(type(value) is not int for value in quarantine_identity)
            ):
                raise PluginUninstallError(
                    "recovery_required", "Journaled quarantine identity is invalid.", plugin_id=plugin_id
                )
            expected_identity = tuple(quarantine_identity)
        if quarantine_path is None and expected_identity is not None:
            raise PluginUninstallError(
                "recovery_required", "Journaled quarantine identity has no matching path.",
                plugin_id=plugin_id,
            )
        if quarantine_path is not None:
            quarantine = Path(quarantine_path).expanduser().absolute()
            if (
                quarantine.parent != root
                or not quarantine.name.startswith(f"{_UNINSTALL_PREFIX}{plugin_id}-")
            ):
                raise PluginUninstallError(
                    "recovery_required", "Journaled quarantine path is outside the expected package root.",
                    plugin_id=plugin_id,
                )
            try:
                actual_identity = _identity(quarantine)
            except FileNotFoundError:
                actual_identity = None
            except OSError as exc:
                raise PluginUninstallError(
                    "recovery_required", "Journaled quarantine directory is not safe to inspect.",
                    plugin_id=plugin_id, recovery_path=quarantine,
                ) from exc
            if actual_identity is not None:
                if expected_identity is None or actual_identity != expected_identity:
                    raise PluginUninstallError(
                        "recovery_required", "Journaled quarantine directory identity does not match.",
                        plugin_id=plugin_id, recovery_path=quarantine,
                    )
                _assert_plain_tree(quarantine)

        # The package id may have been reinstalled while this committed
        # removal remains cleanup-pending (for example, because OS credential
        # cleanup is unavailable). Never let recovery of the old operation
        # unregister the replacement's registry entry. The uninstall protocol
        # renames the old package into quarantine before unregistering it, so a
        # package directory at the canonical destination now belongs to a
        # subsequent installation.
        destination = root / plugin_id
        replacement_present = destination.exists() or destination.is_symlink()
        try:
            if not replacement_present and registry.get_entry(plugin_id) is not None:
                registry.unregister_installation(plugin_id)
        except Exception as exc:
            raise PluginUninstallError(
                "recovery_required", "Registry removal is still pending during uninstall recovery.",
                plugin_id=plugin_id, recovery_path=quarantine,
            ) from exc

        if quarantine is not None and quarantine.exists():
            try:
                if expected_identity is None or _identity(quarantine) != expected_identity:
                    raise OSError("quarantine identity changed before recovery cleanup")
                _assert_plain_tree(quarantine)
                shutil.rmtree(quarantine)
            except Exception as exc:
                raise PluginUninstallError(
                    "recovery_required", "Quarantined package cleanup is still pending.",
                    plugin_id=plugin_id, recovery_path=quarantine,
                ) from exc
    finally:
        os.close(lock_descriptor)
        try:
            lock_path.unlink()
        except OSError:
            pass



__all__ = ["PluginUninstallError", "PluginUninstallResult", "uninstall_plugin", "recover_committed_uninstall"]
