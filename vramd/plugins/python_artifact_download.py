"""Exact, hash-verified acquisition of lock-pinned PyPI wheel artifacts.

Downloads remain in a private temporary directory. This module does not
publish cache entries, install wheels, or execute downloaded content.
"""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any
from http.client import HTTPException
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import (
    HTTPRedirectHandler,
    Request,
    build_opener,
)

from .python_lockfile import (
    PYPI_INDEX_URL,
    _requires_python_matches,
    PythonLockfileError,
    PythonWheelArtifact,
    validate_python_lockfile,
)


MAX_PYPI_METADATA_BYTES = 8 * 1024 * 1024
MAX_PYTHON_WHEEL_DOWNLOAD_BYTES = 512 * 1024 * 1024
DOWNLOAD_CHUNK_BYTES = 64 * 1024
_FILES_HOST = "files.pythonhosted.org"


class PythonArtifactDownloadError(ValueError):
    """A pinned Python wheel could not be acquired and verified."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


@dataclass(frozen=True, slots=True)
class DownloadedPythonWheel:
    """Verified temporary wheel bytes owned by the caller until cleanup."""

    artifact: PythonWheelArtifact
    path: Path
    size: int
    sha256: str

    def cleanup(self) -> None:
        """Remove the temporary artifact and its private containing directory."""
        shutil.rmtree(self.path.parent, ignore_errors=True)


class _AllowedRedirectHandler(HTTPRedirectHandler):
    def __init__(self, allowed_hosts: frozenset[str]) -> None:
        super().__init__()
        self._allowed_hosts = allowed_hosts

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        try:
            port = parsed.port
        except ValueError:
            port = -1
        if (
            parsed.scheme != "https"
            or parsed.hostname not in self._allowed_hosts
            or parsed.username is not None
            or parsed.password is not None
            or parsed.fragment
            or port not in (None, 443)
        ):
            raise PythonArtifactDownloadError(
                "redirect_not_allowed",
                "PyPI returned a redirect outside the permitted HTTPS hosts",
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _https_url(url: Any, *, host: str) -> str:
    if not isinstance(url, str):
        raise PythonArtifactDownloadError("artifact_url_invalid", "PyPI artifact URL is not a string")
    parsed = urlsplit(url)
    try:
        port = parsed.port
    except ValueError as exc:
        raise PythonArtifactDownloadError("artifact_url_invalid", "PyPI artifact URL has an invalid port") from exc
    if (
        parsed.scheme != "https"
        or parsed.hostname != host
        or parsed.username is not None
        or parsed.password is not None
        or port not in (None, 443)
        or not parsed.path
        or parsed.fragment
    ):
        raise PythonArtifactDownloadError(
            "artifact_url_invalid",
            f"PyPI artifact URL must use HTTPS on {host}",
        )
    return url


def _read_bounded(response, limit: int, code: str) -> bytes:
    declared = response.headers.get("Content-Length")
    if declared is not None:
        try:
            if int(declared) < 0 or int(declared) > limit:
                raise PythonArtifactDownloadError(code, "HTTP response exceeds its permitted size")
        except ValueError as exc:
            if isinstance(exc, PythonArtifactDownloadError):
                raise
            raise PythonArtifactDownloadError("http_response_invalid", "HTTP Content-Length is invalid") from exc
    chunks: list[bytes] = []
    total = 0
    try:
        while True:
            chunk = response.read(min(DOWNLOAD_CHUNK_BYTES, limit + 1 - total))
            if not chunk:
                break
            total += len(chunk)
            if total > limit:
                raise PythonArtifactDownloadError(code, "HTTP response exceeds its permitted size")
            chunks.append(chunk)
    except (OSError, URLError, HTTPException) as exc:
        raise PythonArtifactDownloadError("network_error", f"upstream response was interrupted: {exc}") from exc
    return b"".join(chunks)


def _open_response(opener, request: Request, *, allowed_hosts: frozenset[str]):
    try:
        response = opener.open(request)
    except PythonArtifactDownloadError:
        raise
    except HTTPError as exc:
        raise PythonArtifactDownloadError(
            "http_error",
            f"upstream returned HTTP {exc.code}",
        ) from exc
    except (URLError, OSError, HTTPException, ValueError) as exc:
        raise PythonArtifactDownloadError(
            "network_error",
            f"could not retrieve the pinned PyPI artifact: {exc}",
        ) from exc
    final_url = response.geturl()
    parsed = urlsplit(final_url)
    try:
        final_port = parsed.port
    except ValueError:
        final_port = -1
    if (
        parsed.scheme != "https"
        or parsed.hostname not in allowed_hosts
        or parsed.username is not None
        or parsed.password is not None
        or parsed.fragment
        or final_port not in (None, 443)
    ):
        response.close()
        raise PythonArtifactDownloadError(
            "redirect_not_allowed",
            "HTTP response ended outside the permitted HTTPS hosts",
        )
    status = response.getcode()
    if status != 200:
        response.close()
        raise PythonArtifactDownloadError("http_status", f"upstream returned HTTP {status}")
    return response


def _pypi_artifact_url(artifact: PythonWheelArtifact, opener) -> tuple[str, int | None]:
    endpoint = (
        f"{PYPI_INDEX_URL}/pypi/{quote(artifact.name, safe='')}/"
        f"{quote(artifact.version, safe='')}/json"
    )
    request = Request(
        endpoint,
        headers={"Accept": "application/json", "User-Agent": "betterVRAMd/1"},
        method="GET",
    )
    with _open_response(opener, request, allowed_hosts=frozenset({"pypi.org"})) as response:
        payload = _read_bounded(response, MAX_PYPI_METADATA_BYTES, "metadata_too_large")
    try:
        metadata = json.loads(
            payload.decode("utf-8"),
            object_pairs_hook=_reject_duplicate_keys,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise PythonArtifactDownloadError(
            "metadata_invalid",
            "PyPI returned invalid or ambiguous JSON metadata",
        ) from exc
    if not isinstance(metadata, dict):
        raise PythonArtifactDownloadError("metadata_invalid", "PyPI metadata root must be an object")
    info = metadata.get("info")
    urls = metadata.get("urls")
    if not isinstance(info, dict) or not isinstance(urls, list):
        raise PythonArtifactDownloadError("metadata_invalid", "PyPI metadata is missing info or urls")
    if (
        not isinstance(info.get("name"), str)
        or _canonical_name(info["name"]) != artifact.name
        or info.get("version") != artifact.version
    ):
        raise PythonArtifactDownloadError(
            "metadata_identity_mismatch",
            "PyPI project/version metadata does not match the lock entry",
        )
    matches = [
        item for item in urls
        if isinstance(item, dict) and item.get("filename") == artifact.filename
    ]
    if len(matches) != 1:
        raise PythonArtifactDownloadError(
            "artifact_not_found" if not matches else "artifact_ambiguous",
            "PyPI did not provide exactly one matching artifact filename",
        )
    item = matches[0]
    if item.get("packagetype") != "bdist_wheel":
        raise PythonArtifactDownloadError(
            "artifact_kind_mismatch",
            "the exact PyPI filename is not published as a wheel",
        )
    digests = item.get("digests")
    published_digest = digests.get("sha256") if isinstance(digests, dict) else None
    if published_digest != artifact.sha256:
        raise PythonArtifactDownloadError(
            "published_digest_mismatch",
            "PyPI's published SHA-256 does not match the lock entry",
        )
    published_requires_python = item.get("requires_python")
    if not _requires_python_matches(published_requires_python):
        raise PythonArtifactDownloadError(
            "requires_python_mismatch",
            "The selected PyPI wheel does not support the configured Python runtime",
        )
    size = item.get("size")
    if size is not None and (type(size) is not int or size < 0 or size > MAX_PYTHON_WHEEL_DOWNLOAD_BYTES):
        raise PythonArtifactDownloadError("artifact_too_large", "PyPI artifact size is invalid or exceeds the download limit")
    url = _https_url(item.get("url"), host=_FILES_HOST)
    return url, size


def _reject_duplicate_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"non-standard JSON constant: {value}")


def _canonical_name(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def _validate_temporary_root(root: str | os.PathLike[str]) -> Path:
    path = Path(root)
    if path.is_symlink() or not path.is_dir():
        raise PythonArtifactDownloadError(
            "unsafe_temporary_root",
            "temporary root must be an existing real directory, not a symbolic link",
        )
    return path


def _download_to_private_temp(
    artifact: PythonWheelArtifact,
    url: str,
    expected_size: int | None,
    *,
    temporary_root: str | os.PathLike[str],
    opener,
) -> DownloadedPythonWheel:
    root = _validate_temporary_root(temporary_root)
    private_dir = Path(tempfile.mkdtemp(prefix="bvr-python-wheel-", dir=root))
    try:
        if os.name == "posix":
            os.chmod(private_dir, 0o700)
        request = Request(
            url,
            headers={"Accept": "application/octet-stream", "User-Agent": "betterVRAMd/1"},
            method="GET",
        )
        with _open_response(
            opener,
            request,
            allowed_hosts=frozenset({_FILES_HOST}),
        ) as response:
            declared = response.headers.get("Content-Length")
            if declared is not None:
                try:
                    declared_size = int(declared)
                except ValueError as exc:
                    raise PythonArtifactDownloadError("http_response_invalid", "HTTP Content-Length is invalid") from exc
                if declared_size < 0 or declared_size > MAX_PYTHON_WHEEL_DOWNLOAD_BYTES:
                    raise PythonArtifactDownloadError("artifact_too_large", "wheel download exceeds the permitted size")
                if expected_size is not None and declared_size != expected_size:
                    raise PythonArtifactDownloadError("artifact_size_mismatch", "download size differs from PyPI metadata")
            digest = hashlib.sha256()
            total = 0
            fd, raw_path = tempfile.mkstemp(prefix="artifact-", suffix=".whl", dir=private_dir)
            path = Path(raw_path)
            try:
                if os.name == "posix":
                    os.fchmod(fd, 0o600)
                with os.fdopen(fd, "wb") as output:
                    while True:
                        chunk = response.read(min(DOWNLOAD_CHUNK_BYTES, MAX_PYTHON_WHEEL_DOWNLOAD_BYTES + 1 - total))
                        if not chunk:
                            break
                        total += len(chunk)
                        if total > MAX_PYTHON_WHEEL_DOWNLOAD_BYTES:
                            raise PythonArtifactDownloadError("artifact_too_large", "wheel download exceeds the permitted size")
                        digest.update(chunk)
                        output.write(chunk)
                    output.flush()
                    os.fsync(output.fileno())
            except BaseException:
                path.unlink(missing_ok=True)
                raise
        actual_digest = digest.hexdigest()
        if expected_size is not None and total != expected_size:
            raise PythonArtifactDownloadError("artifact_size_mismatch", "download size differs from PyPI metadata")
        if actual_digest != artifact.sha256:
            raise PythonArtifactDownloadError("download_digest_mismatch", "downloaded wheel SHA-256 does not match the lock entry")
        return DownloadedPythonWheel(artifact=artifact, path=path, size=total, sha256=actual_digest)
    except BaseException as exc:
        shutil.rmtree(private_dir, ignore_errors=True)
        if isinstance(exc, PythonArtifactDownloadError):
            raise
        if isinstance(exc, (OSError, URLError, HTTPException)):
            raise PythonArtifactDownloadError(
                "network_error",
                f"wheel download was interrupted: {exc}",
            ) from exc
        raise


def acquire_python_wheel(
    artifact: PythonWheelArtifact,
    *,
    temporary_root: str | os.PathLike[str],
    opener=None,
) -> DownloadedPythonWheel:
    """Resolve and download one exact lock entry into a private temp directory.

    The caller must pass an artifact obtained from validate_python_lockfile.
    The returned file is not a cache entry and must be cleaned up by its owner.
    """
    if not isinstance(artifact, PythonWheelArtifact):
        raise PythonArtifactDownloadError(
            "invalid_lock_entry",
            "artifact must be a validated PythonWheelArtifact",
        )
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
    except (PythonLockfileError, TypeError, ValueError) as exc:
        raise PythonArtifactDownloadError(
            "invalid_lock_entry",
            "artifact does not satisfy the validated lock-file contract",
        ) from exc
    if normalized != artifact:
        raise PythonArtifactDownloadError(
            "invalid_lock_entry",
            "artifact fields are not in normalized lock-file form",
        )
    # Reject an unsafe destination before making even the metadata request.
    _validate_temporary_root(temporary_root)
    if opener is None:
        metadata_opener = build_opener(_AllowedRedirectHandler(frozenset({"pypi.org"})))
        artifact_opener = build_opener(_AllowedRedirectHandler(frozenset({_FILES_HOST})))
    else:
        metadata_opener = opener
        artifact_opener = opener
    url, expected_size = _pypi_artifact_url(artifact, metadata_opener)
    if artifact_opener is None or isinstance(artifact_opener, type):
        raise PythonArtifactDownloadError("invalid_opener", "HTTP opener is invalid")
    return _download_to_private_temp(
        artifact,
        url,
        expected_size,
        temporary_root=temporary_root,
        opener=artifact_opener,
    )


__all__ = [
    "MAX_PYPI_METADATA_BYTES",
    "MAX_PYTHON_WHEEL_DOWNLOAD_BYTES",
    "DOWNLOAD_CHUNK_BYTES",
    "PythonArtifactDownloadError",
    "DownloadedPythonWheel",
    "acquire_python_wheel",
]
