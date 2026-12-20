"""Offline structural validation for Python wheel artifacts in .bvrplugin payloads.

This module inspects wheel archives only. It never imports package code, runs
install hooks, extracts files, resolves dependencies, or accesses the network.
"""
from __future__ import annotations

import base64
import csv
from dataclasses import dataclass
from email.parser import BytesParser
import hashlib
import io
import re
import stat
import zipfile


MAX_WHEEL_MEMBERS = 4096
MAX_WHEEL_EXPANDED_BYTES = 128 * 1024 * 1024
# A single legitimate native/data file may occupy most of a wheel. Keep the
# per-member ceiling aligned with the existing per-wheel expanded-size cap.
MAX_WHEEL_MEMBER_BYTES = MAX_WHEEL_EXPANDED_BYTES
MAX_WHEEL_COMPRESSION_RATIO = 100
MAX_RUNTIME_WHEEL_MEMBERS = 16384
MAX_RUNTIME_WHEEL_EXPANDED_BYTES = 256 * 1024 * 1024
MAX_MANYLINUX_GLIBC_MINOR = 39
_COPY_CHUNK_BYTES = 64 * 1024

_WHEEL_FILENAME = re.compile(
    r"^(?P<distribution>[A-Za-z0-9_]+)-(?P<version>[A-Za-z0-9_.!+]+)"
    r"(?:-(?P<build>[0-9][A-Za-z0-9_.]*))?"
    r"-(?P<python>[A-Za-z0-9_.]+)-(?P<abi>[A-Za-z0-9_.]+)"
    r"-(?P<platform>[A-Za-z0-9_.]+)\.whl$"
)
_DIST_INFO = re.compile(r"^(?P<distribution>[A-Za-z0-9_]+)-(?P<version>.+)\.dist-info$")
_SUPPORTED_RECORD_HASHES = frozenset({"sha256", "sha384", "sha512"})


class WheelValidationError(ValueError):
    """A wheel does not satisfy the supported offline runtime profile."""

    __slots__ = ("code", "member")

    def __init__(self, code: str, message: str, *, member: str | None = None) -> None:
        self.code = code
        self.member = member
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class WheelFilename:
    """Wheel filename identity and expanded compatibility tags."""

    filename: str
    distribution: str
    version: str
    tags: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ValidatedWheel:
    """Validated wheel identity and bounded archive accounting."""

    filename: str
    distribution: str
    version: str
    members: int
    expanded_bytes: int
    tags: tuple[str, ...]


class WheelFilenameError(ValueError):
    """A wheel filename is malformed or incompatible with the runtime profile."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


def _fail(code: str, message: str, member: str | None = None) -> None:
    raise WheelValidationError(code, message, member=member)


def _safe_wheel_path(path: str) -> str:
    if (
        not path
        or path.startswith("/")
        or "\\" in path
        or any(ord(char) < 32 or ord(char) == 127 for char in path)
    ):
        _fail("wheel_unsafe_path", "wheel member path is not a safe relative POSIX path", path)
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        _fail("wheel_unsafe_path", "wheel member path contains an unsafe segment", path)
    if any(part.endswith((".", " ")) for part in parts):
        _fail("wheel_unsafe_path", "wheel member path has a non-portable segment", path)
    if any(part.lower().endswith(".pth") for part in parts):
        _fail("wheel_startup_customization", "wheel .pth files are not permitted", path)
    return path


def _compatible_tag(tag: str) -> bool:
    parts = tag.split("-")
    if len(parts) != 3:
        return False
    python_tag, abi_tag, platform_tag = parts
    if platform_tag == "any":
        return python_tag in {"py3", "cp314"} and abi_tag == "none"
    if platform_tag == "linux_x86_64":
        platform_ok = True
    elif platform_tag in {"manylinux2014_x86_64"}:
        platform_ok = True
    else:
        match = re.fullmatch(r"manylinux_2_(\d+)_x86_64", platform_tag)
        platform_ok = bool(match and int(match.group(1)) <= MAX_MANYLINUX_GLIBC_MINOR)
    if not platform_ok:
        return False
    python_ok = python_tag == "cp314" or (
        python_tag.startswith("cp") and python_tag[2:].isdigit()
        and len(python_tag[2:]) in {2, 3} and int(python_tag[2:]) < 314
        and abi_tag == "abi3"
    )
    abi_ok = abi_tag in {"cp314", "abi3", "none"}
    return python_ok and abi_ok


def _parse_wheel_tags(filename: str) -> tuple[str, str, str, tuple[str, ...]]:
    match = _WHEEL_FILENAME.fullmatch(filename)
    if match is None:
        _fail("wheel_filename_invalid", "wheel filename does not follow the supported wheel naming format", filename)
    distribution = match.group("distribution").replace("_", "-").lower()
    version = match.group("version")
    python_tags = match.group("python").split(".")
    abi_tags = match.group("abi").split(".")
    platform_tags = match.group("platform").split(".")
    tags = tuple(
        f"{python}-{abi}-{platform}"
        for python in python_tags
        for abi in abi_tags
        for platform in platform_tags
    )
    if not any(_compatible_tag(tag) for tag in tags):
        _fail(
            "wheel_incompatible",
            "wheel is not compatible with the Linux x86_64 CPython 3.14 runtime profile",
            filename,
        )
    return distribution, version, match.group("build") or "", tags


def parse_wheel_filename(filename: str) -> WheelFilename:
    """Validate a wheel filename without requiring the wheel archive bytes."""
    try:
        distribution, version, _build, tags = _parse_wheel_tags(filename)
    except WheelValidationError as exc:
        raise WheelFilenameError(exc.code, str(exc)) from exc
    return WheelFilename(
        filename=filename,
        distribution=distribution,
        version=version,
        tags=tags,
    )


def _read_member(archive: zipfile.ZipFile, info: zipfile.ZipInfo, limit: int) -> bytes:
    if info.file_size > limit:
        _fail("wheel_member_too_large", "wheel member exceeds its expanded-size limit", info.filename)
    output = bytearray()
    try:
        with archive.open(info, "r") as source:
            while True:
                chunk = source.read(_COPY_CHUNK_BYTES)
                if not chunk:
                    break
                if len(output) + len(chunk) > limit:
                    _fail("wheel_member_too_large", "wheel member expanded beyond its size limit", info.filename)
                output.extend(chunk)
    except WheelValidationError:
        raise
    except (OSError, EOFError, RuntimeError, zipfile.BadZipFile, NotImplementedError) as exc:
        raise WheelValidationError("wheel_member_corrupt", f"could not read wheel member: {exc}", member=info.filename) from exc
    if len(output) != info.file_size:
        _fail("wheel_member_size_mismatch", "wheel member size differs from its ZIP metadata", info.filename)
    return bytes(output)


def validate_wheel(data: bytes, filename: str) -> ValidatedWheel:
    """Validate a wheel's identity, compatibility, metadata, RECORD and contents."""
    if not isinstance(data, bytes):
        _fail("wheel_invalid_input", "wheel payload must be bytes", filename)
    distribution, version, _build, filename_tags = _parse_wheel_tags(filename)

    try:
        archive = zipfile.ZipFile(io.BytesIO(data), "r")
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise WheelValidationError("wheel_invalid_zip", f"wheel is not a readable ZIP archive: {exc}", member=filename) from exc

    with archive:
        infos = archive.infolist()
        if not infos or len(infos) > MAX_WHEEL_MEMBERS:
            _fail("wheel_member_count", f"wheel must contain between 1 and {MAX_WHEEL_MEMBERS} members", filename)

        seen: set[str] = set()
        file_paths: set[str] = set()
        total_expanded = 0
        files: dict[str, bytes] = {}
        for info in infos:
            if info.is_dir():
                raw = info.filename[:-1]
            else:
                raw = info.filename
            path = _safe_wheel_path(raw)
            folded = path.casefold()
            if folded in seen:
                _fail("wheel_duplicate_path", "wheel contains duplicate paths", path)
            seen.add(folded)
            mode = (info.external_attr >> 16) & 0xFFFF
            kind = stat.S_IFMT(mode)
            if kind not in (0, stat.S_IFREG, stat.S_IFDIR):
                _fail("wheel_unsupported_file_type", "wheel contains a link or special file", path)
            if info.is_dir():
                if kind == stat.S_IFREG or info.file_size:
                    _fail("wheel_invalid_directory", "wheel directory entry has file metadata or payload", path)
                continue
            if kind == stat.S_IFDIR:
                _fail("wheel_invalid_file", "wheel file entry has directory metadata", path)
            if info.compress_type not in {zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED}:
                _fail("wheel_compression_unsupported", "wheel uses an unsupported ZIP compression method", path)
            file_paths.add(path.casefold())
            if info.file_size < 0 or info.file_size > MAX_WHEEL_MEMBER_BYTES:
                _fail("wheel_member_too_large", "wheel member exceeds its expanded-size limit", path)
            if info.file_size and (not info.compress_size or info.file_size / info.compress_size > MAX_WHEEL_COMPRESSION_RATIO):
                _fail("wheel_compression_ratio", "wheel member exceeds the supported compression ratio", path)
            total_expanded += info.file_size
            if total_expanded > MAX_WHEEL_EXPANDED_BYTES:
                _fail("wheel_expanded_too_large", "wheel exceeds the total expanded-size limit", filename)

            lower_parts = [part.lower() for part in path.split("/")]
            data_segments = [
                index for index, part in enumerate(lower_parts)
                if part.endswith(".data")
            ]
            if data_segments:
                expected_data_dir = f"{filename.split('-', 1)[0]}-{version}.data"
                index = data_segments[0]
                if (
                    len(data_segments) != 1
                    or index != 0
                    or path.split("/")[0] != expected_data_dir
                    or len(lower_parts) <= index + 2
                    or lower_parts[index + 1] not in {"purelib", "platlib"}
                ):
                    _fail("wheel_data_scheme_unsupported", "only the wheel's top-level purelib and platlib data schemes are permitted", path)
            if any(part in {"scripts", "bin", "headers"} for part in lower_parts):
                _fail("wheel_executable_payload", "wheel script and header payloads are not permitted", path)
            files[path] = _read_member(archive, info, MAX_WHEEL_MEMBER_BYTES)

    for path in file_paths:
        parts = path.split("/")
        for index in range(1, len(parts)):
            if "/".join(parts[:index]) in file_paths:
                _fail("wheel_path_conflict", "a wheel file is also used as a parent directory", path)

    dist_info_dirs = {
        path.split("/", 1)[0]
        for path in files
        if path.split("/", 1)[0].endswith(".dist-info")
    }
    if len(dist_info_dirs) != 1:
        _fail("wheel_dist_info_invalid", "wheel must contain exactly one top-level .dist-info directory", filename)
    dist_info = next(iter(dist_info_dirs))
    identity = _DIST_INFO.fullmatch(dist_info)
    if identity is None:
        _fail("wheel_dist_info_invalid", "wheel .dist-info directory name is invalid", dist_info)
    metadata_distribution = identity.group("distribution").replace("_", "-").lower()
    metadata_version = identity.group("version")
    if metadata_distribution != distribution or metadata_version != version:
        _fail("wheel_identity_mismatch", "wheel filename and .dist-info identity do not match", dist_info)

    metadata_path = f"{dist_info}/METADATA"
    wheel_path = f"{dist_info}/WHEEL"
    record_path = f"{dist_info}/RECORD"
    if not all(path in files for path in (metadata_path, wheel_path, record_path)):
        _fail("wheel_metadata_missing", "wheel must contain METADATA, WHEEL and RECORD", dist_info)

    metadata = BytesParser().parsebytes(files[metadata_path])
    meta_name = metadata.get("Name")
    meta_version = metadata.get("Version")
    if not meta_name or meta_name.replace("_", "-").lower() != distribution or meta_version != version:
        _fail("wheel_metadata_identity_mismatch", "METADATA identity does not match the wheel filename", metadata_path)

    wheel_metadata = BytesParser().parsebytes(files[wheel_path])
    if wheel_metadata.get("Wheel-Version") != "1.0":
        _fail("wheel_format_unsupported", "only Wheel-Version 1.0 is supported", wheel_path)
    declared_tags = tuple(wheel_metadata.get_all("Tag", []))
    if not declared_tags or set(declared_tags) != set(filename_tags):
        _fail("wheel_tag_metadata_mismatch", "WHEEL Tag metadata does not match the wheel filename", wheel_path)
    if not any(_compatible_tag(tag) for tag in declared_tags):
        _fail("wheel_incompatible", "WHEEL metadata has no compatible CPython 3.14 Linux x86_64 tag", wheel_path)

    try:
        rows = list(csv.reader(io.StringIO(files[record_path].decode("utf-8"))))
    except (UnicodeDecodeError, csv.Error) as exc:
        raise WheelValidationError("wheel_record_invalid", f"RECORD is not valid UTF-8 CSV: {exc}", member=record_path) from exc
    recorded: dict[str, tuple[str, str]] = {}
    for row in rows:
        if len(row) != 3 or not row[0] or row[0] in recorded:
            _fail("wheel_record_invalid", "RECORD contains a malformed or duplicate row", record_path)
        recorded[row[0]] = (row[1], row[2])
    if set(recorded) != set(files):
        _fail("wheel_record_inventory_mismatch", "RECORD does not exactly cover wheel files", record_path)
    for path, payload in files.items():
        digest, size = recorded[path]
        if path == record_path:
            if digest or size:
                _fail("wheel_record_invalid", "RECORD must not hash or size itself", record_path)
            continue
        algorithm, separator, encoded_digest = digest.partition("=")
        if (
            not separator
            or algorithm not in _SUPPORTED_RECORD_HASHES
            or not encoded_digest
            or not re.fullmatch(r"[A-Za-z0-9_-]+={0,2}", encoded_digest)
        ):
            _fail(
                "wheel_record_hash_invalid",
                "RECORD entries must use SHA-256, SHA-384 or SHA-512 hashes",
                path,
            )
        expected = base64.urlsafe_b64encode(
            hashlib.new(algorithm, payload).digest()
        ).decode("ascii").rstrip("=")
        if encoded_digest.rstrip("=") != expected or size != str(len(payload)):
            _fail("wheel_record_integrity_mismatch", "RECORD hash or size does not match wheel content", path)

    return ValidatedWheel(
        filename=filename,
        distribution=distribution,
        version=version,
        members=len(infos),
        expanded_bytes=total_expanded,
        tags=declared_tags,
    )


__all__ = [
    "MAX_WHEEL_MEMBERS",
    "MAX_WHEEL_MEMBER_BYTES",
    "MAX_WHEEL_EXPANDED_BYTES",
    "MAX_WHEEL_COMPRESSION_RATIO",
    "MAX_RUNTIME_WHEEL_MEMBERS",
    "MAX_RUNTIME_WHEEL_EXPANDED_BYTES",
    "MAX_MANYLINUX_GLIBC_MINOR",
    "WheelFilename",
    "WheelFilenameError",
    "parse_wheel_filename",
    "WheelValidationError",
    "ValidatedWheel",
    "validate_wheel",
]
