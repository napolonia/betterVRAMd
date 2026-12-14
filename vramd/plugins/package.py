"""Public data contracts for safe plugin package inspection.

Archive parsing and inspection are implemented separately so callers can depend
on stable result and error types without coupling to ZIP internals.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import os
from typing import Any, BinaryIO, Iterator
import unicodedata

from .validation import MAX_MANIFEST_BYTES, ManifestIssue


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
MAX_ARCHIVE_ENTRIES = 256  # Includes explicit directory entries.
MAX_PACKAGE_FILE_BYTES = 16 * 1024 * 1024
MAX_PACKAGE_TOTAL_BYTES = 64 * 1024 * 1024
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


__all__ = [
    "PackageFile",
    "PackageInspectionError",
    "PackageInspectionResult",
]
