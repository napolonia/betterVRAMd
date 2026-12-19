"""Manager-owned SHA-256 content-addressed cache for verified Python wheels.

The cache is independent of provider installations and their lifecycle. It
stores immutable wheel bytes only; it does not install or execute them.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path
import stat
import tempfile
import threading
from typing import Callable

from .python_artifact_download import (
    DownloadedPythonWheel,
    MAX_PYTHON_WHEEL_DOWNLOAD_BYTES,
    PythonArtifactDownloadError,
    acquire_python_wheel,
)
from .python_lockfile import (
    PYPI_INDEX_URL,
    PythonLockfileError,
    PythonWheelArtifact,
    validate_python_lockfile,
)


_COPY_CHUNK_BYTES = 1024 * 1024
_REPARSE_POINT = getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


class PythonArtifactCacheError(ValueError):
    """A verified wheel could not be safely stored or read from the cache."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class CachedPythonWheel:
    """A cache-owned, digest-verified wheel artifact."""

    artifact: PythonWheelArtifact
    path: Path
    size: int
    sha256: str


def default_python_artifact_cache_root() -> Path:
    """Return the application-owned cache root, separate from config/state."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA")
        if base:
            return Path(base).expanduser() / "betterVRAMd" / "cache" / "python-artifacts"
        return Path.home() / "AppData" / "Local" / "betterVRAMd" / "cache" / "python-artifacts"
    cache_home = os.environ.get("XDG_CACHE_HOME")
    if cache_home:
        return Path(cache_home).expanduser() / "bettervramd" / "python-artifacts"
    return Path.home() / ".cache" / "bettervramd" / "python-artifacts"


def _is_reparse_point(info: os.stat_result) -> bool:
    attributes = getattr(info, "st_file_attributes", 0)
    return bool(attributes & _REPARSE_POINT)


def _lstat(path: Path):
    try:
        return path.lstat()
    except FileNotFoundError:
        return None


def _check_real_directory(path: Path, *, allow_missing: bool) -> bool:
    info = _lstat(path)
    if info is None:
        if allow_missing:
            return False
        raise PythonArtifactCacheError("cache_path_missing", "cache directory does not exist")
    if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info) or not stat.S_ISDIR(info.st_mode):
        raise PythonArtifactCacheError("unsafe_cache_path", "cache path contains a symlink, reparse point, or non-directory")
    return True


def _check_existing_path_components(path: Path) -> None:
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        if not _check_real_directory(current, allow_missing=True):
            return


def _ensure_private_directory(path: Path) -> None:
    """Create a directory and reject symlink/reparse substitutions in its path."""
    absolute = path.absolute()
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        exists = _check_real_directory(current, allow_missing=True)
        if not exists:
            try:
                current.mkdir(mode=0o700)
            except FileExistsError:
                pass
            _check_real_directory(current, allow_missing=False)
    if os.name == "posix":
        try:
            os.chmod(absolute, 0o700)
        except OSError as exc:
            raise PythonArtifactCacheError("cache_directory_failed", "could not set private cache directory permissions") from exc


def _open_regular_file(path: Path):
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0)
    flags |= getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise PythonArtifactCacheError("cache_file_unreadable", "cached wheel could not be opened safely") from exc
    try:
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or _is_reparse_point(info):
            raise PythonArtifactCacheError("unsafe_cache_file", "cache entry is not a regular file")
        return os.fdopen(descriptor, "rb")
    except BaseException:
        os.close(descriptor)
        raise


def _hash_file(path: Path) -> tuple[str, int] | None:
    stream = _open_regular_file(path)
    if stream is None:
        return None
    digest = hashlib.sha256()
    size = 0
    try:
        with stream:
            while True:
                chunk = stream.read(_COPY_CHUNK_BYTES)
                if not chunk:
                    break
                digest.update(chunk)
                size += len(chunk)
                if size > MAX_PYTHON_WHEEL_DOWNLOAD_BYTES:
                    raise PythonArtifactCacheError("cache_entry_too_large", "cached wheel exceeds the permitted artifact size")
    except OSError as exc:
        raise PythonArtifactCacheError("cache_file_unreadable", "cached wheel could not be read") from exc
    return digest.hexdigest(), size


def _validate_artifact(artifact: PythonWheelArtifact) -> None:
    if not isinstance(artifact, PythonWheelArtifact):
        raise PythonArtifactCacheError("invalid_artifact", "cache requires a validated wheel lock entry")
    try:
        normalized = validate_python_lockfile({
            "lock_version": 1,
            "source": PYPI_INDEX_URL,
            "artifacts": [{
                "kind": "python-wheel",
                "name": artifact.name,
                "version": artifact.version,
                "filename": artifact.filename,
                "sha256": artifact.sha256,
                "requires_python": artifact.requires_python,
                "tags": list(artifact.tags),
            }],
        }).artifacts[0]
    except (PythonLockfileError, TypeError, ValueError, AttributeError) as exc:
        raise PythonArtifactCacheError("invalid_artifact", "cache requires a validated wheel lock entry") from exc
    if normalized != artifact:
        raise PythonArtifactCacheError("invalid_artifact", "wheel lock entry is not in normalized form")


class PythonArtifactCache:
    """Content-addressed cache for lock-pinned, SHA-256-verified Python wheels.

    Callers own provider references and eviction policy. Removing a provider
    must never implicitly remove an artifact from this cache.
    """

    def __init__(
        self,
        root: str | os.PathLike[str] | None = None,
        *,
        acquirer: Callable[..., DownloadedPythonWheel] | None = None,
    ) -> None:
        self.root = (Path(root) if root is not None else default_python_artifact_cache_root()).expanduser().absolute()
        self._acquirer = acquirer or acquire_python_wheel
        self._lock = threading.RLock()

    def path_for(self, artifact: PythonWheelArtifact) -> Path:
        _validate_artifact(artifact)
        digest = artifact.sha256
        return self.root / "sha256" / digest[:2] / f"{digest}.whl"

    def get_or_acquire(self, artifact: PythonWheelArtifact) -> CachedPythonWheel:
        """Return a re-hashed cache hit or acquire and atomically publish the exact pin."""
        _validate_artifact(artifact)
        with self._lock:
            target = self.path_for(artifact)
            _ensure_private_directory(self.root)
            _ensure_private_directory(self.root / "sha256")
            shard = target.parent
            _ensure_private_directory(shard)

            cached = self._verified_hit(artifact, target)
            if cached is not None:
                return cached

            # The downloader writes only beneath this cache-owned private staging root.
            staging_root = self.root / ".staging"
            _ensure_private_directory(staging_root)
            downloaded: DownloadedPythonWheel | None = None
            try:
                downloaded = self._acquirer(artifact, temporary_root=staging_root)
                self._validate_download(artifact, downloaded)
                staged_target = self._copy_verified_download(downloaded, shard, artifact)
                try:
                    try:
                        os.replace(staged_target, target)
                        staged_target = None
                    except OSError as exc:
                        raise PythonArtifactCacheError(
                            "cache_publish_failed",
                            "verified wheel could not be atomically published",
                        ) from exc
                finally:
                    if staged_target is not None:
                        try:
                            staged_target.unlink(missing_ok=True)
                        except OSError:
                            pass
                published = self._verified_hit(artifact, target)
                if published is None:
                    raise PythonArtifactCacheError(
                        "cache_publish_failed",
                        "published wheel did not pass its SHA-256 verification",
                    )
                return published
            except PythonArtifactCacheError:
                raise
            except PythonArtifactDownloadError:
                raise
            finally:
                if downloaded is not None:
                    downloaded.cleanup()

    def _verified_hit(
        self,
        artifact: PythonWheelArtifact,
        target: Path,
    ) -> CachedPythonWheel | None:
        info = _lstat(target)
        if info is None:
            return None
        if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info) or not stat.S_ISREG(info.st_mode):
            raise PythonArtifactCacheError("unsafe_cache_file", "cache entry is not a regular file")
        try:
            actual = _hash_file(target)
        except PythonArtifactCacheError as exc:
            if exc.code != "cache_entry_too_large":
                raise
            try:
                target.unlink()
            except FileNotFoundError:
                return None
            except OSError as remove_error:
                raise PythonArtifactCacheError("cache_corrupt_entry_remove_failed", "oversized cache entry could not be removed") from remove_error
            return None
        if actual is None:
            return None
        digest, size = actual
        if digest != artifact.sha256:
            try:
                target.unlink()
            except FileNotFoundError:
                return None
            except OSError as exc:
                raise PythonArtifactCacheError("cache_corrupt_entry_remove_failed", "corrupt cache entry could not be removed") from exc
            return None
        if os.name == "posix":
            try:
                os.chmod(target, 0o600)
            except OSError as exc:
                raise PythonArtifactCacheError("cache_file_permissions_failed", "cached wheel permissions could not be made private") from exc
        return CachedPythonWheel(artifact=artifact, path=target, size=size, sha256=digest)

    def _validate_download(
        self,
        artifact: PythonWheelArtifact,
        downloaded: DownloadedPythonWheel,
    ) -> None:
        if (
            not isinstance(downloaded, DownloadedPythonWheel)
            or downloaded.artifact != artifact
            or not isinstance(downloaded.path, Path)
            or type(downloaded.size) is not int
            or downloaded.size < 0
        ):
            raise PythonArtifactCacheError("unverified_download", "downloader result does not match the requested lock entry")
        info = _lstat(downloaded.path)
        if info is None or stat.S_ISLNK(info.st_mode) or _is_reparse_point(info) or not stat.S_ISREG(info.st_mode):
            raise PythonArtifactCacheError("unverified_download", "download staging path is not a regular file")
        actual = _hash_file(downloaded.path)
        if (
            actual is None
            or actual[0] != artifact.sha256
            or actual[1] != downloaded.size
            or downloaded.sha256 != artifact.sha256
        ):
            raise PythonArtifactCacheError("download_digest_mismatch", "download staging bytes failed independent SHA-256 verification")

    def _copy_verified_download(
        self,
        downloaded: DownloadedPythonWheel,
        shard: Path,
        artifact: PythonWheelArtifact,
    ) -> Path:
        descriptor = -1
        temporary: Path | None = None
        success = False
        try:
            descriptor, raw_path = tempfile.mkstemp(prefix=f".{artifact.sha256}.", suffix=".tmp", dir=shard)
            temporary = Path(raw_path)
            if os.name == "posix":
                os.fchmod(descriptor, 0o600)
            digest = hashlib.sha256()
            size = 0
            source = _open_regular_file(downloaded.path)
            if source is None:
                raise PythonArtifactCacheError("unverified_download", "download staging file disappeared")
            with source, os.fdopen(descriptor, "wb") as output:
                descriptor = -1
                while True:
                    chunk = source.read(_COPY_CHUNK_BYTES)
                    if not chunk:
                        break
                    digest.update(chunk)
                    size += len(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            if digest.hexdigest() != artifact.sha256 or size != downloaded.size:
                raise PythonArtifactCacheError("download_digest_mismatch", "copied staging bytes failed SHA-256 verification")
            success = True
            return temporary
        except PythonArtifactCacheError:
            raise
        except OSError as exc:
            raise PythonArtifactCacheError("cache_stage_failed", "verified wheel could not be staged in the cache") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)
            if not success and temporary is not None:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass

    def clear(self) -> int:
        """Explicitly clear cache artifacts; never called by provider removal."""
        removed = 0
        with self._lock:
            _check_existing_path_components(self.root)
            sha_root = self.root / "sha256"
            if not _check_real_directory(self.root, allow_missing=True):
                return 0
            if not _check_real_directory(sha_root, allow_missing=True):
                return 0
            for shard in sha_root.iterdir():
                _check_real_directory(shard, allow_missing=False)
                for entry in shard.iterdir():
                    info = entry.lstat()
                    if stat.S_ISLNK(info.st_mode) or _is_reparse_point(info) or not stat.S_ISREG(info.st_mode):
                        raise PythonArtifactCacheError("unsafe_cache_file", "refusing to clear a non-regular cache entry")
                    entry.unlink()
                    removed += 1
                shard.rmdir()
            sha_root.rmdir()
        return removed


__all__ = [
    "PythonArtifactCacheError",
    "CachedPythonWheel",
    "PythonArtifactCache",
    "default_python_artifact_cache_root",
]
