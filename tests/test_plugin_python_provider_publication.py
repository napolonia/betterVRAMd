from __future__ import annotations

import json
import os
from dataclasses import replace
from pathlib import Path
import sys

import pytest

from vramd.plugins.python_lockfile import validate_python_lockfile
from vramd.plugins.python_provider_environment import (
    PublishedPythonEnvironment,
    PythonProviderEnvironmentError,
    PythonProviderEnvironmentManager,
    StagedPythonEnvironment,
)


def empty_lockfile():
    return validate_python_lockfile({
        "lock_version": 1,
        "source": "https://pypi.org",
        "artifacts": [],
    })


def make_staged(tmp_path: Path):
    root = tmp_path / "provider-root"
    staging_root = root / ".staging"
    stage = staging_root / "operation_001--provider_001"
    purelib = stage / "lib" / "python3.14" / "site-packages"
    platlib = stage / "lib" / "python3.14" / "site-packages-plat"
    (stage / "bin").mkdir(parents=True)
    purelib.mkdir(parents=True)
    platlib.mkdir(parents=True)
    python = stage / "bin" / "python"
    python.write_bytes(b"test interpreter placeholder")
    python.chmod(0o700)
    manager = PythonProviderEnvironmentManager(root, interpreter=sys.executable)
    (root / "providers" / "provider-a").mkdir(parents=True)
    staged = StagedPythonEnvironment(
        provider_installation_id="provider_001",
        operation_id="operation_001",
        location_id="provider-a/runtime",
        path=stage,
        python_executable=python,
        purelib=purelib,
        platlib=platlib,
        lockfile=empty_lockfile(),
    )
    return manager, staged


def test_publish_writes_bounded_ownership_marker_and_moves_environment_atomically(tmp_path: Path):
    manager, staged = make_staged(tmp_path)
    published = manager.publish(staged, provider_version="1.2.3")

    assert isinstance(published, PublishedPythonEnvironment)
    assert published.path == manager.environment_path_for(staged.location_id)
    assert published.path.is_dir()
    assert not staged.path.exists()
    marker = json.loads((published.path / ".bvr-provider-environment.json").read_text())
    assert marker == {
        "schema": 1,
        "provider_installation_id": "provider_001",
        "operation_id": "operation_001",
        "location_id": "provider-a/runtime",
        "provider_version": "1.2.3",
        "lock_digest": published.lock_digest,
    }
    assert len(published.lock_digest) == 64


def test_publish_refuses_existing_target_without_replacing_it(tmp_path: Path):
    manager, staged = make_staged(tmp_path)
    target = manager.environment_path_for(staged.location_id)
    target.mkdir()
    sentinel = target / "keep.txt"
    sentinel.write_text("unrelated")
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.publish(staged, provider_version="1.2.3")
    assert error.value.code == "target_exists"
    assert sentinel.read_text() == "unrelated"
    assert staged.path.is_dir()


def test_rollback_published_requires_matching_marker_and_is_idempotent(tmp_path: Path):
    manager, staged = make_staged(tmp_path)
    published = manager.publish(staged, provider_version="1.2.3")
    mismatched = replace(published, provider_version="9.9.9")
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.rollback_published(mismatched)
    assert error.value.code == "ownership_mismatch"
    assert published.path.is_dir()
    assert manager.rollback_published(published) is True
    assert manager.rollback_published(published) is False


def test_rollback_published_rejects_symlink_substitution(tmp_path: Path):
    manager, staged = make_staged(tmp_path)
    published = manager.publish(staged, provider_version="1.2.3")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("keep")
    published.path.rename(tmp_path / "moved")
    try:
        published.path.symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable")
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.rollback_published(published)
    assert error.value.code == "unsafe_directory"
    assert (outside / "keep.txt").read_text() == "keep"


def test_rollback_published_rejects_unexpected_internal_symlink(tmp_path: Path):
    manager, staged = make_staged(tmp_path)
    published = manager.publish(staged, provider_version="1.2.3")
    link = published.path / "unexpected-link"
    link.symlink_to(tmp_path, target_is_directory=True)
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.rollback_published(published)
    assert error.value.code == "unsafe_environment_tree"
    assert published.path.is_dir()


def test_rollback_staged_removes_only_the_identity_derived_stage(tmp_path: Path):
    manager, staged = make_staged(tmp_path)
    unrelated = manager.root / ".staging" / "unrelated"
    unrelated.mkdir()
    assert manager.rollback_staged(staged) is True
    assert not staged.path.exists()
    assert unrelated.is_dir()
    assert manager.rollback_staged(staged) is False


def test_marker_tampering_blocks_rollback(tmp_path: Path):
    manager, staged = make_staged(tmp_path)
    published = manager.publish(staged, provider_version="1.2.3")
    marker = published.path / ".bvr-provider-environment.json"
    payload = json.loads(marker.read_text())
    payload["operation_id"] = "operation_other"
    marker.write_text(json.dumps(payload))
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.rollback_published(published)
    assert error.value.code == "ownership_mismatch"
    assert published.path.is_dir()


def test_publish_rename_failure_keeps_target_absent_and_stage_available(tmp_path: Path, monkeypatch):
    import vramd.plugins.python_provider_environment as environment_module

    manager, staged = make_staged(tmp_path)

    def fail_rename(_source, _target):
        raise PythonProviderEnvironmentError("publish_failed", "simulated rename failure")

    monkeypatch.setattr(environment_module, "_rename_directory_noreplace", fail_rename)
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.publish(staged, provider_version="1.2.3")
    assert error.value.code == "publish_failed"
    assert not manager.environment_path_for(staged.location_id).exists()
    assert staged.path.is_dir()
    assert manager.rollback_staged(staged) is True



@pytest.mark.skipif(
    os.name != "posix" or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 14),
    reason="provider environments currently target Linux CPython 3.14",
)
def test_resolve_published_verifies_provider_record_and_returns_trusted_paths(tmp_path: Path):
    manager = PythonProviderEnvironmentManager(tmp_path / "provider-root", interpreter=sys.executable)
    staged = manager.stage(
        provider_installation_id="provider_001",
        operation_id="operation_001",
        location_id="provider-a/runtime",
        lockfile=empty_lockfile(),
    )
    manager.publish(staged, provider_version="1.2.3")
    provider = {
        "installation_id": "provider_001",
        "provider_id": "com.example.python",
        "provider_version": "1.2.3",
        "kind": "python-runtime",
        "scope": "provider-isolated",
        "provisioning": {"strategy": "python-wheel-set", "lockfile": "runtime.lock.json"},
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "location_id": "provider-a/runtime",
    }
    marker_before = (manager.environment_path_for("provider-a/runtime") / ".bvr-provider-environment.json").read_bytes()

    resolved = manager.resolve_published(provider)

    assert resolved.provider_installation_id == "provider_001"
    assert resolved.provider_version == "1.2.3"
    assert resolved.location_id == "provider-a/runtime"
    assert resolved.operation_id == "operation_001"
    assert len(resolved.lock_digest) == 64
    assert resolved.path == manager.environment_path_for("provider-a/runtime")
    assert resolved.python_executable.is_symlink()
    assert resolved.python_executable.resolve() == manager.interpreter
    assert resolved.purelib.is_relative_to(resolved.path)
    assert resolved.platlib.is_relative_to(resolved.path)
    assert (resolved.path / ".bvr-provider-environment.json").read_bytes() == marker_before


@pytest.mark.skipif(
    os.name != "posix" or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 14),
    reason="provider environments currently target Linux CPython 3.14",
)
def test_resolve_published_rejects_marker_mismatch_without_mutation(tmp_path: Path):
    manager = PythonProviderEnvironmentManager(tmp_path / "provider-root", interpreter=sys.executable)
    staged = manager.stage(
        provider_installation_id="provider_001",
        operation_id="operation_001",
        location_id="provider-a/runtime",
        lockfile=empty_lockfile(),
    )
    published = manager.publish(staged, provider_version="1.2.3")
    provider = {
        "installation_id": "provider_001",
        "provider_id": "com.example.python",
        "provider_version": "1.2.3",
        "kind": "python-runtime",
        "scope": "provider-isolated",
        "provisioning": {"strategy": "python-wheel-set", "lockfile": "runtime.lock.json"},
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "location_id": "provider-a/runtime",
    }
    marker_path = published.path / ".bvr-provider-environment.json"
    marker = json.loads(marker_path.read_text())
    marker["provider_version"] = "9.9.9"
    marker_path.write_text(json.dumps(marker))
    tampered = marker_path.read_bytes()

    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.resolve_published(provider)

    assert error.value.code == "ownership_mismatch"
    assert marker_path.read_bytes() == tampered
    assert published.path.is_dir()


@pytest.mark.skipif(
    os.name != "posix" or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 14),
    reason="provider environments currently target Linux CPython 3.14",
)
def test_resolve_published_rejects_replaced_interpreter_without_executing_it(tmp_path: Path):
    manager = PythonProviderEnvironmentManager(tmp_path / "provider-root", interpreter=sys.executable)
    staged = manager.stage(
        provider_installation_id="provider_001",
        operation_id="operation_001",
        location_id="provider-a/runtime",
        lockfile=empty_lockfile(),
    )
    published = manager.publish(staged, provider_version="1.2.3")
    provider = {
        "installation_id": "provider_001",
        "provider_id": "com.example.python",
        "provider_version": "1.2.3",
        "kind": "python-runtime",
        "scope": "provider-isolated",
        "provisioning": {"strategy": "python-wheel-set", "lockfile": "runtime.lock.json"},
        "verification_status": "verified",
        "lifecycle_state": "installed",
        "location_id": "provider-a/runtime",
    }
    executable = published.path / "bin" / "python"
    executable.unlink()
    sentinel = tmp_path / "executed"
    executable.write_text(f"#!/bin/sh\ntouch {sentinel}\n")
    executable.chmod(0o700)

    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.resolve_published(provider)

    assert error.value.code == "untrusted_environment_interpreter"
    assert not sentinel.exists()


def test_rollback_rejects_symlinked_provider_parent(tmp_path: Path):
    manager, staged = make_staged(tmp_path)
    published = manager.publish(staged, provider_version="1.2.3")
    parent = published.path.parent
    moved = tmp_path / "moved-provider-parent"
    parent.rename(moved)
    try:
        parent.symlink_to(moved, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("directory symlinks are unavailable")
    with pytest.raises(PythonProviderEnvironmentError) as error:
        manager.rollback_published(published)
    assert error.value.code == "unsafe_directory"
    assert (moved / published.path.name).is_dir()
