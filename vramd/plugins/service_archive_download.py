"""Acquire and unpack a hash-pinned source archive for a managed Service.

This is an installation-time primitive. Service runtime code never downloads
its own source tree.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import tarfile
import tempfile
from typing import Any, Callable
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener


MAX_SERVICE_ARCHIVE_BYTES = 100 * 1024 * 1024
MAX_SERVICE_ARCHIVE_EXPANDED_BYTES = 1024 * 1024 * 1024
DOWNLOAD_CHUNK_BYTES = 64 * 1024


class ServiceArchiveError(ValueError):
    """A pinned managed-Service source archive could not be installed."""


@dataclass(frozen=True, slots=True)
class MaterializedServiceArchive:
    """The extracted source directory created by one acquisition operation."""

    path: Path
    sha256: str
    source_bytes: int


def _validate_archive_declaration(url: Any, sha256: Any, strip_prefix: Any) -> None:
    if (
        not isinstance(url, str)
        or len(url) > 2048
        or urlsplit(url).scheme != "https"
        or not urlsplit(url).hostname
        or urlsplit(url).username is not None
        or urlsplit(url).password is not None
        or urlsplit(url).fragment
    ):
        raise ServiceArchiveError("archive_url_invalid")
    if not isinstance(sha256, str) or re.fullmatch(r"[0-9a-f]{64}", sha256) is None:
        raise ServiceArchiveError("archive_digest_invalid")
    if (
        not isinstance(strip_prefix, str)
        or not strip_prefix
        or len(strip_prefix) > 512
        or strip_prefix.startswith("/")
        or "\\" in strip_prefix
        or any(part in {"", ".", ".."} for part in strip_prefix.split("/"))
    ):
        raise ServiceArchiveError("archive_prefix_invalid")


def _download_archive(url: str, expected_sha256: str, temporary_root: Path, opener) -> tuple[Path, int]:
    request = Request(url, headers={"User-Agent": "betterVRAMd/1", "Accept": "application/octet-stream"})
    fd, raw_path = tempfile.mkstemp(prefix=".service-archive-", suffix=".tar.gz", dir=temporary_root)
    path = Path(raw_path)
    digest = hashlib.sha256()
    total = 0
    try:
        with os.fdopen(fd, "wb") as output:
            try:
                response = opener.open(request)
                with response:
                    final_url = urlsplit(response.geturl())
                    if final_url.scheme != "https" or not final_url.hostname:
                        raise ServiceArchiveError("archive_redirect_invalid")
                    declared = response.headers.get("Content-Length")
                    if declared is not None:
                        try:
                            if int(declared) < 0 or int(declared) > MAX_SERVICE_ARCHIVE_BYTES:
                                raise ServiceArchiveError("archive_too_large")
                        except ValueError as exc:
                            raise ServiceArchiveError("archive_content_length_invalid") from exc
                    while True:
                        chunk = response.read(min(DOWNLOAD_CHUNK_BYTES, MAX_SERVICE_ARCHIVE_BYTES + 1 - total))
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_SERVICE_ARCHIVE_BYTES:
                            raise ServiceArchiveError("archive_too_large")
                        digest.update(chunk)
                        output.write(chunk)
            except ServiceArchiveError:
                raise
            except (HTTPError, URLError, OSError, ValueError) as exc:
                raise ServiceArchiveError("archive_download_failed") from exc
            output.flush()
            os.fsync(output.fileno())
        actual = digest.hexdigest()
        if actual != expected_sha256:
            raise ServiceArchiveError("archive_digest_mismatch")
        return path, total
    except BaseException:
        path.unlink(missing_ok=True)
        raise


def _extract_archive(archive_path: Path, strip_prefix: str, destination: Path) -> None:
    expected_prefix = PurePosixPath(strip_prefix)
    total = 0
    found = False
    seen: set[PurePosixPath] = set()
    symlinks: list[tuple[PurePosixPath, str, PurePosixPath]] = []
    try:
        archive = tarfile.open(archive_path, mode="r:gz")
    except (tarfile.TarError, OSError) as exc:
        raise ServiceArchiveError("archive_format_invalid") from exc
    with archive:
        for member in archive:
            member_path = PurePosixPath(member.name)
            if member_path.is_absolute() or "\\" in member.name or any(
                part in {"", ".", ".."} for part in member_path.parts
            ):
                raise ServiceArchiveError("archive_path_invalid")
            if member_path == expected_prefix:
                if not member.isdir():
                    raise ServiceArchiveError("archive_prefix_not_directory")
                found = True
                continue
            if member_path.parts[:len(expected_prefix.parts)] != expected_prefix.parts:
                continue
            relative = PurePosixPath(*member_path.parts[len(expected_prefix.parts):])
            if not relative.parts:
                continue
            if relative in seen:
                raise ServiceArchiveError("archive_duplicate_path")
            seen.add(relative)
            target = destination.joinpath(*relative.parts)
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                found = True
                continue
            if member.issym():
                link_target = PurePosixPath(member.linkname)
                if (
                    not member.linkname
                    or link_target.is_absolute()
                    or "\\\\" in member.linkname
                    or "\\x00" in member.linkname
                ):
                    raise ServiceArchiveError("archive_symlink_target_invalid")
                resolved_parts = list(relative.parent.parts)
                for part in link_target.parts:
                    if part in {"", "."}:
                        continue
                    if part == "..":
                        if not resolved_parts:
                            raise ServiceArchiveError("archive_symlink_target_invalid")
                        resolved_parts.pop()
                    else:
                        resolved_parts.append(part)
                if not resolved_parts:
                    raise ServiceArchiveError("archive_symlink_target_invalid")
                symlinks.append((relative, member.linkname, PurePosixPath(*resolved_parts)))
                found = True
                continue
            if not member.isfile():
                raise ServiceArchiveError("archive_non_regular_entry")
            total += member.size
            if member.size < 0 or total > MAX_SERVICE_ARCHIVE_EXPANDED_BYTES:
                raise ServiceArchiveError("archive_expanded_size_exceeded")
            target.parent.mkdir(parents=True, exist_ok=True)
            source = archive.extractfile(member)
            if source is None:
                raise ServiceArchiveError("archive_entry_unreadable")
            with source, target.open("xb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
            target.chmod(member.mode & 0o777)
            found = True
        # Create relative source-tree symlinks only after regular entries have
        # been extracted, so archive members cannot traverse a link while
        # writing. Targets must resolve to an extracted regular file/directory
        # within the selected prefix; chained and dangling links are rejected.
        for relative, linkname, resolved in symlinks:
            link_path = destination.joinpath(*relative.parts)
            resolved_path = destination.joinpath(*resolved.parts)
            try:
                target_info = resolved_path.lstat()
            except OSError as exc:
                raise ServiceArchiveError("archive_symlink_target_missing") from exc
            if stat.S_ISLNK(target_info.st_mode) or not (
                stat.S_ISDIR(target_info.st_mode) or stat.S_ISREG(target_info.st_mode)
            ):
                raise ServiceArchiveError("archive_symlink_target_invalid")
            link_path.parent.mkdir(parents=True, exist_ok=True)
            try:
                link_path.symlink_to(linkname)
            except FileExistsError as exc:
                raise ServiceArchiveError("archive_duplicate_path") from exc
    if not found or not any(destination.iterdir()):
        raise ServiceArchiveError("archive_prefix_missing")


def materialize_service_archive(
    url: str,
    sha256: str,
    strip_prefix: str,
    destination: str | os.PathLike[str],
    *,
    opener=None,
    on_destination_created: Callable[[Path, tuple[int, int, int]], None] | None = None,
) -> MaterializedServiceArchive:
    """Download, verify, and extract one pinned source archive into destination.

    The destination must not already exist. On failure, only the destination
    created by this call is removed.
    """
    _validate_archive_declaration(url, sha256, strip_prefix)
    target = Path(destination)
    parent = target.parent
    try:
        parent_info = parent.lstat()
    except OSError as exc:
        raise ServiceArchiveError("archive_destination_parent_unavailable") from exc
    if stat.S_ISLNK(parent_info.st_mode) or not stat.S_ISDIR(parent_info.st_mode):
        raise ServiceArchiveError("archive_destination_parent_invalid")
    try:
        target.lstat()
    except FileNotFoundError:
        pass
    except OSError as exc:
        raise ServiceArchiveError("archive_destination_unavailable") from exc
    else:
        raise ServiceArchiveError("archive_destination_exists")

    if opener is None:
        opener = build_opener()
    archive_path: Path | None = None
    created = False
    try:
        archive_path, source_bytes = _download_archive(url, sha256, parent, opener)
        target.mkdir()
        created = True
        if on_destination_created is not None:
            info = target.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISDIR(info.st_mode):
                raise ServiceArchiveError("archive_destination_invalid")
            on_destination_created(target, (info.st_dev, info.st_ino, stat.S_IFMT(info.st_mode)))
        _extract_archive(archive_path, strip_prefix, target)
        return MaterializedServiceArchive(target, sha256, source_bytes)
    except BaseException:
        if created:
            shutil.rmtree(target, ignore_errors=True)
        raise
    finally:
        if archive_path is not None:
            archive_path.unlink(missing_ok=True)


__all__ = [
    "MAX_SERVICE_ARCHIVE_BYTES",
    "MAX_SERVICE_ARCHIVE_EXPANDED_BYTES",
    "ServiceArchiveError",
    "MaterializedServiceArchive",
    "materialize_service_archive",
]
