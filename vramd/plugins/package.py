"""Public data contracts for safe plugin package inspection.

Archive parsing and inspection are implemented separately so callers can depend
on stable result and error types without coupling to ZIP internals.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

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


__all__ = [
    "PackageFile",
    "PackageInspectionError",
    "PackageInspectionResult",
]
