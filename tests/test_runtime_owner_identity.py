from __future__ import annotations

import json
import os
from pathlib import Path
import stat

import pytest

from vramd.plugins.runtime_owner_identity import (
    RuntimeOwnerIdentityError,
    RuntimeOwnerPaths,
    build_owner_identity,
    create_owner_capability,
    current_process_identity,
    ensure_private_runtime_directory,
    read_owner_capability,
    read_owner_identity,
    validate_owner_identity,
    verify_owner_capability,
    write_owner_identity,
)


def _paths(tmp_path: Path) -> RuntimeOwnerPaths:
    return RuntimeOwnerPaths.for_state_path(tmp_path / "installation_manager.json")


def test_runtime_owner_directory_is_private_and_bound_to_state_root(tmp_path):
    paths = _paths(tmp_path)

    assert ensure_private_runtime_directory(paths) == paths.directory
    assert paths.directory.is_dir()
    if os.name == "posix":
        assert stat.S_IMODE(paths.directory.stat().st_mode) == 0o700
        assert paths.directory.stat().st_uid == os.geteuid()


def test_runtime_owner_rejects_symlink_directory(tmp_path):
    paths = _paths(tmp_path)
    target = tmp_path / "other"
    target.mkdir()
    paths.directory.symlink_to(target, target_is_directory=True)

    with pytest.raises(RuntimeOwnerIdentityError, match="real directory"):
        ensure_private_runtime_directory(paths)


def test_runtime_owner_capability_is_private_and_never_overwritten(tmp_path):
    paths = _paths(tmp_path)

    capability = create_owner_capability(paths)

    assert len(capability) == 32
    assert read_owner_capability(paths) == capability
    assert verify_owner_capability(paths, capability)
    assert not verify_owner_capability(paths, b"wrong")
    with pytest.raises(RuntimeOwnerIdentityError, match="already exists"):
        create_owner_capability(paths)
    if os.name == "posix":
        assert stat.S_IMODE(paths.capability_file.stat().st_mode) == 0o600


def test_runtime_owner_rejects_symlink_capability(tmp_path):
    paths = _paths(tmp_path)
    ensure_private_runtime_directory(paths)
    target = tmp_path / "capability"
    target.write_bytes(b"x" * 32)
    paths.capability_file.symlink_to(target)

    with pytest.raises(RuntimeOwnerIdentityError, match="regular file"):
        read_owner_capability(paths)


def test_runtime_owner_identity_round_trips_and_binds_process_start(tmp_path):
    paths = _paths(tmp_path)
    identity = build_owner_identity(
        endpoint={"transport": "unix", "address": str(tmp_path / "owner.sock")}
    )

    assert identity["pid"] == os.getpid()
    assert identity["process_identity"] == current_process_identity()
    write_owner_identity(paths, identity)

    assert read_owner_identity(paths) == identity


def test_runtime_owner_rejects_malformed_identity(tmp_path):
    paths = _paths(tmp_path)
    ensure_private_runtime_directory(paths)
    paths.identity_file.write_text(json.dumps({"pid": os.getpid()}), encoding="utf-8")
    if os.name == "posix":
        paths.identity_file.chmod(0o600)

    with pytest.raises(RuntimeOwnerIdentityError, match="malformed"):
        read_owner_identity(paths)


def test_runtime_owner_identity_requires_exact_endpoint_schema():
    identity = build_owner_identity(
        endpoint={"transport": "unix", "address": "/tmp/owner.sock"}
    )
    with pytest.raises(RuntimeOwnerIdentityError, match="endpoint"):
        validate_owner_identity({**identity, "endpoint": {"transport": "unix", "address": "/tmp/owner.sock", "extra": True}})


def test_runtime_owner_rejects_world_readable_identity_file(tmp_path):
    if os.name != "posix":
        pytest.skip("POSIX permission check")
    paths = _paths(tmp_path)
    write_owner_identity(
        paths,
        build_owner_identity(endpoint={"transport": "unix", "address": "/tmp/owner.sock"}),
    )
    paths.identity_file.chmod(0o644)

    with pytest.raises(RuntimeOwnerIdentityError, match="not private"):
        read_owner_identity(paths)
