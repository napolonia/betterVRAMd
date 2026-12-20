from __future__ import annotations

import hashlib
import io
from pathlib import Path
import tarfile

import pytest

from vramd.plugins.service_archive_download import (
    ServiceArchiveError,
    materialize_service_archive,
)


class FakeResponse:
    def __init__(self, payload: bytes):
        self.payload = io.BytesIO(payload)
        self.headers = {"Content-Length": str(len(payload))}

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False

    def geturl(self):
        return "https://codeload.github.com/example/project/archive.tar.gz"

    def read(self, size=-1):
        return self.payload.read(size)


class FakeOpener:
    def __init__(self, payload: bytes):
        self.payload = payload

    def open(self, _request):
        return FakeResponse(self.payload)


def source_archive() -> bytes:
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        content = b"print('service')\n"
        info = tarfile.TarInfo("project-revision/service/main.py")
        info.size = len(content)
        info.mode = 0o755
        archive.addfile(info, io.BytesIO(content))
        config = b"setting = true\n"
        info = tarfile.TarInfo("project-revision/config/settings.yml")
        info.size = len(config)
        archive.addfile(info, io.BytesIO(config))
    return output.getvalue()


def test_materialize_service_archive_verifies_and_strips_source_prefix(tmp_path: Path):
    payload = source_archive()
    digest = hashlib.sha256(payload).hexdigest()
    destination = tmp_path / "services" / ".staging" / "operation--provider"
    destination.parent.mkdir(parents=True)

    result = materialize_service_archive(
        "https://codeload.github.com/example/project/archive.tar.gz",
        digest,
        "project-revision",
        destination,
        opener=FakeOpener(payload),
    )

    assert result.path == destination
    assert result.sha256 == digest
    assert result.source_bytes == len(payload)
    assert (destination / "service" / "main.py").read_bytes() == b"print('service')\n"
    assert (destination / "config" / "settings.yml").read_text() == "setting = true\n"
    assert (destination / "service" / "main.py").stat().st_mode & 0o111


def test_materialize_service_archive_rejects_digest_mismatch_without_destination(tmp_path: Path):
    payload = source_archive()
    parent = tmp_path / "services"
    parent.mkdir()
    destination = parent / "provider"

    with pytest.raises(ServiceArchiveError, match="archive_digest_mismatch"):
        materialize_service_archive(
            "https://codeload.github.com/example/project/archive.tar.gz",
            "a" * 64,
            "project-revision",
            destination,
            opener=FakeOpener(payload),
        )

    assert not destination.exists()


def test_materialize_service_archive_rejects_existing_destination(tmp_path: Path):
    payload = source_archive()
    destination = tmp_path / "provider"
    destination.mkdir()
    marker = destination / "keep.txt"
    marker.write_text("keep")

    with pytest.raises(ServiceArchiveError, match="archive_destination_exists"):
        materialize_service_archive(
            "https://codeload.github.com/example/project/archive.tar.gz",
            hashlib.sha256(payload).hexdigest(),
            "project-revision",
            destination,
            opener=FakeOpener(payload),
        )

    assert marker.read_text() == "keep"


@pytest.mark.parametrize("member_name", [
    "project-revision/../outside.txt",
    "/project-revision/outside.txt",
    "project-revision\\outside.txt",
])
def test_materialize_service_archive_rejects_unsafe_archive_paths(tmp_path: Path, member_name: str):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        payload = b"bad"
        info = tarfile.TarInfo(member_name)
        info.size = len(payload)
        archive.addfile(info, io.BytesIO(payload))
    data = output.getvalue()
    parent = tmp_path / "services"
    parent.mkdir()
    destination = parent / "provider"

    with pytest.raises(ServiceArchiveError):
        materialize_service_archive(
            "https://codeload.github.com/example/project/archive.tar.gz",
            hashlib.sha256(data).hexdigest(),
            "project-revision",
            destination,
            opener=FakeOpener(data),
        )

    assert not destination.exists()


def test_materialize_service_archive_preserves_safe_relative_symlinks(tmp_path: Path):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        content = b"configuration"
        info = tarfile.TarInfo("project-revision/config/target.txt")
        info.size = len(content)
        archive.addfile(info, io.BytesIO(content))
        link = tarfile.TarInfo("project-revision/config/current.txt")
        link.type = tarfile.SYMTYPE
        link.linkname = "target.txt"
        archive.addfile(link)
    data = output.getvalue()
    parent = tmp_path / "services"
    parent.mkdir()
    destination = parent / "provider"

    materialize_service_archive(
        "https://codeload.github.com/example/project/archive.tar.gz",
        hashlib.sha256(data).hexdigest(),
        "project-revision",
        destination,
        opener=FakeOpener(data),
    )

    link_path = destination / "config" / "current.txt"
    assert link_path.is_symlink()
    assert link_path.read_text() == "configuration"


@pytest.mark.parametrize("linkname", ["../../outside", "/etc/passwd", ""])
def test_materialize_service_archive_rejects_escaping_symlink_targets(
    tmp_path: Path, linkname: str
):
    output = io.BytesIO()
    with tarfile.open(fileobj=output, mode="w:gz") as archive:
        link = tarfile.TarInfo("project-revision/config/link")
        link.type = tarfile.SYMTYPE
        link.linkname = linkname
        archive.addfile(link)
    data = output.getvalue()
    parent = tmp_path / "services"
    parent.mkdir()
    destination = parent / "provider"

    with pytest.raises(ServiceArchiveError, match="archive_symlink_target_invalid"):
        materialize_service_archive(
            "https://codeload.github.com/example/project/archive.tar.gz",
            hashlib.sha256(data).hexdigest(),
            "project-revision",
            destination,
            opener=FakeOpener(data),
        )

    assert not destination.exists()
