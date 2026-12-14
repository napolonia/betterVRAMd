"""Public data contracts for safe plugin package inspection.

Archive parsing and inspection are implemented separately so callers can depend
on stable result and error types without coupling to ZIP internals.
"""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass
import os
from typing import Any, BinaryIO, Iterator

from .validation import ManifestIssue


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
