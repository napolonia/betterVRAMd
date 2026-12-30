from __future__ import annotations

import os
from pathlib import Path

import pytest

from vramd.plugins.runtime_owner_identity import RuntimeOwnerPaths, ensure_private_runtime_directory
from vramd.plugins.runtime_owner_lock import (
    RuntimeOwnerAlreadyRunning,
    RuntimeOwnerLockError,
    acquire_runtime_owner_lock,
)


def _paths(tmp_path: Path) -> RuntimeOwnerPaths:
    return RuntimeOwnerPaths.for_state_path(tmp_path / "installation_manager.json")


def test_runtime_owner_lock_is_exclusive_and_released(tmp_path):
    paths = _paths(tmp_path)

    first = acquire_runtime_owner_lock(paths)
    assert first.held
    assert first.path == paths.directory / "owner.lock"
    with pytest.raises(RuntimeOwnerAlreadyRunning):
        acquire_runtime_owner_lock(paths)

    first.release()
    assert not first.held
    first.release()  # idempotent release
    second = acquire_runtime_owner_lock(paths)
    assert second.held
    second.release()


def test_runtime_owner_lock_context_manager_releases_on_exception(tmp_path):
    paths = _paths(tmp_path)

    with pytest.raises(RuntimeError, match="sentinel"):
        with acquire_runtime_owner_lock(paths):
            raise RuntimeError("sentinel")

    lock = acquire_runtime_owner_lock(paths)
    lock.release()


def test_runtime_owner_lock_rejects_symlink_target(tmp_path):
    paths = _paths(tmp_path)
    ensure_private_runtime_directory(paths)
    target = tmp_path / "lock-target"
    target.write_bytes(b"")
    (paths.directory / "owner.lock").symlink_to(target)

    with pytest.raises(RuntimeOwnerLockError, match="regular file"):
        acquire_runtime_owner_lock(paths)


def test_runtime_owner_lock_file_persists_after_release(tmp_path):
    paths = _paths(tmp_path)

    lock = acquire_runtime_owner_lock(paths)
    lock.release()

    assert (paths.directory / "owner.lock").is_file()
    # File existence alone does not mean that an owner is active.
    next_lock = acquire_runtime_owner_lock(paths)
    next_lock.release()


@pytest.mark.skipif(os.name != "posix", reason="POSIX mode assertion")
def test_runtime_owner_lock_file_is_private(tmp_path):
    import stat

    paths = _paths(tmp_path)
    lock = acquire_runtime_owner_lock(paths)
    try:
        assert stat.S_IMODE((paths.directory / "owner.lock").stat().st_mode) == 0o600
        assert (paths.directory / "owner.lock").stat().st_uid == os.geteuid()
    finally:
        lock.release()
