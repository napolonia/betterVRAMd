"""Safe local installation of validated plugin package contents.

This module is deliberately filesystem-only. It does not register, enable,
import, launch, or execute installed plugin code.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
import re
import shutil
import stat
import tempfile
import zlib
from pathlib import Path
from typing import Callable
import zipfile

from .runtime_materialization import RuntimeMaterializationError, materialize_runtime_wheels
from .package import (
    PackageFile,
    PackageInspectionError,
    _normalize_member_path,
    inspect_package,
)


_STAGE_PREFIX = ".bvrplugin-staging-"
_INSTALL_LOCK = ".bvrplugin-install.lock"
_COPY_CHUNK_BYTES = 64 * 1024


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


def _create_staging_directory(
    managed_root: Path, *, staging_name: str | None = None
) -> Path:
    """Create a private staging directory directly beneath the managed root."""
    try:
        if staging_name is None:
            staging = Path(tempfile.mkdtemp(prefix=_STAGE_PREFIX, dir=managed_root))
        else:
            if not isinstance(staging_name, str) or not re.fullmatch(
                r"\.bvrplugin-staging-op_[a-f0-9]{20}", staging_name
            ):
                raise PackageInstallationError(
                    "invalid_staging_name",
                    "operation staging name must be a deterministic manager operation identity",
                )
            staging = managed_root / staging_name
            staging.mkdir(mode=0o700)
        info = staging.lstat()
    except PackageInstallationError:
        raise
    except FileExistsError as exc:
        raise PackageInstallationError(
            "staging_collision", "the operation-owned staging location already exists"
        ) from exc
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


def _open_source(path: str | os.PathLike[str]):
    """Open one regular, non-linked source file and retain its descriptor."""
    descriptor: int | None = None
    try:
        source_path = Path(path).expanduser()
        before = source_path.lstat()
        if _is_reparse_point(before) or not stat.S_ISREG(before.st_mode):
            raise PackageInstallationError(
                "unsafe_source", "plugin package source must be a regular file, not a link"
            )
        flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(source_path, flags)
        opened = os.fstat(descriptor)
        if _is_reparse_point(opened) or not stat.S_ISREG(opened.st_mode):
            raise PackageInstallationError(
                "unsafe_source", "plugin package source must be a regular file, not a link"
            )
        stream = os.fdopen(descriptor, "rb")
        descriptor = None
        return source_path, stream
    except PackageInstallationError:
        raise
    except (OSError, TypeError, ValueError) as exc:
        raise PackageInstallationError(
            "source_unreadable", f"plugin package source could not be opened: {exc}"
        ) from exc
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _safe_destination(staging: Path, relative_path: str) -> Path:
    """Resolve one normalized package path and prove it remains under staging."""
    candidate = staging.joinpath(*relative_path.split("/"))
    try:
        root_resolved = staging.resolve(strict=True)
        candidate_resolved = candidate.resolve(strict=False)
        if os.path.commonpath((str(root_resolved), str(candidate_resolved))) != str(root_resolved):
            raise ValueError("destination escapes staging directory")
    except (OSError, ValueError) as exc:
        raise PackageInstallationError(
            "unsafe_destination", f"package destination is not safely contained: {exc}",
            member=relative_path,
        ) from exc
    return candidate


def _ensure_destination_parent(staging: Path, relative_path: str) -> None:
    """Create each parent directory and reject links or non-directory objects."""
    current = staging
    for part in relative_path.split("/")[:-1]:
        current = current / part
        try:
            current.mkdir(mode=0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise PackageInstallationError(
                "destination_unavailable", f"could not create package directory: {exc}",
                member=relative_path,
            ) from exc
        try:
            info = current.lstat()
        except OSError as exc:
            raise PackageInstallationError(
                "unsafe_destination", f"could not inspect package directory: {exc}",
                member=relative_path,
            ) from exc
        if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
            raise PackageInstallationError(
                "unsafe_destination", "package parent is not a real directory",
                member=relative_path,
            )


def _materialize(stream, staging: Path, files: tuple[PackageFile, ...], plugin_id: str) -> None:
    """Copy only inspected members, checking size and CRC while writing."""
    expected = {item.path: item for item in files}
    try:
        with zipfile.ZipFile(stream, mode="r") as archive:
            seen: set[str] = set()
            for info in archive.infolist():
                if info.is_dir():
                    continue
                relative = _normalize_member_path(info.filename)
                item = expected.get(relative)
                if item is None or relative in seen:
                    raise PackageInstallationError(
                        "inventory_mismatch", "package members changed after inspection",
                        plugin_id=plugin_id, member=relative,
                    )
                seen.add(relative)
                destination = _safe_destination(staging, relative)
                _ensure_destination_parent(staging, relative)
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
                flags |= getattr(os, "O_NOFOLLOW", 0)
                try:
                    descriptor = os.open(destination, flags, 0o600)
                    with os.fdopen(descriptor, "wb") as output:
                        with archive.open(info, "r") as source:
                            written = 0
                            checksum = 0
                            while True:
                                chunk = source.read(_COPY_CHUNK_BYTES)
                                if not chunk:
                                    break
                                written += len(chunk)
                                if written > item.size:
                                    raise PackageInstallationError(
                                        "member_size_mismatch", "package member expanded beyond inspected size",
                                        plugin_id=plugin_id, member=relative,
                                    )
                                checksum = zlib.crc32(chunk, checksum)
                                output.write(chunk)
                            output.flush()
                            os.fsync(output.fileno())
                except PackageInstallationError:
                    raise
                except (OSError, RuntimeError, EOFError, zipfile.BadZipFile, NotImplementedError, zlib.error) as exc:
                    raise PackageInstallationError(
                        "member_write_failed", f"could not materialize package member: {exc}",
                        plugin_id=plugin_id, member=relative,
                    ) from exc
                if written != item.size or checksum & 0xFFFFFFFF != item.crc32:
                    raise PackageInstallationError(
                        "member_integrity_mismatch", "written member does not match inspected size/CRC",
                        plugin_id=plugin_id, member=relative,
                    )
            if seen != set(expected):
                raise PackageInstallationError(
                    "inventory_mismatch", "package inventory changed after inspection",
                    plugin_id=plugin_id,
                )
    except PackageInstallationError:
        raise
    except (OSError, zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, zlib.error) as exc:
        raise PackageInstallationError(
            "archive_read_failed", f"could not read package during installation: {exc}",
            plugin_id=plugin_id,
        ) from exc


def _directory_identity(path: Path) -> tuple[int, int, int]:
    info = path.lstat()
    if _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise PackageInstallationError(
            "unsafe_package_directory", "package directory is no longer a real directory"
        )
    return info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)


class StagedPackageInstallation:
    """A validated package held privately until explicit publication or rollback.

    The install lock remains held for the lifetime of this handle. A published
    directory can be rolled back only while its original directory identity
    still matches, so a later replacement is never removed accidentally.
    """

    __slots__ = (
        "plugin_id", "plugin_version", "files", "install_dir",
        "_staging", "_staging_identity", "_published_identity",
        "_lock_path", "_lock_descriptor", "_closed",
    )

    def __init__(
        self,
        *,
        plugin_id: str,
        plugin_version: str,
        files: tuple[PackageFile, ...],
        staging: Path,
        destination: Path,
        lock_path: Path,
        lock_descriptor: int,
    ) -> None:
        self.plugin_id = plugin_id
        self.plugin_version = plugin_version
        self.files = files
        self.install_dir = destination
        self._staging = staging
        self._staging_identity = _directory_identity(staging)
        self._published_identity: tuple[int, int, int] | None = None
        self._lock_path = lock_path
        self._lock_descriptor = lock_descriptor
        self._closed = False

    @property
    def published(self) -> bool:
        return self._published_identity is not None

    @property
    def staging_dir(self) -> Path:
        """Return the private, unpublished package payload directory."""
        if self._closed:
            raise PackageInstallationError(
                "invalid_staging_state", "staged package is already closed",
                plugin_id=self.plugin_id,
            )
        if _directory_identity(self._staging) != self._staging_identity:
            raise PackageInstallationError(
                "staging_identity_changed", "staged package directory changed",
                plugin_id=self.plugin_id,
            )
        return self._staging

    def publish(self) -> PackageInstallationResult:
        """Atomically publish the staged directory at its canonical location."""
        if self._closed or self.published:
            raise PackageInstallationError(
                "invalid_staging_state", "staged package is already closed or published",
                plugin_id=self.plugin_id,
            )
        if _directory_identity(self._staging) != self._staging_identity:
            raise PackageInstallationError(
                "staging_identity_changed", "staged package directory changed before publication",
                plugin_id=self.plugin_id,
            )
        try:
            self.install_dir.lstat()
        except FileNotFoundError:
            pass
        else:
            raise PackageInstallationError(
                "already_installed", "a plugin with this id is already installed",
                plugin_id=self.plugin_id,
            )
        try:
            os.rename(self._staging, self.install_dir)
        except FileExistsError as exc:
            raise PackageInstallationError(
                "already_installed", "a plugin with this id is already installed",
                plugin_id=self.plugin_id,
            ) from exc
        except OSError as exc:
            raise PackageInstallationError(
                "commit_failed", f"could not commit plugin installation: {exc}",
                plugin_id=self.plugin_id,
            ) from exc
        # Rename preserves the staging directory identity. Retain the lock
        # until the coordinator closes or rolls back this handle.
        self._published_identity = self._staging_identity
        return PackageInstallationResult(
            self.plugin_id, self.plugin_version, self.install_dir, self.files
        )

    def rollback(self) -> None:
        """Remove only this handle's staging directory or exact published directory."""
        if self._closed:
            return
        target = self.install_dir if self.published else self._staging
        expected = self._published_identity if self.published else self._staging_identity
        try:
            try:
                current = _directory_identity(target)
            except FileNotFoundError:
                return
            if current != expected:
                raise PackageInstallationError(
                    "rollback_identity_changed",
                    "package directory changed since this operation created it; refusing rollback",
                    plugin_id=self.plugin_id,
                )
            shutil.rmtree(target)
        except OSError as exc:
            raise PackageInstallationError(
                "rollback_failed", f"could not remove operation-owned package directory: {exc}",
                plugin_id=self.plugin_id,
            ) from exc
        finally:
            self._closed = True
            self._release_lock()

    def close(self) -> None:
        """Discard unpublished staging; leave a published package untouched."""
        if self._closed:
            return
        try:
            if not self.published:
                self.rollback()
        finally:
            self._closed = True
            self._release_lock()

    def _release_lock(self) -> None:
        if self._lock_descriptor is not None:
            os.close(self._lock_descriptor)
            self._lock_descriptor = None
            try:
                self._lock_path.unlink()
            except (FileNotFoundError, OSError):
                pass

    def __enter__(self) -> "StagedPackageInstallation":
        if self._closed:
            raise PackageInstallationError(
                "invalid_staging_state", "staged package handle is closed",
                plugin_id=self.plugin_id,
            )
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()



class StagedPackageReplacement:
    """Identity-preserving replacement wrapper around a staged package install."""

    __slots__ = ("_staged", "_old_identity", "_quarantine", "_published_identity", "_closed")

    def __init__(self, staged: StagedPackageInstallation, old_identity: tuple[int, int, int]) -> None:
        self._staged = staged
        self._old_identity = old_identity
        suffix = staged._staging.name.removeprefix(_STAGE_PREFIX)
        self._quarantine = staged.install_dir.parent / (".bvrplugin-quarantine-" + suffix)
        self._published_identity = None
        self._closed = False

    @property
    def plugin_id(self):
        return self._staged.plugin_id

    @property
    def plugin_version(self):
        return self._staged.plugin_version

    @property
    def install_dir(self):
        return self._staged.install_dir

    @property
    def staging_dir(self):
        return self._staged.staging_dir

    @property
    def published(self):
        return self._published_identity is not None

    @property
    def old_directory_identity(self):
        return self._old_identity

    @property
    def replacement_directory_identity(self):
        return self._staged._staging_identity

    @property
    def quarantine_dir(self):
        return self._quarantine

    @property
    def predecessor_quarantined(self):
        try:
            return _directory_identity(self._quarantine) == self._old_identity
        except FileNotFoundError:
            return False

    def quarantine_predecessor(self):
        if self._closed or self.published:
            raise PackageInstallationError("invalid_replacement_state", "replacement is closed or published", plugin_id=self.plugin_id)
        if self.predecessor_quarantined:
            return self._quarantine
        if _directory_identity(self.install_dir) != self._old_identity:
            raise PackageInstallationError("replacement_target_changed", "installed package changed before replacement", plugin_id=self.plugin_id)
        if _directory_identity(self._staged._staging) != self._staged._staging_identity:
            raise PackageInstallationError("staging_identity_changed", "staged replacement changed", plugin_id=self.plugin_id)
        if self._quarantine.exists():
            raise PackageInstallationError("replacement_quarantine_exists", "replacement quarantine already exists", plugin_id=self.plugin_id)
        os.rename(self.install_dir, self._quarantine)
        if _directory_identity(self._quarantine) != self._old_identity:
            raise PackageInstallationError("replacement_quarantine_identity_changed", "quarantined package identity changed", plugin_id=self.plugin_id)
        return self._quarantine

    def publish_staged_replacement(self):
        if self._closed or self.published:
            raise PackageInstallationError("invalid_replacement_state", "replacement is closed or published", plugin_id=self.plugin_id)
        if not self.predecessor_quarantined:
            raise PackageInstallationError("replacement_predecessor_not_quarantined", "predecessor must be quarantined before replacement publication", plugin_id=self.plugin_id)
        if _directory_identity(self._staged._staging) != self._staged._staging_identity:
            raise PackageInstallationError("staging_identity_changed", "staged replacement changed", plugin_id=self.plugin_id)
        try:
            self.install_dir.lstat()
        except FileNotFoundError:
            pass
        else:
            raise PackageInstallationError("replacement_target_occupied", "canonical package target is occupied", plugin_id=self.plugin_id)
        os.rename(self._staged._staging, self.install_dir)
        self._published_identity = self._staged._staging_identity
        self._staged._published_identity = self._published_identity
        return PackageInstallationResult(self.plugin_id, self.plugin_version, self.install_dir, self._staged.files)

    def publish(self):
        self.quarantine_predecessor()
        try:
            return self.publish_staged_replacement()
        except Exception:
            if self._quarantine.exists() and not self.install_dir.exists():
                if _directory_identity(self._quarantine) == self._old_identity:
                    os.rename(self._quarantine, self.install_dir)
            raise

    def rollback(self):
        if self._closed:
            return
        try:
            if self.published:
                if _directory_identity(self.install_dir) != self._published_identity:
                    raise PackageInstallationError("rollback_identity_changed", "replacement changed; refusing rollback", plugin_id=self.plugin_id)
                shutil.rmtree(self.install_dir)
            else:
                try:
                    if _directory_identity(self._staged._staging) == self._staged._staging_identity:
                        shutil.rmtree(self._staged._staging)
                except FileNotFoundError:
                    pass
            if self._quarantine.exists():
                if _directory_identity(self._quarantine) != self._old_identity:
                    raise PackageInstallationError("rollback_identity_changed", "predecessor changed; refusing rollback", plugin_id=self.plugin_id)
                if self.install_dir.exists():
                    raise PackageInstallationError("rollback_target_occupied", "cannot restore predecessor because target is occupied", plugin_id=self.plugin_id)
                os.rename(self._quarantine, self.install_dir)
        finally:
            self._closed = True
            self._staged._closed = True
            self._staged._release_lock()

    def finalize(self):
        if self._closed:
            return
        if not self.published or _directory_identity(self.install_dir) != self._published_identity:
            raise PackageInstallationError("invalid_replacement_state", "cannot finalize changed or unpublished replacement", plugin_id=self.plugin_id)
        if self._quarantine.exists():
            if _directory_identity(self._quarantine) != self._old_identity:
                raise PackageInstallationError("replacement_quarantine_identity_changed", "predecessor changed", plugin_id=self.plugin_id)
            shutil.rmtree(self._quarantine)
        self._closed = True
        self._staged._closed = True
        self._staged._release_lock()

    def close(self):
        if self._closed:
            return
        if self.published:
            # Publication is not transaction commit. Keep the predecessor in
            # quarantine for journal recovery; only finalize() may delete it.
            self._closed = True
            self._staged._closed = True
            self._staged._release_lock()
        else:
            self.rollback()


def prepare_package_install(
    source_path: str | os.PathLike[str],
    managed_root: str | os.PathLike[str],
    *,
    expected_sha256: str | None = None,
    staging_name: str | None = None,
    on_staging_created: Callable[[Path, tuple[int, int, int]], None] | None = None,
    _replacement: bool = False,
) -> StagedPackageInstallation | StagedPackageReplacement:
    """Inspect and fully materialize a package without publishing its directory.

    When supplied, expected_sha256 pins the exact package payload selected by
    the immutable Installation Manager plan. Installation Manager operations
    may also supply a deterministic staging_name and a callback; the callback
    runs after exclusive directory creation and identity capture, but before
    any package payload is materialized.
    """
    if expected_sha256 is not None and (
        not isinstance(expected_sha256, str)
        or len(expected_sha256) != 64
        or any(char not in "0123456789abcdef" for char in expected_sha256)
    ):
        raise PackageInstallationError(
            "invalid_source_digest", "expected_sha256 must be a lowercase SHA-256 digest"
        )
    if staging_name is not None and on_staging_created is None:
        raise PackageInstallationError(
            "missing_staging_callback",
            "operation-owned staging requires a callback to persist its directory identity",
        )
    if on_staging_created is not None and not callable(on_staging_created):
        raise PackageInstallationError(
            "invalid_staging_callback", "on_staging_created must be callable"
        )
    _, stream = _open_source(source_path)
    staging: Path | None = None
    original_identity: tuple[int, int, int] | None = None
    lock_path: Path | None = None
    lock_descriptor: int | None = None
    try:
        with stream:
            initial_digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if expected_sha256 is not None and initial_digest != expected_sha256:
                raise PackageInstallationError(
                    "source_changed", "package source does not match the plan's SHA-256 pin"
                )
            stream.seek(0)
            try:
                inspection = inspect_package(stream)
            except PackageInspectionError as exc:
                raise PackageInstallationError(
                    f"package_{exc.code}", str(exc), member=exc.member
                ) from exc

            plugin = inspection.manifest["plugin"]
            plugin_id = plugin["id"]
            plugin_version = plugin["version"]
            root = _ensure_managed_root(managed_root)
            lock_path = root / _INSTALL_LOCK
            try:
                lock_descriptor = os.open(
                    lock_path,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                    0o600,
                )
            except FileExistsError as exc:
                raise PackageInstallationError(
                    "installation_busy", "another plugin installation is in progress"
                ) from exc
            except OSError as exc:
                raise PackageInstallationError(
                    "installation_lock_failed", f"could not acquire plugin installation lock: {exc}"
                ) from exc

            destination = root / plugin_id
            try:
                destination.lstat()
            except FileNotFoundError:
                if _replacement:
                    raise PackageInstallationError("replacement_target_missing", "an installed package is required for replacement", plugin_id=plugin_id)
            except OSError as exc:
                raise PackageInstallationError("destination_unavailable", f"could not inspect plugin destination: {exc}", plugin_id=plugin_id) from exc
            else:
                if not _replacement:
                    raise PackageInstallationError("already_installed", "a plugin with this id is already installed", plugin_id=plugin_id)
                original_identity = _directory_identity(destination)

            staging = _create_staging_directory(root, staging_name=staging_name)
            if on_staging_created is not None:
                on_staging_created(staging, _directory_identity(staging))
            stream.seek(0)
            _materialize(stream, staging, inspection.files, plugin_id)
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
            if component_runtimes:
                try:
                    materialize_runtime_wheels(
                        staging,
                        {"wheels": list(runtime_wheels_by_path.values())},
                        plugin_id=plugin_id,
                    )
                except RuntimeMaterializationError as exc:
                    raise PackageInstallationError(
                        f"runtime_{exc.code}", str(exc),
                        plugin_id=plugin_id, member=exc.member,
                    ) from exc

            try:
                destination.lstat()
            except FileNotFoundError:
                if _replacement:
                    raise PackageInstallationError("replacement_target_changed", "installed package disappeared while replacement was staged", plugin_id=plugin_id)
            else:
                if not _replacement or _directory_identity(destination) != original_identity:
                    raise PackageInstallationError("replacement_target_changed" if _replacement else "already_installed", "installed package changed while replacement was staged" if _replacement else "a plugin with this id is already installed", plugin_id=plugin_id)

            stream.seek(0)
            final_digest = hashlib.file_digest(stream, "sha256").hexdigest()
            if final_digest != initial_digest or (
                expected_sha256 is not None and final_digest != expected_sha256
            ):
                raise PackageInstallationError(
                    "source_changed", "package source changed while it was being staged",
                    plugin_id=plugin_id,
                )

            handle = StagedPackageInstallation(
                plugin_id=plugin_id,
                plugin_version=plugin_version,
                files=inspection.files,
                staging=staging,
                destination=destination,
                lock_path=lock_path,
                lock_descriptor=lock_descriptor,
            )
            staging = None
            lock_descriptor = None
            if _replacement:
                if original_identity is None:
                    handle.rollback()
                    raise PackageInstallationError('replacement_target_missing', 'an installed package is required for replacement', plugin_id=plugin_id)
                return StagedPackageReplacement(handle, original_identity)
            return handle
    finally:
        if staging is not None:
            shutil.rmtree(staging, ignore_errors=True)
        if lock_descriptor is not None:
            os.close(lock_descriptor)
            try:
                (lock_path or Path()).unlink()
            except (FileNotFoundError, OSError):
                pass



def prepare_package_replacement(
    source_path: str | os.PathLike[str],
    managed_root: str | os.PathLike[str],
    *,
    expected_sha256: str | None = None,
    staging_name: str | None = None,
    on_staging_created: Callable[[Path, tuple[int, int, int]], None] | None = None,
) -> StagedPackageReplacement:
    """Stage a validated replacement while retaining the installed package intact."""
    result = prepare_package_install(
        source_path,
        managed_root,
        expected_sha256=expected_sha256,
        staging_name=staging_name,
        on_staging_created=on_staging_created,
        _replacement=True,
    )
    if not isinstance(result, StagedPackageReplacement):
        raise PackageInstallationError("invalid_replacement_state", "replacement staging did not produce a replacement handle")
    return result


def install_package(
    source_path: str | os.PathLike[str],
    managed_root: str | os.PathLike[str],
) -> PackageInstallationResult:
    """Validate and atomically install a local package without executing it."""
    staged = prepare_package_install(source_path, managed_root)
    try:
        result = staged.publish()
    except Exception:
        staged.rollback()
        raise
    staged.close()
    return result


__all__ = [
    "PackageInstallationError",
    "PackageInstallationResult",
    "StagedPackageInstallation",
    "StagedPackageReplacement",
    "default_plugin_root",
    "prepare_package_install",
    "prepare_package_replacement",
    "install_package",
]
