"""Install a verified lockfile wheel closure into a staged provider environment."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import os
from pathlib import Path
import stat
import zipfile
from typing import Any, Protocol

from .python_artifact_cache import PythonArtifactCache
from .python_artifact_download import MAX_PYTHON_WHEEL_DOWNLOAD_BYTES
from .python_lockfile import PythonWheelArtifact
from .python_provider_environment import StagedPythonEnvironment
from .wheel_validation import (
    MAX_RUNTIME_WHEEL_EXPANDED_BYTES,
    MAX_RUNTIME_WHEEL_MEMBERS,
    WheelValidationError,
    validate_wheel,
)


class PythonProviderWheelInstallationError(ValueError):
    """A pinned wheel closure could not be installed into its staged environment."""

    __slots__ = ("code", "member")

    def __init__(self, code: str, message: str, *, member: str | None = None) -> None:
        self.code = code
        self.member = member
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class PythonProviderWheelInstallationResult:
    """Summary of the wheel files installed into a staged provider environment."""

    wheel_count: int
    file_count: int
    installed_bytes: int


class _ArtifactCache(Protocol):
    def get_or_acquire(self, artifact: PythonWheelArtifact): ...


@dataclass(frozen=True, slots=True)
class _PreparedFile:
    root: Path
    relative: str
    payload: bytes


def _read_cached_wheel(cache: _ArtifactCache, artifact: PythonWheelArtifact) -> bytes:
    try:
        cached = cache.get_or_acquire(artifact)
    except Exception as exc:
        raise PythonProviderWheelInstallationError(
            "artifact_acquisition_failed",
            f"the pinned wheel {artifact.filename} could not be acquired from the verified cache",
        ) from exc
    if getattr(cached, "artifact", None) != artifact or not isinstance(getattr(cached, "path", None), Path):
        raise PythonProviderWheelInstallationError(
            "unverified_cache_result",
            "the artifact cache returned a result that does not match the requested lock entry",
            member=artifact.filename,
        )
    path = cached.path
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, "rb") as source:
            info = os.fstat(source.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise PythonProviderWheelInstallationError(
                    "unsafe_cache_file", "cached wheel is not a regular file", member=artifact.filename
                )
            payload = source.read(MAX_PYTHON_WHEEL_DOWNLOAD_BYTES + 1)
    except PythonProviderWheelInstallationError:
        raise
    except OSError as exc:
        raise PythonProviderWheelInstallationError(
            "cache_file_unreadable", "the cached wheel could not be opened safely", member=artifact.filename
        ) from exc
    if len(payload) > MAX_PYTHON_WHEEL_DOWNLOAD_BYTES:
        raise PythonProviderWheelInstallationError(
            "cache_entry_too_large", "cached wheel exceeds the permitted artifact size", member=artifact.filename
        )
    if hashlib.sha256(payload).hexdigest() != artifact.sha256:
        raise PythonProviderWheelInstallationError(
            "cache_digest_mismatch", "cached wheel bytes no longer match the lockfile digest", member=artifact.filename
        )
    return payload


def _validated_site_root(root: Path, stage: Path) -> Path:
    """Validate every lexical component before resolving a site-packages root."""
    try:
        stage_info = stage.lstat()
        if stat.S_ISLNK(stage_info.st_mode) or not stat.S_ISDIR(stage_info.st_mode):
            raise OSError("staging root is not a real directory")
        stage_real = stage.resolve(strict=True)
        candidate = root.absolute()
        stage_absolute = stage.absolute()
        relative = candidate.relative_to(stage_absolute)
        current = stage
        for part in relative.parts:
            current = current / part
            info = current.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise OSError("site-packages path contains a symlink or non-directory")
        resolved = candidate.resolve(strict=True)
        if not resolved.is_relative_to(stage_real):
            raise OSError("site-packages path escapes the staged environment")
        return resolved
    except (OSError, ValueError) as exc:
        raise PythonProviderWheelInstallationError(
            "unsafe_site_packages", "provider site-packages must be real directories inside the staged environment"
        ) from exc


def _map_member(name: str) -> tuple[str, str]:
    parts = name.split("/")
    if len(parts) >= 3 and parts[0].endswith(".data"):
        if parts[1] == "purelib":
            return "purelib", "/".join(parts[2:])
        if parts[1] == "platlib":
            return "platlib", "/".join(parts[2:])
        raise PythonProviderWheelInstallationError(
            "unsupported_wheel_scheme",
            "only purelib and platlib wheel data schemes can be installed",
            member=name,
        )
    return "purelib", name


def _register_destination(
    occupied: dict[Path, set[str]],
    root: Path,
    relative: str,
    filename: str,
) -> None:
    folded = relative.casefold()
    paths = occupied.setdefault(root, set())
    parts = relative.split("/")
    prefixes = {"/".join(parts[:index]).casefold() for index in range(1, len(parts))}
    if (
        folded in paths
        or any(prefix in paths for prefix in prefixes)
        or any(existing.startswith(folded + "/") for existing in paths)
    ):
        raise PythonProviderWheelInstallationError(
            "wheel_path_collision", "the pinned wheels contain colliding install paths", member=filename
        )
    paths.add(folded)


def _write_file(root: Path, relative: str, payload: bytes, filename: str) -> None:
    parts = relative.split("/")
    current = root
    for part in parts[:-1]:
        current = current / part
        try:
            current.mkdir(mode=0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            raise PythonProviderWheelInstallationError(
                "install_directory_failed", "a provider site-packages directory could not be created", member=filename
            ) from exc
        try:
            info = current.lstat()
        except OSError as exc:
            raise PythonProviderWheelInstallationError(
                "install_directory_failed", "a provider site-packages directory could not be inspected", member=filename
            ) from exc
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            raise PythonProviderWheelInstallationError(
                "unsafe_install_directory", "a provider site-packages path is not a real directory", member=filename
            )
    target = root.joinpath(*parts)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(target, flags, 0o600)
        with os.fdopen(descriptor, "wb") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
    except FileExistsError as exc:
        raise PythonProviderWheelInstallationError(
            "install_path_exists", "a provider install destination already exists", member=filename
        ) from exc
    except OSError as exc:
        raise PythonProviderWheelInstallationError(
            "install_file_failed", "a provider wheel file could not be written", member=filename
        ) from exc


def install_provider_wheel_set(
    staged: StagedPythonEnvironment,
    cache: _ArtifactCache | None = None,
    *,
    progress_callback: Any = None,
) -> PythonProviderWheelInstallationResult:
    """Acquire, preflight, then install every exact artifact in the staged lock closure.

    All wheel bytes are re-hashed and structurally validated, and all destination
    paths are collision-checked before the first site-packages file is written.
    No wheel code, entry point, or installer hook is executed.
    """
    if not isinstance(staged, StagedPythonEnvironment):
        raise PythonProviderWheelInstallationError("invalid_stage", "a staged provider environment is required")
    artifact_cache = cache or PythonArtifactCache()
    prepared: list[_PreparedFile] = []
    occupied: dict[Path, set[str]] = {}
    total_members = 0
    total_bytes = 0

    roots = {
        "purelib": _validated_site_root(staged.purelib, staged.path),
        "platlib": _validated_site_root(staged.platlib, staged.path),
    }

    for index, artifact in enumerate(staged.lockfile.artifacts, start=1):
        if callable(progress_callback):
            progress_callback(
                f"Acquiring and verifying Python wheel {index}/{len(staged.lockfile.artifacts)}: {artifact.filename}"
            )
        payload = _read_cached_wheel(artifact_cache, artifact)
        if callable(progress_callback):
            progress_callback(f"Preparing verified wheel contents {index}/{len(staged.lockfile.artifacts)}: {artifact.filename}")
        try:
            validated = validate_wheel(payload, artifact.filename)
        except WheelValidationError as exc:
            raise PythonProviderWheelInstallationError(
                "wheel_validation_failed",
                f"pinned wheel failed structural validation ({exc.code})",
                member=artifact.filename,
            ) from exc
        if (
            validated.distribution != artifact.name
            or validated.version != artifact.version
            or set(validated.tags) != set(artifact.tags)
        ):
            raise PythonProviderWheelInstallationError(
                "wheel_lock_identity_mismatch", "wheel metadata does not match its exact lock entry", member=artifact.filename
            )
        total_members += validated.members
        total_bytes += validated.expanded_bytes
        if total_members > MAX_RUNTIME_WHEEL_MEMBERS:
            raise PythonProviderWheelInstallationError(
                "aggregate_member_limit", "the pinned wheel closure exceeds the aggregate member-count limit"
            )
        if total_bytes > MAX_RUNTIME_WHEEL_EXPANDED_BYTES:
            raise PythonProviderWheelInstallationError(
                "aggregate_size_limit", "the pinned wheel closure exceeds the aggregate expanded-size limit"
            )
        try:
            with zipfile.ZipFile(io.BytesIO(payload), "r") as archive:
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    scheme, relative = _map_member(info.filename)
                    root = roots[scheme]
                    _register_destination(occupied, root, relative, artifact.filename)
                    try:
                        member_payload = archive.read(info)
                    except (OSError, EOFError, RuntimeError, zipfile.BadZipFile) as exc:
                        raise PythonProviderWheelInstallationError(
                            "wheel_member_read_failed", "a validated wheel member could not be read",
                            member=f"{artifact.filename}!{info.filename}",
                        ) from exc
                    prepared.append(_PreparedFile(root, relative, member_payload))
        except PythonProviderWheelInstallationError:
            raise
        except (OSError, zipfile.BadZipFile) as exc:
            raise PythonProviderWheelInstallationError(
                "wheel_archive_unreadable", "a validated wheel archive could not be reopened", member=artifact.filename
            ) from exc
        if callable(progress_callback):
            progress_callback(f"Verified wheel contents prepared {index}/{len(staged.lockfile.artifacts)}: {artifact.filename}")

    # No writes occur until every artifact and every destination has passed preflight.
    if callable(progress_callback):
        progress_callback(f"Installing {len(prepared)} verified Python package files…")
    for index, item in enumerate(prepared, start=1):
        _write_file(item.root, item.relative, item.payload, item.relative)
        if callable(progress_callback) and (index == len(prepared) or index % 25 == 0):
            progress_callback(f"Installing verified Python package files {index}/{len(prepared)}…")

    return PythonProviderWheelInstallationResult(
        wheel_count=len(staged.lockfile.artifacts),
        file_count=len(prepared),
        installed_bytes=sum(len(item.payload) for item in prepared),
    )


__all__ = [
    "PythonProviderWheelInstallationError",
    "PythonProviderWheelInstallationResult",
    "install_provider_wheel_set",
]
