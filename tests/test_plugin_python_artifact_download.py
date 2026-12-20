from __future__ import annotations

import hashlib
import json
from pathlib import Path
from urllib.request import Request

import pytest

from vramd.plugins.python_artifact_download import (
    MAX_PYPI_METADATA_BYTES,
    MAX_PYTHON_WHEEL_DOWNLOAD_BYTES,
    PythonArtifactDownloadError,
    _AllowedRedirectHandler,
    acquire_python_wheel,
)
from vramd.plugins.python_lockfile import PythonWheelArtifact, validate_python_lockfile


FILES_URL = "https://files.pythonhosted.org/packages/example/example.whl"
WHEEL_BYTES = b"wheel bytes for a deterministic downloader test"


def artifact_for(payload: bytes = WHEEL_BYTES):
    digest = hashlib.sha256(payload).hexdigest()
    lock = {
        "lock_version": 1,
        "source": "https://pypi.org",
        "artifacts": [{
            "kind": "python-wheel",
            "name": "example-library",
            "version": "2.4.1",
            "filename": "example_library-2.4.1-py3-none-any.whl",
            "sha256": digest,
            "requires_python": ">=3.14",
            "tags": ["py3-none-any"],
        }],
    }
    return validate_python_lockfile(lock).artifacts[0]


def metadata(artifact, *, digest=None, filename=None, url=FILES_URL, size=None):
    item = {
        "filename": filename or artifact.filename,
        "packagetype": "bdist_wheel",
        "requires_python": artifact.requires_python,
        "digests": {"sha256": digest or artifact.sha256},
        "url": url,
    }
    if size is not None:
        item["size"] = size
    return json.dumps({
        "info": {"name": "Example.Library", "version": artifact.version},
        "urls": [item],
    }).encode()


class FakeResponse:
    def __init__(self, body: bytes, url: str, *, status: int = 200, headers=None, chunk_size=7):
        self.body = body
        self.url = url
        self.status = status
        self.headers = headers or {}
        self.chunk_size = chunk_size
        self.offset = 0
        self.closed = False

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        self.close()

    def read(self, size=-1):
        if self.offset >= len(self.body):
            return b""
        if size < 0:
            size = len(self.body)
        size = min(size, self.chunk_size)
        chunk = self.body[self.offset:self.offset + size]
        self.offset += len(chunk)
        return chunk

    def geturl(self):
        return self.url

    def getcode(self):
        return self.status

    def close(self):
        self.closed = True


class FakeOpener:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.requests = []

    def open(self, request: Request):
        self.requests.append(request)
        if not self.responses:
            raise AssertionError("unexpected HTTP request")
        response = self.responses.pop(0)
        if isinstance(response, BaseException):
            raise response
        return response


def responses_for(artifact, payload=WHEEL_BYTES, **metadata_options):
    metadata_response = FakeResponse(
        metadata(artifact, size=len(payload), **metadata_options),
        "https://pypi.org/pypi/example-library/2.4.1/json",
        headers={"Content-Length": str(len(metadata(artifact, size=len(payload), **metadata_options)))},
    )
    wheel_response = FakeResponse(
        payload,
        FILES_URL,
        headers={"Content-Length": str(len(payload))},
    )
    return metadata_response, wheel_response


def test_acquires_exact_pypi_wheel_into_private_temporary_directory(tmp_path: Path):
    artifact = artifact_for()
    opener = FakeOpener(*responses_for(artifact))

    downloaded = acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    try:
        assert downloaded.path.is_file()
        assert downloaded.path.read_bytes() == WHEEL_BYTES
        assert downloaded.sha256 == artifact.sha256
        assert downloaded.size == len(WHEEL_BYTES)
        assert downloaded.path.stat().st_mode & 0o777 == 0o600
        assert downloaded.path.parent.stat().st_mode & 0o777 == 0o700
        assert opener.requests[0].full_url == (
            "https://pypi.org/pypi/example-library/2.4.1/json"
        )
        assert opener.requests[1].full_url == FILES_URL
    finally:
        downloaded.cleanup()
    assert not downloaded.path.parent.exists()


def test_rejects_pypi_published_digest_mismatch_before_wheel_request(tmp_path: Path):
    artifact = artifact_for()
    metadata_response = FakeResponse(
        metadata(artifact, digest="0" * 64),
        "https://pypi.org/metadata",
    )
    opener = FakeOpener(metadata_response)

    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "published_digest_mismatch"
    assert len(opener.requests) == 1
    assert list(tmp_path.iterdir()) == []


def test_rejects_missing_or_ambiguous_exact_filename(tmp_path: Path):
    artifact = artifact_for()
    for urls, code in [
        ([], "artifact_not_found"),
        ([{
            "filename": artifact.filename,
            "packagetype": "bdist_wheel",
            "requires_python": artifact.requires_python,
            "digests": {"sha256": artifact.sha256},
            "url": FILES_URL,
        }] * 2, "artifact_ambiguous"),
    ]:
        body = json.dumps({
            "info": {"name": artifact.name, "version": artifact.version},
            "urls": urls,
        }).encode()
        opener = FakeOpener(FakeResponse(body, "https://pypi.org/metadata"))
        with pytest.raises(PythonArtifactDownloadError) as error:
            acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
        assert error.value.code == code
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("url", [
    "http://files.pythonhosted.org/packages/example.whl",
    "https://files.pythonhosted.org.evil.example/example.whl",
    "https://user@files.pythonhosted.org/example.whl",
    "https://files.pythonhosted.org:444/example.whl",
])
def test_rejects_noncanonical_artifact_urls_before_download(tmp_path: Path, url: str):
    artifact = artifact_for()
    opener = FakeOpener(FakeResponse(
        metadata(artifact, url=url),
        "https://pypi.org/metadata",
    ))
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "artifact_url_invalid"
    assert len(opener.requests) == 1


def test_rejects_final_response_outside_allowed_host(tmp_path: Path):
    artifact = artifact_for()
    metadata_response = FakeResponse(
        metadata(artifact, size=len(WHEEL_BYTES)),
        "https://pypi.org/metadata",
    )
    redirected = FakeResponse(
        WHEEL_BYTES,
        "https://attacker.example/wheel.whl",
        headers={"Content-Length": str(len(WHEEL_BYTES))},
    )
    opener = FakeOpener(metadata_response, redirected)
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "redirect_not_allowed"
    assert list(tmp_path.iterdir()) == []


def test_redirect_handler_rejects_http_and_unapproved_hosts():
    handler = _AllowedRedirectHandler(frozenset({"files.pythonhosted.org"}))
    request = Request(FILES_URL)
    for url in [
        "http://files.pythonhosted.org/wheel.whl",
        "https://evil.example/wheel.whl",
        "https://files.pythonhosted.org:444/wheel.whl",
    ]:
        with pytest.raises(PythonArtifactDownloadError) as error:
            handler.redirect_request(request, None, 302, "Found", {}, url)
        assert error.value.code == "redirect_not_allowed"


def test_rejects_download_digest_mismatch_and_removes_partial_artifact(tmp_path: Path):
    artifact = artifact_for()
    bad_bytes = b"not the locked wheel"
    opener = FakeOpener(*responses_for(artifact, payload=bad_bytes))
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "published_digest_mismatch" or error.value.code == "download_digest_mismatch"
    assert list(tmp_path.iterdir()) == []


def test_rejects_download_larger_than_bound_and_cleans_temp_directory(tmp_path: Path, monkeypatch):
    import vramd.plugins.python_artifact_download as downloader

    artifact = artifact_for()
    monkeypatch.setattr(downloader, "MAX_PYTHON_WHEEL_DOWNLOAD_BYTES", 8)
    payload = b"0123456789"
    opener = FakeOpener(*responses_for(artifact, payload=payload))
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code in {"artifact_too_large", "published_digest_mismatch"}
    assert list(tmp_path.iterdir()) == []


def test_rejects_pypi_metadata_that_is_too_large(tmp_path: Path, monkeypatch):
    import vramd.plugins.python_artifact_download as downloader

    artifact = artifact_for()
    monkeypatch.setattr(downloader, "MAX_PYPI_METADATA_BYTES", 16)
    opener = FakeOpener(FakeResponse(b" " * 17, "https://pypi.org/metadata"))
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "metadata_too_large"
    assert list(tmp_path.iterdir()) == []


def test_rejects_metadata_identity_and_json_ambiguity(tmp_path: Path):
    artifact = artifact_for()
    for body, code in [
        (b'{"info":{"name":"other","version":"2.4.1"},"urls":[]}', "metadata_identity_mismatch"),
        (b'{"info":{},"info":{},"urls":[]}', "metadata_invalid"),
        (b'{"info":{"name":"example-library","version":"2.4.1"},"urls":[NaN]}', "metadata_invalid"),
    ]:
        opener = FakeOpener(FakeResponse(body, "https://pypi.org/metadata"))
        with pytest.raises(PythonArtifactDownloadError) as error:
            acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
        assert error.value.code == code


def test_rejects_unsafe_temporary_root_and_unvalidated_entry(tmp_path: Path):
    artifact = artifact_for()
    missing = tmp_path / "missing"
    opener = FakeOpener()
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=missing, opener=opener)
    assert error.value.code == "unsafe_temporary_root"
    assert opener.requests == []

    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(object(), temporary_root=tmp_path)
    assert error.value.code == "invalid_lock_entry"


def test_rejects_pypi_metadata_size_that_exceeds_download_limit(tmp_path: Path, monkeypatch):
    import vramd.plugins.python_artifact_download as downloader

    artifact = artifact_for()
    monkeypatch.setattr(downloader, "MAX_PYTHON_WHEEL_DOWNLOAD_BYTES", 8)
    body = metadata(artifact, size=9)
    opener = FakeOpener(FakeResponse(body, "https://pypi.org/metadata"))
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "artifact_too_large"


def test_http_failure_does_not_leave_temporary_files(tmp_path: Path):
    from urllib.error import HTTPError

    artifact = artifact_for()
    opener = FakeOpener(HTTPError("https://pypi.org/metadata", 404, "missing", {}, None))
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "http_error"
    assert list(tmp_path.iterdir()) == []



def test_revalidates_constructed_artifact_records_before_network_access(tmp_path: Path):
    invalid = PythonWheelArtifact(
        name="../not-a-project",
        version="2.4.1",
        filename="example_library-2.4.1-py3-none-any.whl",
        sha256="a" * 64,
        requires_python=">=3.14",
        tags=("py3-none-any",),
    )
    opener = FakeOpener()
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(invalid, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "invalid_lock_entry"
    assert opener.requests == []


def test_interrupted_wheel_stream_is_reported_and_cleaned_up(tmp_path: Path):
    artifact = artifact_for()
    metadata_response = FakeResponse(
        metadata(artifact, size=len(WHEEL_BYTES)),
        "https://pypi.org/metadata",
    )

    class InterruptedResponse(FakeResponse):
        def read(self, size=-1):
            if self.offset:
                raise OSError("connection reset")
            chunk = self.body[:5]
            self.offset += len(chunk)
            return chunk

    interrupted = InterruptedResponse(
        WHEEL_BYTES,
        FILES_URL,
        headers={"Content-Length": str(len(WHEEL_BYTES))},
    )
    opener = FakeOpener(metadata_response, interrupted)
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "network_error"
    assert list(tmp_path.iterdir()) == []



def test_accepts_equivalent_pypi_requires_python_constraint_for_runtime(tmp_path: Path):
    artifact = artifact_for()
    body = json.dumps({
        "info": {"name": artifact.name, "version": artifact.version},
        "urls": [{
            "filename": artifact.filename,
            "packagetype": "bdist_wheel",
            "requires_python": ">=3.13",
            "digests": {"sha256": artifact.sha256},
            "url": FILES_URL,
        }],
    }).encode()
    opener = FakeOpener(
        FakeResponse(body, "https://pypi.org/metadata"),
        FakeResponse(WHEEL_BYTES, FILES_URL, headers={"Content-Length": str(len(WHEEL_BYTES))}),
    )
    downloaded = acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    try:
        assert downloaded.path.read_bytes() == WHEEL_BYTES
        assert len(opener.requests) == 2
    finally:
        downloaded.cleanup()


def test_rejects_pypi_requires_python_that_excludes_runtime(tmp_path: Path):
    artifact = artifact_for()
    body = json.dumps({
        "info": {"name": artifact.name, "version": artifact.version},
        "urls": [{
            "filename": artifact.filename,
            "packagetype": "bdist_wheel",
            "requires_python": ">=3.15",
            "digests": {"sha256": artifact.sha256},
            "url": FILES_URL,
        }],
    }).encode()
    opener = FakeOpener(FakeResponse(body, "https://pypi.org/metadata"))
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "requires_python_mismatch"
    assert len(opener.requests) == 1


def test_rejects_download_content_length_different_from_pypi_size(tmp_path: Path):
    artifact = artifact_for()
    metadata_response = FakeResponse(
        metadata(artifact, size=len(WHEEL_BYTES)),
        "https://pypi.org/metadata",
    )
    wheel_response = FakeResponse(
        WHEEL_BYTES,
        FILES_URL,
        headers={"Content-Length": str(len(WHEEL_BYTES) + 1)},
    )
    opener = FakeOpener(metadata_response, wheel_response)
    with pytest.raises(PythonArtifactDownloadError) as error:
        acquire_python_wheel(artifact, temporary_root=tmp_path, opener=opener)
    assert error.value.code == "artifact_size_mismatch"
    assert list(tmp_path.iterdir()) == []
