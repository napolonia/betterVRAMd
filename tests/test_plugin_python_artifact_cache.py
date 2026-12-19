from __future__ import annotations

import hashlib
import os
from pathlib import Path
import threading

import pytest

from vramd.plugins.python_artifact_cache import (
    PythonArtifactCache,
    PythonArtifactCacheError,
    default_python_artifact_cache_root,
)
from vramd.plugins.python_artifact_download import DownloadedPythonWheel
from vramd.plugins.python_lockfile import validate_python_lockfile


PAYLOAD = b"verified wheel bytes for cache tests"


def make_artifact(payload: bytes = PAYLOAD):
    return validate_python_lockfile({
        "lock_version": 1,
        "source": "https://pypi.org",
        "artifacts": [{
            "kind": "python-wheel",
            "name": "example-library",
            "version": "2.4.1",
            "filename": "example_library-2.4.1-py3-none-any.whl",
            "sha256": hashlib.sha256(payload).hexdigest(),
            "requires_python": ">=3.14",
            "tags": ["py3-none-any"],
        }],
    }).artifacts[0]


class FakeAcquirer:
    def __init__(self, payload: bytes = PAYLOAD):
        self.payload = payload
        self.calls = 0

    def __call__(self, artifact, *, temporary_root):
        self.calls += 1
        root = Path(temporary_root)
        private = root / f"download-{self.calls}"
        private.mkdir(mode=0o700)
        path = private / artifact.filename
        path.write_bytes(self.payload)
        if os.name == "posix":
            os.chmod(path, 0o600)
        return DownloadedPythonWheel(
            artifact=artifact,
            path=path,
            size=len(self.payload),
            sha256=hashlib.sha256(self.payload).hexdigest(),
        )


def test_default_cache_root_is_separate_from_plugin_registry(monkeypatch, tmp_path: Path):
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path / "cache-home"))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config-home"))
    root = default_python_artifact_cache_root()
    assert root == tmp_path / "cache-home" / "bettervramd" / "python-artifacts"
    assert root != (tmp_path / "config-home" / "bettervramd" / "installed_plugins.json").parent


def test_cache_publishes_private_content_addressed_wheel_and_reuses_verified_hit(tmp_path: Path):
    artifact = make_artifact()
    acquirer = FakeAcquirer()
    cache = PythonArtifactCache(tmp_path / "manager-cache", acquirer=acquirer)

    first = cache.get_or_acquire(artifact)
    assert first.path == (
        tmp_path / "manager-cache" / "sha256" / artifact.sha256[:2] / f"{artifact.sha256}.whl"
    )
    assert first.path.read_bytes() == PAYLOAD
    assert first.sha256 == artifact.sha256
    assert first.size == len(PAYLOAD)
    assert acquirer.calls == 1
    assert first.path.stat().st_mode & 0o777 == 0o600
    assert first.path.parent.stat().st_mode & 0o777 == 0o700
    assert cache.root.stat().st_mode & 0o777 == 0o700

    second = cache.get_or_acquire(artifact)
    assert second.path == first.path
    assert acquirer.calls == 1


def test_cache_hit_is_rehashed_and_corrupt_entry_is_reacquired(tmp_path: Path):
    artifact = make_artifact()
    acquirer = FakeAcquirer()
    cache = PythonArtifactCache(tmp_path / "cache", acquirer=acquirer)

    first = cache.get_or_acquire(artifact)
    first.path.write_bytes(b"corrupted cache content")

    repaired = cache.get_or_acquire(artifact)
    assert repaired.path.read_bytes() == PAYLOAD
    assert repaired.sha256 == artifact.sha256
    assert acquirer.calls == 2


def test_unverified_download_is_never_published_and_temp_files_are_cleaned(tmp_path: Path):
    artifact = make_artifact()
    acquirer = FakeAcquirer(payload=b"not the pinned bytes")
    cache = PythonArtifactCache(tmp_path / "cache", acquirer=acquirer)

    with pytest.raises(PythonArtifactCacheError) as error:
        cache.get_or_acquire(artifact)
    assert error.value.code == "download_digest_mismatch"
    assert not cache.path_for(artifact).exists()
    assert list((cache.root / ".staging").iterdir()) == []


def test_cache_refuses_symlink_root_and_symlink_entry(tmp_path: Path):
    artifact = make_artifact()
    real_root = tmp_path / "real-cache"
    real_root.mkdir()
    symlink_root = tmp_path / "cache-link"
    try:
        symlink_root.symlink_to(real_root, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable")
    cache = PythonArtifactCache(symlink_root, acquirer=FakeAcquirer())
    with pytest.raises(PythonArtifactCacheError) as error:
        cache.get_or_acquire(artifact)
    assert error.value.code == "unsafe_cache_path"

    normal_cache = PythonArtifactCache(tmp_path / "normal-cache", acquirer=FakeAcquirer())
    target = normal_cache.path_for(artifact)
    target.parent.mkdir(parents=True)
    outside = tmp_path / "outside.whl"
    outside.write_bytes(PAYLOAD)
    try:
        target.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("file symlinks are unavailable")
    with pytest.raises(PythonArtifactCacheError) as error:
        normal_cache.get_or_acquire(artifact)
    assert error.value.code == "unsafe_cache_file"
    assert outside.read_bytes() == PAYLOAD


def test_cache_clear_is_explicit_and_does_not_depend_on_provider_removal(tmp_path: Path):
    artifact = make_artifact()
    cache = PythonArtifactCache(tmp_path / "cache", acquirer=FakeAcquirer())
    cached = cache.get_or_acquire(artifact)
    assert cached.path.exists()

    assert cache.clear() == 1
    assert not cached.path.exists()
    assert cache.clear() == 0


def test_concurrent_publication_of_same_digest_returns_one_valid_cache_entry(tmp_path: Path):
    artifact = make_artifact()
    barrier = threading.Barrier(2)
    calls = []
    calls_lock = threading.Lock()

    class RacingAcquirer(FakeAcquirer):
        def __call__(self, requested, *, temporary_root):
            result = super().__call__(requested, temporary_root=temporary_root)
            with calls_lock:
                calls.append(result)
            barrier.wait()
            return result

    acquirer = RacingAcquirer()
    caches = [
        PythonArtifactCache(tmp_path / "shared-cache", acquirer=acquirer),
        PythonArtifactCache(tmp_path / "shared-cache", acquirer=acquirer),
    ]
    results = []
    failures = []

    def run(cache):
        try:
            results.append(cache.get_or_acquire(artifact))
        except BaseException as exc:
            failures.append(exc)

    threads = [threading.Thread(target=run, args=(cache,)) for cache in caches]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert not failures
    assert all(not thread.is_alive() for thread in threads)
    assert len(results) == 2
    assert results[0].path == results[1].path
    assert results[0].path.read_bytes() == PAYLOAD
    assert hashlib.sha256(results[0].path.read_bytes()).hexdigest() == artifact.sha256
    assert acquirer.calls == 2


def test_cache_rejects_non_lock_artifact_objects(tmp_path: Path):
    cache = PythonArtifactCache(tmp_path / "cache", acquirer=FakeAcquirer())
    with pytest.raises(PythonArtifactCacheError) as error:
        cache.get_or_acquire(object())
    assert error.value.code == "invalid_artifact"



def test_failed_atomic_publication_removes_staged_cache_file(tmp_path: Path, monkeypatch):
    import vramd.plugins.python_artifact_cache as cache_module

    artifact = make_artifact()
    cache = PythonArtifactCache(tmp_path / "cache", acquirer=FakeAcquirer())

    def fail_replace(_source, _target):
        raise OSError("simulated atomic replace failure")

    monkeypatch.setattr(cache_module.os, "replace", fail_replace)
    with pytest.raises(PythonArtifactCacheError) as error:
        cache.get_or_acquire(artifact)
    assert error.value.code == "cache_publish_failed"
    shard = cache.path_for(artifact).parent
    assert list(shard.iterdir()) == []
    assert not cache.path_for(artifact).exists()
