from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys

import pytest

from vramd.plugins.landlock import (
    LandlockError,
    _FS_BASE,
    _FS_REFER,
    _FS_TRUNCATE,
    _FS_IOCTL_DEV,
    _handled_rights,
    apply_landlock_policy,
    query_landlock_abi,
    _syscall_number,
)
from vramd.plugins.sandbox_policy import FilesystemAccess, FilesystemGrant, SandboxPolicy



def test_landlock_operations_use_distinct_syscall_numbers():
    assert _syscall_number("create_ruleset") == 444
    assert _syscall_number("add_rule") == 445
    assert _syscall_number("restrict_self") == 446
    with pytest.raises(ValueError, match="Unknown Landlock operation"):
        _syscall_number("unknown")


def test_handled_rights_follow_landlock_abi_versions():
    assert _handled_rights(1) == _FS_BASE
    assert _handled_rights(2) == _FS_BASE | _FS_REFER
    assert _handled_rights(3) == _FS_BASE | _FS_REFER | _FS_TRUNCATE
    assert _handled_rights(4) == _FS_BASE | _FS_REFER | _FS_TRUNCATE
    assert _handled_rights(5) == _FS_BASE | _FS_REFER | _FS_TRUNCATE | _FS_IOCTL_DEV


@pytest.mark.parametrize("abi", [0, -1, True, "7"])
def test_handled_rights_reject_invalid_abi(abi):
    with pytest.raises(LandlockError):
        _handled_rights(abi)


def test_query_landlock_abi_reports_supported_kernel():
    if not sys.platform.startswith("linux"):
        pytest.skip("Landlock is Linux-only")
    try:
        abi = query_landlock_abi()
    except LandlockError:
        pytest.skip("Landlock is unavailable on this kernel")
    assert abi >= 1


def test_landlock_rejects_non_policy_input():
    with pytest.raises(TypeError, match="SandboxPolicy"):
        apply_landlock_policy(object())


def test_landlock_requires_single_threaded_bootstrap(monkeypatch):
    import vramd.plugins.landlock as landlock

    monkeypatch.setattr(landlock, "_ensure_single_threaded", lambda: (_ for _ in ()).throw(
        LandlockError("multithreaded_bootstrap", "must be single threaded")
    ))
    with pytest.raises(LandlockError, match="single threaded"):
        apply_landlock_policy(SandboxPolicy())


def _run_isolated(code: str, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code, *args],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        timeout=10,
        check=False,
        close_fds=True,
    )


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Landlock is Linux-only")
def test_landlock_read_only_grant_allows_reads_and_denies_writes_and_unlisted_paths(tmp_path):
    try:
        abi = query_landlock_abi()
    except LandlockError:
        pytest.skip("Landlock is unavailable on this kernel")
    allowed = tmp_path / "allowed"
    denied = tmp_path / "denied"
    allowed.mkdir()
    denied.mkdir()
    (allowed / "read.txt").write_text("allowed")
    (denied / "read.txt").write_text("denied")

    code = """
import sys
from vramd.plugins.landlock import apply_landlock_policy
from vramd.plugins.sandbox_policy import FilesystemAccess, FilesystemGrant, SandboxPolicy
allowed, denied = sys.argv[1:]
apply_landlock_policy(SandboxPolicy(filesystem=(FilesystemGrant(allowed, FilesystemAccess.READ_ONLY),)))
assert open(allowed + '/read.txt').read() == 'allowed'
for path in (denied + '/read.txt',):
    try:
        open(path).read()
    except PermissionError:
        pass
    else:
        raise AssertionError('unlisted path was readable')
try:
    open(allowed + '/new.txt', 'w').write('blocked')
except PermissionError:
    pass
else:
    raise AssertionError('write was allowed beneath read-only grant')
print('enforced')
"""
    result = _run_isolated(code, str(allowed), str(denied))
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "enforced"
    assert not (allowed / "new.txt").exists()


@pytest.mark.skipif(not sys.platform.startswith("linux"), reason="Landlock is Linux-only")
def test_landlock_read_write_grant_is_scoped_to_its_path(tmp_path):
    try:
        query_landlock_abi()
    except LandlockError:
        pytest.skip("Landlock is unavailable on this kernel")
    allowed = tmp_path / "workspace"
    denied = tmp_path / "outside"
    allowed.mkdir()
    denied.mkdir()

    code = """
import sys
from vramd.plugins.landlock import apply_landlock_policy
from vramd.plugins.sandbox_policy import FilesystemAccess, FilesystemGrant, SandboxPolicy
allowed, denied = sys.argv[1:]
apply_landlock_policy(SandboxPolicy(filesystem=(FilesystemGrant(allowed, FilesystemAccess.READ_WRITE),)))
open(allowed + '/created.txt', 'w').write('allowed')
try:
    open(denied + '/created.txt', 'w').write('blocked')
except PermissionError:
    pass
else:
    raise AssertionError('write outside grant was allowed')
print('enforced')
"""
    result = _run_isolated(code, str(allowed), str(denied))
    assert result.returncode == 0, result.stderr
    assert (allowed / "created.txt").read_text() == "allowed"
    assert not (denied / "created.txt").exists()


def test_landlock_rejects_symlinked_grant_paths(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    link = tmp_path / "link"
    link.symlink_to(target, target_is_directory=True)

    from vramd.plugins.landlock import _grant_path_fd

    with pytest.raises(LandlockError) as error:
        _grant_path_fd(str(link))
    assert error.value.code == "symlink_grant_path"
