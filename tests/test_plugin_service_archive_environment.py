from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from vramd.plugins import service_archive_environment as environment
from vramd.plugins.service_archive_download import MaterializedServiceArchive


def _fake_materialize(url, digest, prefix, destination, *, on_destination_created):
    destination.mkdir(parents=True)
    info = destination.lstat()
    identity = (info.st_dev, info.st_ino, info.st_mode & 0o170000)
    on_destination_created(destination, identity)
    return MaterializedServiceArchive(destination, digest, 1)


def _archive_with_file(content: str):
    return {
        "url": "https://example.com/source.tar.gz",
        "sha256": "a" * 64,
        "revision": "abcdef1234567",
        "strip_prefix": "source",
        "generated_files": [{
            "path": "searx/version_frozen.py",
            "content": content,
            "sha256": hashlib.sha256(content.encode("utf-8")).hexdigest(),
        }],
    }


def test_stage_materializes_hash_pinned_generated_source_file(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(environment, "materialize_service_archive", _fake_materialize)
    content = 'VERSION_STRING = "1.2.3"\\n'
    manager = environment.ServiceArchiveEnvironmentManager(tmp_path / "sources")

    staged = manager.stage(
        provider_installation_id="prv_12345678901234567890",
        provider_id="org.example.service",
        provider_version="1.0.0",
        operation_id="op_12345678901234567890",
        location_id="providers/example",
        archive=_archive_with_file(content),
    )

    assert (staged.archive.path / "searx" / "version_frozen.py").read_text() == content


def test_stage_rejects_generated_source_file_digest_mismatch(monkeypatch, tmp_path: Path):
    monkeypatch.setattr(environment, "materialize_service_archive", _fake_materialize)
    archive = _archive_with_file('VERSION_STRING = "1.2.3"\\n')
    archive["generated_files"][0]["sha256"] = "0" * 64
    manager = environment.ServiceArchiveEnvironmentManager(tmp_path / "sources")

    with pytest.raises(environment.ServiceArchiveEnvironmentError, match="generated_file_digest_mismatch"):
        manager.stage(
            provider_installation_id="prv_12345678901234567890",
            provider_id="org.example.service",
            provider_version="1.0.0",
            operation_id="op_12345678901234567890",
            location_id="providers/example",
            archive=archive,
        )


def test_stage_does_not_overwrite_archive_source_file(monkeypatch, tmp_path: Path):
    def materialize_with_existing(url, digest, prefix, destination, *, on_destination_created):
        destination.mkdir(parents=True)
        (destination / "version.py").write_text("archive source")
        info = destination.lstat()
        on_destination_created(destination, (info.st_dev, info.st_ino, info.st_mode & 0o170000))
        return MaterializedServiceArchive(destination, digest, 1)

    monkeypatch.setattr(environment, "materialize_service_archive", materialize_with_existing)
    archive = _archive_with_file("generated")
    archive["generated_files"][0]["path"] = "version.py"
    manager = environment.ServiceArchiveEnvironmentManager(tmp_path / "sources")

    with pytest.raises(environment.ServiceArchiveEnvironmentError, match="generated_file_conflict"):
        manager.stage(
            provider_installation_id="prv_12345678901234567890",
            provider_id="org.example.service",
            provider_version="1.0.0",
            operation_id="op_12345678901234567890",
            location_id="providers/example",
            archive=archive,
        )
