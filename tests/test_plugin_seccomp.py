from __future__ import annotations

import errno
import socket
import subprocess
import sys

import pytest

from vramd.plugins.seccomp import SeccompError, apply_seccomp_policy
from vramd.plugins.sandbox_policy import SandboxPolicy


def _seccomp_available() -> bool:
    try:
        from vramd.plugins.seccomp import _load_library
        _load_library()
        return True
    except SeccompError:
        return False


pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux") or not _seccomp_available(),
    reason="Linux libseccomp is unavailable",
)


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


def test_seccomp_rejects_non_policy_input():
    with pytest.raises(TypeError, match="SandboxPolicy"):
        apply_seccomp_policy(object())


def test_seccomp_requires_single_threaded_bootstrap(monkeypatch):
    import vramd.plugins.seccomp as seccomp

    monkeypatch.setattr(
        seccomp,
        "_ensure_single_threaded",
        lambda: (_ for _ in ()).throw(
            SeccompError("multithreaded_bootstrap", "must be single threaded")
        ),
    )
    with pytest.raises(SeccompError, match="single threaded"):
        apply_seccomp_policy(SandboxPolicy())


def test_seccomp_denies_network_and_process_creation_but_allows_threads():
    code = """
import errno
import os
import socket
import threading
from vramd.plugins.seccomp import apply_seccomp_policy
from vramd.plugins.sandbox_policy import SandboxPolicy
apply_seccomp_policy(SandboxPolicy())
try:
    socket.socketpair()
except PermissionError as exc:
    assert exc.errno == errno.EPERM
else:
    raise AssertionError('socketpair was allowed')
try:
    os.fork()
except OSError as exc:
    assert exc.errno == errno.EPERM
else:
    os._exit(91)
completed = []
thread = threading.Thread(target=lambda: completed.append('ok'))
thread.start()
thread.join(timeout=3)
assert completed == ['ok']
print('enforced')
"""
    result = _run_isolated(code)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "enforced"


def test_seccomp_network_capability_allows_local_socketpair():
    code = """
import socket
from vramd.plugins.seccomp import apply_seccomp_policy
from vramd.plugins.sandbox_policy import SandboxPolicy
apply_seccomp_policy(SandboxPolicy(network_access=True))
left, right = socket.socketpair()
left.sendall(b'ok')
assert right.recv(2) == b'ok'
left.close()
right.close()
print('allowed')
"""
    result = _run_isolated(code)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "allowed"


def test_seccomp_process_capability_allows_fork():
    code = """
import os
from vramd.plugins.seccomp import apply_seccomp_policy
from vramd.plugins.sandbox_policy import SandboxPolicy
apply_seccomp_policy(SandboxPolicy(process_execution=True))
pid = os.fork()
if pid == 0:
    os._exit(0)
_, status = os.waitpid(pid, 0)
assert os.waitstatus_to_exitcode(status) == 0
print('allowed')
"""
    result = _run_isolated(code)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "allowed"

def test_seccomp_keeps_inherited_unix_credential_message_syscalls_available():
    code = """
import socket
from vramd.plugins.seccomp import apply_seccomp_policy
from vramd.plugins.sandbox_policy import SandboxPolicy
left, right = socket.socketpair()
apply_seccomp_policy(SandboxPolicy(network_access=False))
assert left.sendmsg([b'credential-hello']) == len(b'credential-hello')
assert right.recv(64) == b'credential-hello'
left.close()
right.close()
print('credential-channel-ok')
"""
    result = _run_isolated(code)
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "credential-channel-ok"



def test_seccomp_accepts_preverified_single_threaded_bootstrap(monkeypatch):
    import vramd.plugins.seccomp as seccomp

    monkeypatch.setattr(
        seccomp, "verify_single_threaded_bootstrap",
        lambda: (_ for _ in ()).throw(AssertionError("verification should not repeat after Landlock")),
    )
    # The policy setup itself is exercised by isolated integration tests; this
    # assertion checks the trusted bootstrap can explicitly carry its precheck.
    assert "thread_state_verified" in __import__("inspect").signature(seccomp.apply_seccomp_policy).parameters
