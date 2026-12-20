"""Transactional replacement of an installed plugin package.

Updates replace package files and reconcile generated files declared by
archive-backed Service providers. Configuration and credential stores remain
outside this module and are intentionally untouched.
"""
from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import shutil
import stat
import uuid

from .installation import (
    PackageInstallationError,
    _INSTALL_LOCK,
    _create_staging_directory,
    _is_reparse_point,
    _materialize,
    _open_source,
)
from .package import PackageInspectionError, inspect_package
from .runtime_materialization import RuntimeMaterializationError, materialize_runtime_wheels
from .registry import PluginRegistry, PluginRegistryEntry, PluginRegistryError
from .installation_manager_state import InstallationManagerStateError, InstallationManagerStateStore
from .service_archive_environment import ServiceArchiveEnvironmentError, ServiceArchiveEnvironmentManager

_UPDATE_QUARANTINE_PREFIX = ".bvrplugin-update-"
_SEMVER = re.compile(
    r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)"
    r"(?:-((?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*)"
    r"(?:\.(?:0|[1-9]\d*|[0-9A-Za-z-]*[A-Za-z-][0-9A-Za-z-]*))*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?$"
)


class PluginUpdateError(RuntimeError):
    """A plugin package update could not safely complete."""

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
class PluginUpdateResult:
    """Outcome of a committed package update."""

    plugin_id: str
    plugin_version: str
    registry_entry: PluginRegistryEntry
    status: str
    cleanup_path: Path | None = None


def _version_parts(value: str):
    match = _SEMVER.fullmatch(value) if isinstance(value, str) else None
    if match is None:
        raise PluginUpdateError("invalid_version", "Plugin version is not valid semantic version syntax.")
    major, minor, patch, prerelease = match.groups()
    identifiers = tuple(prerelease.split(".")) if prerelease is not None else None
    return (int(major), int(minor), int(patch)), identifiers


def _compare_versions(left: str, right: str) -> int:
    """Return -1/0/1 using SemVer precedence; build metadata is ignored."""
    left_core, left_pre = _version_parts(left)
    right_core, right_pre = _version_parts(right)
    if left_core != right_core:
        return (left_core > right_core) - (left_core < right_core)
    if left_pre is None:
        return 0 if right_pre is None else 1
    if right_pre is None:
        return -1
    for a, b in zip(left_pre, right_pre):
        if a == b:
            continue
        a_numeric = a.isdigit()
        b_numeric = b.isdigit()
        if a_numeric and b_numeric:
            return (int(a) > int(b)) - (int(a) < int(b))
        if a_numeric != b_numeric:
            return -1 if a_numeric else 1
        return (a > b) - (a < b)
    return (len(left_pre) > len(right_pre)) - (len(left_pre) < len(right_pre))


def _directory_identity(path: Path) -> tuple[int, int, int]:
    info = path.lstat()
    if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise OSError("package path is not a real directory")
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


def _assert_plain_tree(root: Path) -> None:
    pending = [root]
    while pending:
        directory = pending.pop()
        with os.scandir(directory) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if _is_reparse_point(info):
                    raise OSError("package contains a symlink or reparse point")
                if stat.S_ISDIR(info.st_mode):
                    pending.append(Path(entry.path))
                elif not stat.S_ISREG(info.st_mode):
                    raise OSError("package contains a special filesystem entry")


def _acquire_lock(root: Path) -> tuple[Path, int]:
    lock_path = root / _INSTALL_LOCK
    try:
        descriptor = os.open(
            lock_path,
            os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
            0o600,
        )
    except FileExistsError as exc:
        raise PluginUpdateError("plugin_manager_busy", "Another plugin package operation is in progress.") from exc
    except OSError as exc:
        raise PluginUpdateError("plugin_lock_failed", "Could not acquire the plugin package operation lock.") from exc
    return lock_path, descriptor


def _restore(quarantine: Path, destination: Path, identity: tuple[int, int, int]) -> None:
    if destination.exists() or destination.is_symlink():
        raise OSError("canonical installation path is occupied; refusing to overwrite it")
    if _directory_identity(quarantine) != identity:
        raise OSError("quarantined package identity changed; refusing to restore it")
    os.rename(quarantine, destination)


def _reconcile_updated_service_archives(
    manifest: dict, *, store: InstallationManagerStateStore | None = None,
    archive_manager: ServiceArchiveEnvironmentManager | None = None,
) -> None:
    """Apply generated files newly declared by an updated package to its managed Services.

    Package updates historically replaced only package payloads. Archive-backed
    Service sources are separate Toolbox-owned installations, so their generated
    source files must be reconciled explicitly when the package is updated.
    """
    declarations = []
    for component in manifest.get("components", []):
        if not isinstance(component, dict):
            continue
        for provider in component.get("provides", []):
            if (
                isinstance(provider, dict)
                and provider.get("kind") == "service"
                and isinstance(provider.get("provisioning"), dict)
                and provider["provisioning"].get("strategy") == "managed-service-archive"
            ):
                archive = provider["provisioning"].get("archive")
                if isinstance(archive, dict) and archive.get("generated_files"):
                    declarations.append((provider, archive))

    if not declarations:
        return

    store = store or InstallationManagerStateStore()
    archive_manager = archive_manager or ServiceArchiveEnvironmentManager()
    state = store.read_state()
    for definition, archive in declarations:
        provider_id = definition.get("id")
        provider_version = definition.get("version")
        candidates = [
            record for record in state["providers"]
            if record.get("provider_id") == provider_id
            and record.get("provider_version") == provider_version
            and record.get("kind") == "service"
            and record.get("scope") == definition.get("scope")
            and record.get("lifecycle_state") == "installed"
            and isinstance(record.get("provisioning"), dict)
            and record["provisioning"].get("strategy") == "managed-service-archive"
        ]
        if not candidates:
            raise PluginUpdateError(
                "service_provider_untracked",
                f"Toolbox has no registered installation for archive-backed Service provider {provider_id}; refusing to report an update while its managed source remains unreconciled.",
            )
        expected_pin = {key: archive.get(key) for key in ("url", "sha256", "revision", "strip_prefix")}
        matching_pin = []
        for record in candidates:
            installed_archive = record["provisioning"].get("archive", {})
            installed_pin = {key: installed_archive.get(key) for key in expected_pin}
            if installed_pin != expected_pin:
                raise PluginUpdateError(
                    "service_provider_source_changed",
                    f"Archive source pin for Service provider {provider_id} changed. Its provider source requires a managed replacement, not an in-place package update.",
                )
            try:
                archive_manager.resolve_published(record)
            except FileNotFoundError:
                # Older manager state can contain a duplicate logical provider
                # record whose location was never a published archive location.
                # Ignore only absent paths; ownership or marker failures remain fatal.
                continue
            except ServiceArchiveEnvironmentError as exc:
                raise PluginUpdateError(
                    "service_dependency_update_failed",
                    f"Toolbox could not validate the published source for Service provider {provider_id}: {exc}",
                ) from exc
            matching_pin.append(record)

        if len(matching_pin) != 1:
            detail = "no published source" if not matching_pin else "multiple published sources"
            raise PluginUpdateError(
                "service_dependency_update_failed",
                f"Toolbox found {detail} for archive-backed Service provider {provider_id}; refusing an ambiguous reconciliation.",
            )

        record = matching_pin[0]
        try:
            archive_manager.materialize_generated_files(record, archive.get("generated_files"))
            updated = deepcopy(record)
            updated["provisioning"] = deepcopy(definition["provisioning"])
            updated["updated_at"] = datetime.now(timezone.utc).isoformat()
            store.put_provider(updated)
        except (ServiceArchiveEnvironmentError, InstallationManagerStateError) as exc:
            raise PluginUpdateError(
                "service_dependency_update_failed",
                f"Toolbox could not reconcile generated source files for Service provider {provider_id}: {exc}",
            ) from exc



def update_plugin_package(
    source_path: str | os.PathLike[str],
    plugin_id: str,
    managed_root: str | os.PathLike[str],
    registry: PluginRegistry,
) -> PluginUpdateResult:
    """Replace an installed package with a strictly newer matching version."""
    try:
        initial_entry = registry.get_entry(plugin_id)
    except PluginRegistryError as exc:
        raise PluginUpdateError(exc.code, str(exc), plugin_id=plugin_id) from exc
    if initial_entry is None:
        raise PluginUpdateError("not_registered", "Plugin is not registered as installed.", plugin_id=plugin_id)

    try:
        _source_name, source_stream = _open_source(source_path)
    except Exception as exc:
        raise PluginUpdateError("source_unreadable", "Update package source could not be opened safely.", plugin_id=plugin_id) from exc

    try:
        with source_stream:
            try:
                inspection = inspect_package(source_stream)
            except PackageInspectionError as exc:
                raise PluginUpdateError(f"package_{exc.code}", str(exc), plugin_id=plugin_id) from exc
            package_plugin = inspection.manifest["plugin"]
            if package_plugin["id"] != plugin_id:
                raise PluginUpdateError("plugin_id_mismatch", "Update package plugin id does not match the requested plugin.", plugin_id=plugin_id)
            if _compare_versions(package_plugin["version"], initial_entry.plugin_version) <= 0:
                raise PluginUpdateError("version_not_newer", "Update package version must be strictly newer than the installed version.", plugin_id=plugin_id)

            root = Path(managed_root).expanduser().absolute()
            try:
                root.mkdir(parents=True, exist_ok=True, mode=0o700)
                root_info = root.lstat()
            except OSError as exc:
                raise PluginUpdateError("managed_root_unavailable", "Managed plugin root could not be accessed.", plugin_id=plugin_id) from exc
            if _is_reparse_point(root_info) or not stat.S_ISDIR(root_info.st_mode):
                raise PluginUpdateError("unsafe_managed_root", "Managed plugin root must be a real, non-linked directory.", plugin_id=plugin_id)
            if os.name == "posix":
                try:
                    os.chmod(root, 0o700)
                except OSError as exc:
                    raise PluginUpdateError("managed_root_unavailable", "Managed plugin root permissions could not be secured.", plugin_id=plugin_id) from exc

            lock_path, lock_descriptor = _acquire_lock(root)
            staging: Path | None = None
            try:
                try:
                    current = registry.get_entry(plugin_id)
                except PluginRegistryError as exc:
                    raise PluginUpdateError(exc.code, str(exc), plugin_id=plugin_id) from exc
                if current is None:
                    raise PluginUpdateError("not_registered", "Plugin is no longer registered.", plugin_id=plugin_id)
                if current != initial_entry:
                    raise PluginUpdateError("registry_changed", "Plugin registration changed while the update was being prepared.", plugin_id=plugin_id)
                if _compare_versions(package_plugin["version"], current.plugin_version) <= 0:
                    raise PluginUpdateError("version_not_newer", "Update package version must be strictly newer than the installed version.", plugin_id=plugin_id)

                destination = root / current.install_dir
                try:
                    old_identity = _directory_identity(destination)
                    _assert_plain_tree(destination)
                except FileNotFoundError as exc:
                    raise PluginUpdateError("installation_missing", "Registered plugin package directory is missing.", plugin_id=plugin_id) from exc
                except PluginUpdateError:
                    raise
                except OSError as exc:
                    raise PluginUpdateError("unsafe_installation", "Installed package is not a safe directory tree.", plugin_id=plugin_id) from exc

                try:
                    staging = _create_staging_directory(root)
                    source_stream.seek(0)
                    _materialize(source_stream, staging, inspection.files, plugin_id)
                    component_runtimes = [
                        component["runtime"]
                        for component in inspection.manifest["components"]
                        if component.get("runtime") is not None
                    ]
                    runtime_wheels_by_path = {
                        wheel["path"]: wheel
                        for runtime in component_runtimes
                        for wheel in runtime.get("wheels", [])
                    }
                    runtime_wheels = list(runtime_wheels_by_path.values())
                    if component_runtimes:
                        materialize_runtime_wheels(
                            staging,
                            {"wheels": runtime_wheels},
                            plugin_id=plugin_id,
                        )
                    _reconcile_updated_service_archives(inspection.manifest)
                except RuntimeMaterializationError as exc:
                    raise PluginUpdateError(
                        f"package_runtime_{exc.code}",
                        str(exc),
                        plugin_id=plugin_id,
                    ) from exc
                except PackageInstallationError as exc:
                    code = (
                        "staging_failed"
                        if exc.code in {"staging_unavailable", "unsafe_staging_directory"}
                        else f"package_{exc.code}"
                    )
                    raise PluginUpdateError(code, str(exc), plugin_id=plugin_id) from exc

                quarantine = None
                for _ in range(8):
                    candidate = root / f"{_UPDATE_QUARANTINE_PREFIX}{plugin_id}-{uuid.uuid4().hex}"
                    try:
                        candidate.lstat()
                    except FileNotFoundError:
                        quarantine = candidate
                        break
                    except OSError as exc:
                        raise PluginUpdateError("quarantine_unavailable", "Could not inspect update quarantine destination.", plugin_id=plugin_id) from exc
                if quarantine is None:
                    raise PluginUpdateError("quarantine_collision", "Could not allocate a unique update quarantine name.", plugin_id=plugin_id)

                try:
                    os.rename(destination, quarantine)
                except OSError as exc:
                    raise PluginUpdateError("quarantine_failed", "Could not move the old package into update quarantine.", plugin_id=plugin_id) from exc
                try:
                    if _directory_identity(quarantine) != old_identity:
                        raise OSError("old package identity changed during quarantine")
                    _assert_plain_tree(quarantine)
                    if destination.exists() or destination.is_symlink():
                        raise OSError("canonical installation path was occupied during update")
                    os.rename(staging, destination)
                    staging = None
                    new_identity = _directory_identity(destination)
                except Exception as exc:
                    try:
                        _restore(quarantine, destination, old_identity)
                    except Exception as restore_error:
                        raise PluginUpdateError("recovery_required", "Update staging failed and the old package could not be restored safely.", plugin_id=plugin_id, recovery_path=quarantine) from restore_error
                    if isinstance(exc, PluginUpdateError):
                        raise
                    raise PluginUpdateError("package_commit_failed", "New package could not be committed; the old package was restored.", plugin_id=plugin_id) from exc

                try:
                    updated_entry = registry.update_installation(plugin_id, package_plugin["version"])
                except Exception as registry_error:
                    try:
                        if _directory_identity(destination) != new_identity:
                            raise OSError("new package identity changed before rollback")
                        if staging is not None and (staging.exists() or staging.is_symlink()):
                            raise OSError("staging recovery path is occupied")
                        rollback_staging = root / f".bvrplugin-staging-rollback-{plugin_id}-{uuid.uuid4().hex}"
                        os.rename(destination, rollback_staging)
                        staging = rollback_staging
                        _restore(quarantine, destination, old_identity)
                    except Exception as restore_error:
                        raise PluginUpdateError("recovery_required", "Registry update failed and the previous package could not be restored safely.", plugin_id=plugin_id, recovery_path=quarantine) from registry_error
                    raise PluginUpdateError("registry_update_failed", "Registry update failed; the previous package was restored.", plugin_id=plugin_id) from registry_error

                try:
                    if _directory_identity(quarantine) != old_identity:
                        raise OSError("old package identity changed before cleanup")
                    _assert_plain_tree(quarantine)
                    shutil.rmtree(quarantine)
                except Exception:
                    return PluginUpdateResult(plugin_id, package_plugin["version"], updated_entry, "updated_cleanup_pending", quarantine)
                return PluginUpdateResult(plugin_id, package_plugin["version"], updated_entry, "updated")
            finally:
                if staging is not None:
                    shutil.rmtree(staging, ignore_errors=True)
                os.close(lock_descriptor)
                try:
                    lock_path.unlink()
                except OSError:
                    pass

    except Exception:
        raise


__all__ = ["PluginUpdateError", "PluginUpdateResult", "update_plugin_package"]
