"""Offline materialization of validated package-component runtime wheel dependencies."""
from __future__ import annotations

import hashlib
import io
import os
from pathlib import Path
import stat
import zipfile

from .wheel_validation import (
    MAX_RUNTIME_WHEEL_EXPANDED_BYTES,
    MAX_RUNTIME_WHEEL_MEMBERS,
    WheelValidationError,
    validate_wheel,
)


_RUNTIME_DIRECTORY = ".bvrplugin-runtime"
_DEPENDENCY_DIRECTORY = "dependencies"
_COPY_CHUNK_BYTES = 64 * 1024


class RuntimeMaterializationError(ValueError):
    """A package-local component runtime could not be prepared."""

    __slots__ = ("code", "member")

    def __init__(self, code: str, message: str, *, member: str | None = None) -> None:
        self.code = code
        self.member = member
        super().__init__(message)


def _fail(code: str, message: str, member: str | None = None) -> None:
    raise RuntimeMaterializationError(code, message, member=member)


def _ensure_real_directory(path: Path, *, create: bool) -> None:
    try:
        if create:
            try:
                path.mkdir(mode=0o700)
            except FileExistsError:
                pass
        info = path.lstat()
    except OSError as exc:
        _fail("runtime_directory_unavailable", f"could not create or inspect runtime directory: {exc}", str(path))
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
        _fail("runtime_unsafe_directory", "runtime destination must be a real directory", str(path))
    if os.name == "posix":
        try:
            os.chmod(path, 0o700)
        except OSError as exc:
            _fail("runtime_directory_unavailable", f"could not secure runtime directory: {exc}", str(path))


def _destination(root: Path, relative: str) -> Path:
    parts = relative.split("/")
    if not relative or any(part in {"", ".", ".."} for part in parts) or "\\" in relative:
        _fail("runtime_unsafe_path", "wheel destination is not a safe relative path", relative)
    candidate = root.joinpath(*parts)
    try:
        if os.path.commonpath((str(root.resolve(strict=True)), str(candidate.resolve(strict=False)))) != str(root.resolve(strict=True)):
            _fail("runtime_unsafe_path", "wheel destination escapes its dependency directory", relative)
    except (OSError, ValueError) as exc:
        raise RuntimeMaterializationError("runtime_unsafe_path", f"wheel destination is unsafe: {exc}", member=relative) from exc
    return candidate


def _write_wheel_file(root: Path, relative: str, payload: bytes, occupied: set[str]) -> None:
    folded = relative.casefold()
    if folded in occupied:
        _fail("runtime_path_collision", "two wheel artifacts install to the same path", relative)
    occupied.add(folded)
    parts = relative.split("/")
    current = root
    for part in parts[:-1]:
        current = current / part
        try:
            current.mkdir(mode=0o700)
        except FileExistsError:
            pass
        except OSError as exc:
            _fail("runtime_directory_unavailable", f"could not create dependency directory: {exc}", relative)
        try:
            info = current.lstat()
        except OSError as exc:
            _fail("runtime_directory_unavailable", f"could not inspect dependency directory: {exc}", relative)
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
            _fail("runtime_unsafe_directory", "dependency parent is not a real directory", relative)

    target = _destination(root, relative)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0)
    try:
        descriptor = os.open(target, flags, 0o600)
        with os.fdopen(descriptor, "wb") as output:
            output.write(payload)
            output.flush()
            os.fsync(output.fileno())
    except FileExistsError:
        _fail("runtime_path_collision", "dependency destination already exists", relative)
    except OSError as exc:
        _fail("runtime_file_write_failed", f"could not write dependency file: {exc}", relative)


def _installed_path(wheel_path: str, entry: str) -> str:
    parts = entry.split("/")
    if len(parts) >= 3 and parts[0].endswith(".data"):
        if parts[1] not in {"purelib", "platlib"}:
            _fail("runtime_data_scheme_unsupported", "only purelib and platlib data are supported", entry)
        return "/".join(parts[2:])
    return entry


def materialize_runtime_wheels(
    package_root: str | os.PathLike[str],
    runtime: dict,
    *,
    plugin_id: str,
) -> Path:
    """Safely unpack declared wheels into a private package-local dependency tree.

    The caller must pass a fresh package staging directory. The operation never
    invokes pip or package code and does not access the network.
    """
    wheels = runtime.get("wheels", [])

    package = Path(package_root)
    prepared: list[tuple[str, bytes]] = []
    aggregate_members = 0
    aggregate_bytes = 0
    occupied: set[str] = set()

    # Complete validation and destination-collision checks before creating any
    # runtime directory. A bad later wheel therefore leaves no partial runtime.
    for wheel in wheels:
        wheel_relative = wheel["path"]
        wheel_file = package.joinpath(*wheel_relative.split("/"))
        try:
            info = wheel_file.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
                _fail("runtime_wheel_unsafe_source", "wheel source must be a regular file", wheel_relative)
            payload = wheel_file.read_bytes()
        except RuntimeMaterializationError:
            raise
        except OSError as exc:
            raise RuntimeMaterializationError(
                "runtime_wheel_read_failed",
                f"could not read staged wheel: {exc}",
                member=wheel_relative,
            ) from exc

        if hashlib.sha256(payload).hexdigest() != wheel["sha256"]:
            _fail("runtime_wheel_hash_mismatch", "staged wheel hash differs from its manifest declaration", wheel_relative)
        try:
            validated = validate_wheel(payload, wheel_relative.rsplit("/", 1)[-1])
        except WheelValidationError as exc:
            raise RuntimeMaterializationError(
                "runtime_wheel_invalid",
                f"staged wheel failed validation ({exc.code}): {exc}",
                member=wheel_relative,
            ) from exc

        aggregate_members += validated.members
        aggregate_bytes += validated.expanded_bytes
        if aggregate_members > MAX_RUNTIME_WHEEL_MEMBERS:
            _fail("runtime_wheel_member_count", "runtime wheels exceed the aggregate member-count limit", wheel_relative)
        if aggregate_bytes > MAX_RUNTIME_WHEEL_EXPANDED_BYTES:
            _fail("runtime_wheel_expanded_too_large", "runtime wheels exceed the aggregate expanded-size limit", wheel_relative)

        try:
            with zipfile.ZipFile(io.BytesIO(payload), "r") as archive:
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    relative = _installed_path(wheel_relative, info.filename)
                    folded = relative.casefold()
                    prefixes = [
                        "/".join(relative.split("/")[:index]).casefold()
                        for index in range(1, len(relative.split("/")))
                    ]
                    if (
                        folded in occupied
                        or any(prefix in occupied for prefix in prefixes)
                        or any(existing.startswith(folded + "/") for existing in occupied)
                    ):
                        _fail("runtime_path_collision", "wheel artifacts contain colliding file paths", relative)
                    occupied.add(folded)
        except RuntimeMaterializationError:
            raise
        except (OSError, zipfile.BadZipFile) as exc:
            raise RuntimeMaterializationError(
                "runtime_wheel_read_failed",
                f"could not inspect staged wheel: {exc}",
                member=wheel_relative,
            ) from exc
        prepared.append((wheel_relative, payload))

    runtime_root = package / _RUNTIME_DIRECTORY
    dependencies = runtime_root / _DEPENDENCY_DIRECTORY
    _ensure_real_directory(runtime_root, create=True)
    _ensure_real_directory(dependencies, create=True)

    written_paths: set[str] = set()
    for wheel_relative, payload in prepared:
        try:
            with zipfile.ZipFile(io.BytesIO(payload), "r") as archive:
                for info in archive.infolist():
                    if info.is_dir():
                        continue
                    relative = _installed_path(wheel_relative, info.filename)
                    try:
                        data = archive.read(info)
                    except (OSError, EOFError, RuntimeError, zipfile.BadZipFile) as exc:
                        raise RuntimeMaterializationError(
                            "runtime_wheel_read_failed",
                            f"could not read validated wheel member: {exc}",
                            member=f"{wheel_relative}!{info.filename}",
                        ) from exc
                    _write_wheel_file(dependencies, relative, data, written_paths)
        except RuntimeMaterializationError:
            raise
        except (OSError, zipfile.BadZipFile) as exc:
            raise RuntimeMaterializationError(
                "runtime_wheel_read_failed",
                f"could not open staged wheel: {exc}",
                member=wheel_relative,
            ) from exc

    return dependencies


__all__ = ["RuntimeMaterializationError", "materialize_runtime_wheels"]
