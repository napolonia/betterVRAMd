"""Public data contracts for safe plugin package inspection.

Archive parsing and inspection are implemented separately so callers can depend
on stable result and error types without coupling to ZIP internals.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
from dataclasses import dataclass
import os
import stat
from typing import Any, BinaryIO, Iterator
import unicodedata
import zipfile
import zlib

from .manifest import parse_manifest
from .python_lockfile import (
    MAX_PYTHON_LOCKFILE_BYTES,
    PythonLockfileError,
    validate_python_lockfile,
)
from .validation import MAX_MANIFEST_BYTES, ManifestIssue, ManifestValidationError
from .wheel_validation import (
    MAX_RUNTIME_WHEEL_EXPANDED_BYTES,
    MAX_RUNTIME_WHEEL_MEMBERS,
    WheelValidationError,
    validate_wheel,
)


class PackageInspectionError(ValueError):
    """A package cannot be inspected safely or does not meet the package contract.

    The code attribute is a stable machine-readable identifier. The member
    attribute is included only when an error can be attributed to one archive
    member. Manifest validation failures retain their structured issues.
    """

    __slots__ = ("code", "member", "manifest_issues")

    def __init__(
        self,
        code: str,
        message: str,
        *,
        member: str | None = None,
        manifest_issues: tuple[ManifestIssue, ...] | list[ManifestIssue] = (),
    ) -> None:
        normalized_code = code.strip() if isinstance(code, str) else ""
        if not normalized_code:
            raise ValueError("package inspection error code must be a non-empty string")
        if not isinstance(message, str) or not message.strip():
            raise ValueError("package inspection error message must be a non-empty string")
        if member is not None and (not isinstance(member, str) or not member):
            raise ValueError("package inspection error member must be a non-empty string or None")

        self.code = normalized_code
        self.member = member
        self.manifest_issues = tuple(manifest_issues)
        super().__init__(message)


# ZIP inspection limits. These are deliberately centralized so a later
# compatibility review can tune them without changing the inspection contract.
MAX_ARCHIVE_ENTRIES = 4096  # Includes explicit directory entries; supports bundled runtime source trees and wheels.
MAX_PACKAGE_FILE_BYTES = 16 * 1024 * 1024
MAX_PACKAGE_TOTAL_BYTES = 64 * 1024 * 1024
MAX_PACKAGE_ARCHIVE_BYTES = 64 * 1024 * 1024
MAX_PACKAGE_MANIFEST_BYTES = MAX_MANIFEST_BYTES
MAX_PACKAGE_COMPRESSION_RATIO = 100
MAX_PACKAGE_PATH_CHARS = 1024
MAX_PACKAGE_PATH_SEGMENT_CHARS = 255
SUPPORTED_ZIP_COMPRESSION = frozenset({0, 8})  # ZIP_STORED and ZIP_DEFLATED.

_WINDOWS_RESERVED_NAMES = frozenset(
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{number}" for number in range(1, 10)}
    | {f"LPT{number}" for number in range(1, 10)}
)
_WINDOWS_INVALID_PATH_CHARS = frozenset('<>:"|?*')


def _normalize_member_path(name: str, *, is_directory: bool = False) -> str:
    """Validate and normalize one ZIP member name as a portable POSIX path.

    Explicit directory entries may have one trailing slash. The returned
    value never has a leading or trailing slash. It is metadata only and must
    never be joined to a filesystem destination without installer-side checks.
    """
    if not isinstance(name, str) or not name:
        raise PackageInspectionError("invalid_member_path", "archive member path is empty")

    if "\\" in name:
        raise PackageInspectionError(
            "invalid_member_path", "archive member paths must use POSIX separators", member=name
        )
    if name.startswith("/") or name.startswith("//"):
        raise PackageInspectionError(
            "invalid_member_path", "archive member path must be relative", member=name
        )
    if any(unicodedata.category(char) == "Cc" for char in name):
        raise PackageInspectionError(
            "invalid_member_path", "archive member path contains a control character", member=name
        )

    normalized = unicodedata.normalize("NFC", name)
    if is_directory:
        if not normalized.endswith("/"):
            raise PackageInspectionError(
                "invalid_member_path", "directory entry must end with '/'", member=name
            )
        normalized = normalized[:-1]
    elif normalized.endswith("/"):
        raise PackageInspectionError(
            "invalid_member_path", "file entry must not end with '/'", member=name
        )

    if not normalized or len(normalized) > MAX_PACKAGE_PATH_CHARS:
        raise PackageInspectionError(
            "invalid_member_path", "archive member path is empty or too long", member=name
        )

    segments = normalized.split("/")
    for segment in segments:
        if segment in {"", ".", ".."}:
            raise PackageInspectionError(
                "invalid_member_path", "archive member path contains an unsafe segment", member=name
            )
        if len(segment) > MAX_PACKAGE_PATH_SEGMENT_CHARS:
            raise PackageInspectionError(
                "invalid_member_path", "archive member path segment is too long", member=name
            )
        if segment.endswith((".", " ")):
            raise PackageInspectionError(
                "invalid_member_path",
                "archive member path segment ends with a dot or space",
                member=name,
            )
        if any(char in _WINDOWS_INVALID_PATH_CHARS for char in segment):
            raise PackageInspectionError(
                "invalid_member_path",
                "archive member path contains a non-portable character",
                member=name,
            )
        device_stem = segment.split(".", 1)[0].upper()
        if device_stem in _WINDOWS_RESERVED_NAMES:
            raise PackageInspectionError(
                "invalid_member_path",
                "archive member path uses a reserved device name",
                member=name,
            )

    return normalized


@dataclass(frozen=True, slots=True)
class PackageFile:
    """Safe descriptive metadata for one regular file inside a package."""

    path: str
    size: int
    crc32: int


@dataclass(frozen=True, slots=True)
class PackageInspectionResult:
    """Validated manifest and deterministic archive-member inventory."""

    manifest: dict[str, Any]
    files: tuple[PackageFile, ...]


@contextmanager
def _open_package_source(source: str | os.PathLike[str] | BinaryIO) -> Iterator[BinaryIO]:
    """Yield a package stream at offset zero without taking ownership of streams.

    Filesystem paths are opened in binary read-only mode and closed here.
    Caller-owned streams must be readable and seekable; their original
    position is restored and the stream is left open on every exit path.
    """
    if isinstance(source, (str, os.PathLike)):
        try:
            path = os.fspath(source)
            if not isinstance(path, str):
                raise TypeError("package paths must resolve to text paths")
            stream = open(path, "rb")
        except (OSError, TypeError, ValueError) as exc:
            raise PackageInspectionError(
                "source_unreadable", f"could not open package source: {exc}"
            ) from exc
        with stream:
            yield stream
        return

    required_methods = ("read", "seek", "tell", "seekable", "readable")
    if any(not callable(getattr(source, name, None)) for name in required_methods):
        raise PackageInspectionError(
            "invalid_source",
            "package source must be a filesystem path or a seekable binary stream",
        )

    original_position: int | None = None
    try:
        if not source.readable() or not source.seekable():
            raise PackageInspectionError(
                "invalid_source",
                "package stream must be readable and seekable",
            )
        original_position = source.tell()
        source.seek(0)
        sample = source.read(0)
        if not isinstance(sample, (bytes, bytearray)):
            raise PackageInspectionError(
                "invalid_source", "package stream must be opened in binary mode"
            )
    except PackageInspectionError:
        if original_position is not None:
            source.seek(original_position)
        raise
    except (OSError, ValueError, TypeError, AttributeError) as exc:
        if original_position is not None:
            try:
                source.seek(original_position)
            except (OSError, ValueError, TypeError):
                pass
        raise PackageInspectionError(
            "source_unreadable", f"could not read package stream: {exc}"
        ) from exc

    try:
        yield source
    finally:
        if original_position is not None:
            try:
                source.seek(original_position)
            except (OSError, ValueError, TypeError) as exc:
                raise PackageInspectionError(
                    "source_restore_failed",
                    f"could not restore package stream position: {exc}",
                ) from exc


def _validate_zip_directory(stream: BinaryIO) -> tuple[zipfile.ZipInfo, ...]:
    """Validate ZIP central-directory metadata without reading member payloads."""
    try:
        stream.seek(0, os.SEEK_END)
        archive_size = stream.tell()
        stream.seek(0)
    except (OSError, ValueError, TypeError) as exc:
        raise PackageInspectionError(
            "source_unreadable", f"could not inspect package stream: {exc}"
        ) from exc

    if archive_size > MAX_PACKAGE_ARCHIVE_BYTES:
        raise PackageInspectionError(
            "archive_too_large",
            f"compressed package exceeds the {MAX_PACKAGE_ARCHIVE_BYTES}-byte limit",
        )

    try:
        archive = zipfile.ZipFile(stream, mode="r")
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError) as exc:
        raise PackageInspectionError(
            "invalid_zip", f"package is not a readable ZIP archive: {exc}"
        ) from exc

    with archive:
        try:
            entries = tuple(archive.infolist())
        except (zipfile.BadZipFile, OSError, EOFError) as exc:
            raise PackageInspectionError(
                "invalid_zip", f"could not read ZIP directory: {exc}"
            ) from exc

        if len(entries) > MAX_ARCHIVE_ENTRIES:
            raise PackageInspectionError(
                "too_many_entries",
                f"archive contains more than {MAX_ARCHIVE_ENTRIES} entries",
            )

        seen: dict[str, tuple[str, bool]] = {}
        normalized_entries: list[tuple[zipfile.ZipInfo, str, bool]] = []
        total_size = 0
        root_manifest_count = 0

        for info in entries:
            raw_name = info.filename
            is_directory = raw_name.endswith("/")
            normalized = _normalize_member_path(raw_name, is_directory=is_directory)
            duplicate_key = normalized.casefold()

            if duplicate_key in seen:
                previous_name, previous_is_directory = seen[duplicate_key]
                raise PackageInspectionError(
                    "duplicate_member",
                    f"archive member duplicates {previous_name!r} after path normalization",
                    member=raw_name,
                )
            seen[duplicate_key] = (raw_name, is_directory)

            if info.flag_bits & 0x1:
                raise PackageInspectionError(
                    "encrypted_member", "encrypted ZIP members are not supported", member=raw_name
                )
            if info.compress_type not in SUPPORTED_ZIP_COMPRESSION:
                raise PackageInspectionError(
                    "unsupported_compression",
                    "ZIP member uses an unsupported compression method",
                    member=raw_name,
                )
            if info.file_size < 0 or info.compress_size < 0:
                raise PackageInspectionError(
                    "invalid_member_size", "ZIP member has an invalid size", member=raw_name
                )

            mode = (info.external_attr >> 16) & 0xFFFF
            file_type = stat.S_IFMT(mode)
            if file_type == stat.S_IFLNK or file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
                raise PackageInspectionError(
                    "unsupported_member_type",
                    "ZIP member is a symbolic link or non-regular filesystem entry",
                    member=raw_name,
                )
            if is_directory:
                if file_type == stat.S_IFREG or info.file_size != 0:
                    raise PackageInspectionError(
                        "invalid_directory_entry",
                        "directory entry has regular-file metadata or a payload",
                        member=raw_name,
                    )
            elif file_type == stat.S_IFDIR:
                raise PackageInspectionError(
                    "invalid_file_entry",
                    "file entry has directory metadata",
                    member=raw_name,
                )

            if not is_directory:
                if info.file_size > MAX_PACKAGE_FILE_BYTES:
                    raise PackageInspectionError(
                        "member_too_large",
                        f"ZIP member exceeds the {MAX_PACKAGE_FILE_BYTES}-byte limit",
                        member=raw_name,
                    )
                total_size += info.file_size
                if total_size > MAX_PACKAGE_TOTAL_BYTES:
                    raise PackageInspectionError(
                        "package_contents_too_large",
                        f"uncompressed package contents exceed {MAX_PACKAGE_TOTAL_BYTES} bytes",
                        member=raw_name,
                    )
                if info.file_size:
                    if not info.compress_size:
                        raise PackageInspectionError(
                            "invalid_compression_ratio",
                            "non-empty ZIP member has zero compressed size",
                            member=raw_name,
                        )
                    if info.file_size / info.compress_size > MAX_PACKAGE_COMPRESSION_RATIO:
                        raise PackageInspectionError(
                            "compression_ratio_exceeded",
                            f"ZIP member exceeds the {MAX_PACKAGE_COMPRESSION_RATIO}:1 compression ratio",
                            member=raw_name,
                        )
                if normalized == "manifest.json":
                    root_manifest_count += 1
                    if info.file_size > MAX_PACKAGE_MANIFEST_BYTES:
                        raise PackageInspectionError(
                            "manifest_too_large",
                            f"manifest exceeds the {MAX_PACKAGE_MANIFEST_BYTES}-byte limit",
                            member=raw_name,
                        )

            normalized_entries.append((info, normalized, is_directory))

        if root_manifest_count != 1:
            raise PackageInspectionError(
                "manifest_count",
                "package must contain exactly one root manifest.json file",
            )

        # A regular file cannot also be used as a parent directory.
        file_paths = {
            normalized.casefold()
            for _, normalized, is_directory in normalized_entries
            if not is_directory
        }
        for _, normalized, _ in normalized_entries:
            parts = normalized.split("/")
            for index in range(1, len(parts)):
                parent = "/".join(parts[:index]).casefold()
                if parent in file_paths:
                    raise PackageInspectionError(
                        "member_path_conflict",
                        "a regular file is also used as a parent directory",
                        member=normalized,
                    )

        return entries


def _read_and_validate_members(
    stream: BinaryIO, entries: tuple[zipfile.ZipInfo, ...]
) -> PackageInspectionResult:
    """Read every regular member to EOF, validating CRC and manifest content."""
    files: list[PackageFile] = []
    member_hashes: dict[str, str] = {}
    manifest_bytes: bytes | None = None

    try:
        with zipfile.ZipFile(stream, mode="r") as archive:
            for info in entries:
                if info.is_dir():
                    continue

                member_data = bytearray() if info.filename == "manifest.json" else None
                member_digest = hashlib.sha256()
                bytes_read = 0
                try:
                    with archive.open(info, mode="r") as member_stream:
                        while True:
                            chunk = member_stream.read(64 * 1024)
                            if not chunk:
                                break
                            bytes_read += len(chunk)
                            if bytes_read > info.file_size:
                                raise PackageInspectionError(
                                    "member_size_mismatch",
                                    "ZIP member expanded beyond its declared size",
                                    member=info.filename,
                                )
                            member_digest.update(chunk)
                            if member_data is not None:
                                if len(member_data) + len(chunk) > MAX_PACKAGE_MANIFEST_BYTES:
                                    raise PackageInspectionError(
                                        "manifest_too_large",
                                        f"manifest exceeds the {MAX_PACKAGE_MANIFEST_BYTES}-byte limit",
                                        member=info.filename,
                                    )
                                member_data.extend(chunk)
                except PackageInspectionError:
                    raise
                except (
                    zipfile.BadZipFile,
                    RuntimeError,
                    NotImplementedError,
                    EOFError,
                    OSError,
                    zlib.error,
                ) as exc:
                    raise PackageInspectionError(
                        "member_read_failed",
                        f"could not read or verify ZIP member: {exc}",
                        member=info.filename,
                    ) from exc

                if bytes_read != info.file_size:
                    raise PackageInspectionError(
                        "member_size_mismatch",
                        "ZIP member size does not match its declared size",
                        member=info.filename,
                    )

                normalized_path = _normalize_member_path(info.filename)
                files.append(
                    PackageFile(
                        path=normalized_path,
                        size=info.file_size,
                        crc32=info.CRC,
                    )
                )
                member_hashes[normalized_path] = member_digest.hexdigest()
                if member_data is not None:
                    manifest_bytes = bytes(member_data)
    except PackageInspectionError:
        raise
    except (zipfile.BadZipFile, zipfile.LargeZipFile, OSError, EOFError) as exc:
        raise PackageInspectionError(
            "invalid_zip", f"could not inspect ZIP package contents: {exc}"
        ) from exc

    if manifest_bytes is None:
        # The central-directory validator should already have guaranteed this.
        raise PackageInspectionError(
            "manifest_count", "package must contain exactly one root manifest.json file"
        )

    try:
        manifest = parse_manifest(manifest_bytes)
    except ManifestValidationError as exc:
        raise PackageInspectionError(
            "manifest_invalid",
            f"plugin manifest is invalid: {exc}",
            member="manifest.json",
            manifest_issues=exc.issues,
        ) from exc

    inventory = {item.path: item for item in files}

    for component in manifest["components"]:
        for provider in component.get("provides", []):
            provisioning = provider.get("provisioning", {})
            lockfile = provisioning.get("lockfile") if isinstance(provisioning, dict) else None
            if lockfile is None:
                continue
            lockfile_entry = inventory.get(lockfile)
            if lockfile_entry is None:
                raise PackageInspectionError(
                    "provider_lockfile_missing",
                    "declared provider dependency lock file is not a regular file in the package",
                    member=lockfile,
                )
            if lockfile_entry.size == 0:
                raise PackageInspectionError(
                    "provider_lockfile_empty",
                    "declared provider dependency lock file must not be empty",
                    member=lockfile,
                )
            if lockfile_entry.size > MAX_PYTHON_LOCKFILE_BYTES:
                raise PackageInspectionError(
                    "provider_lockfile_too_large",
                    f"declared provider dependency lock file exceeds {MAX_PYTHON_LOCKFILE_BYTES} bytes",
                    member=lockfile,
                )
            try:
                with zipfile.ZipFile(stream, mode="r") as package_archive:
                    lockfile_payload = package_archive.read(lockfile)
                validate_python_lockfile(lockfile_payload)
            except PythonLockfileError as exc:
                raise PackageInspectionError(
                    "provider_lockfile_invalid",
                    f"declared provider dependency lock file is invalid ({exc.code}): {exc}",
                    member=lockfile,
                ) from exc
            except (OSError, zipfile.BadZipFile, EOFError, KeyError) as exc:
                raise PackageInspectionError(
                    "provider_lockfile_read_failed",
                    f"could not read declared provider dependency lock file: {exc}",
                    member=lockfile,
                ) from exc

    runtime = manifest.get("runtime")
    if runtime is not None:
        entrypoint = runtime["entrypoint"]
        entrypoint_file = inventory.get(entrypoint)
        if entrypoint_file is None:
            raise PackageInspectionError(
                "runtime_entrypoint_missing",
                "declared runtime entrypoint is not a regular file in the package",
                member=entrypoint,
            )
        if entrypoint_file.size == 0:
            raise PackageInspectionError(
                "runtime_entrypoint_empty",
                "declared runtime entrypoint must not be empty",
                member=entrypoint,
            )

    runtime_wheel_members = 0
    runtime_wheel_expanded_bytes = 0
    for component in manifest["components"]:
        component_runtime = component.get("runtime")
        if component_runtime is None:
            continue
        entrypoint = component_runtime["entrypoint"]
        entrypoint_file = inventory.get(entrypoint)
        if entrypoint_file is None:
            raise PackageInspectionError(
                "integration_runtime_entrypoint_missing",
                "declared Integration runtime entrypoint is not a regular file in the package",
                member=entrypoint,
            )
        if entrypoint_file.size == 0:
            raise PackageInspectionError(
                "integration_runtime_entrypoint_empty",
                "declared Integration runtime entrypoint must not be empty",
                member=entrypoint,
            )
        for wheel in component_runtime["wheels"]:
            wheel_path = wheel["path"]
            wheel_file = inventory.get(wheel_path)
            if wheel_file is None:
                raise PackageInspectionError(
                    "runtime_wheel_missing",
                    "declared runtime wheel is not a regular file in the package",
                    member=wheel_path,
                )
            if wheel_file.size == 0:
                raise PackageInspectionError(
                    "runtime_wheel_empty",
                    "declared runtime wheel must not be empty",
                    member=wheel_path,
                )
            if member_hashes.get(wheel_path) != wheel["sha256"]:
                raise PackageInspectionError(
                    "runtime_wheel_hash_mismatch",
                    "runtime wheel SHA-256 does not match its manifest declaration",
                    member=wheel_path,
                )
            try:
                with zipfile.ZipFile(stream, mode="r") as package_archive:
                    wheel_payload = package_archive.read(wheel_path)
                validated_wheel = validate_wheel(wheel_payload, wheel_path.rsplit("/", 1)[-1])
                runtime_wheel_members += validated_wheel.members
                runtime_wheel_expanded_bytes += validated_wheel.expanded_bytes
                if runtime_wheel_members > MAX_RUNTIME_WHEEL_MEMBERS:
                    raise PackageInspectionError(
                        "runtime_wheel_member_count",
                        "declared runtime wheels exceed the aggregate member-count limit",
                        member=wheel_path,
                    )
                if runtime_wheel_expanded_bytes > MAX_RUNTIME_WHEEL_EXPANDED_BYTES:
                    raise PackageInspectionError(
                        "runtime_wheel_expanded_too_large",
                        "declared runtime wheels exceed the aggregate expanded-size limit",
                        member=wheel_path,
                    )
            except WheelValidationError as exc:
                raise PackageInspectionError(
                    "runtime_wheel_invalid",
                    f"declared runtime wheel is invalid ({exc.code}): {exc}",
                    member=(
                        wheel_path
                        if exc.member in {None, wheel_path.rsplit("/", 1)[-1]}
                        else f"{wheel_path}!{exc.member}"
                    ),
                ) from exc
            except (OSError, zipfile.BadZipFile, EOFError, KeyError) as exc:
                raise PackageInspectionError(
                    "runtime_wheel_read_failed",
                    f"could not read declared runtime wheel: {exc}",
                    member=wheel_path,
                ) from exc

    files.sort(key=lambda item: item.path)
    return PackageInspectionResult(manifest=manifest, files=tuple(files))


def inspect_package(source: str | os.PathLike[str] | BinaryIO) -> PackageInspectionResult:
    """Inspect a ZIP-based plugin package without extracting or executing it.

    Paths are opened read-only and closed by this function. Caller-owned
    seekable binary streams remain open and have their original position
    restored. Every regular member is read to EOF so ZIP CRC checks are applied.
    """
    with _open_package_source(source) as stream:
        entries = _validate_zip_directory(stream)
        return _read_and_validate_members(stream, entries)



__all__ = [
    "PackageFile",
    "PackageInspectionError",
    "PackageInspectionResult",
    "inspect_package",
]
