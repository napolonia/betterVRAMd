from __future__ import annotations

import os
import subprocess
from pathlib import Path
import sys
import threading
from queue import Queue

import pytest

from vramd.plugins.cgroup_v2 import CgroupV2ResourceScope
from vramd.plugins.linux_launcher import (
    LinuxPluginLaunchError,
    _spawn_with_parent_guard,
    spawn_bubblewrap_plugin,
)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux parent-death signal required")
def test_parent_guard_survives_short_lived_http_handler_thread():
    source = (
        "import ctypes, signal, time; "
        "assert ctypes.CDLL(None).prctl(1, signal.SIGKILL, 0, 0, 0) == 0; "
        "time.sleep(0.5)"
    )
    result = Queue()

    def http_handler():
        process, guard = _spawn_with_parent_guard(
            subprocess.Popen, (sys.executable, "-c", source)
        )
        result.put((process, guard))

    handler = threading.Thread(target=http_handler)
    handler.start()
    handler.join(timeout=1)
    assert not handler.is_alive()
    process, guard = result.get(timeout=1)
    assert process.wait(timeout=2) == 0
    guard.join(timeout=1)
    assert not guard.is_alive()


def test_parent_guard_keeps_process_creator_thread_alive_until_child_exits():
    started = threading.Event()
    release = threading.Event()
    creator_threads = []

    class FakeProcess:
        def wait(self):
            started.set()
            assert release.wait(timeout=2)
            return 0

    process = FakeProcess()

    def popen_factory(command, **kwargs):
        creator_threads.append(threading.current_thread())
        return process

    spawned, guard = _spawn_with_parent_guard(popen_factory, ("/usr/bin/bwrap",))
    try:
        assert spawned is process
        assert started.wait(timeout=1)
        assert creator_threads == [guard]
        assert guard.is_alive()
    finally:
        release.set()
        guard.join(timeout=1)
    assert not guard.is_alive()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix credential transport required")
def test_spawn_transaction_inherits_credential_fd_and_authenticates_reported_child_pid():
    source = (
        "import json, os, socket, sys, time; "
        "endpoint = socket.socket(fileno=int(sys.argv[1])); "
        "os.write(int(sys.argv[2]), b'{\"stage\":\"setup\"}\\n' + json.dumps({'child-pid': os.getpid()}).encode() + b'\\n'); "
        "endpoint.sendmsg([b'BVRCH1\\x00example.plugin']); "
        "time.sleep(0.25)"
    )

    launched = spawn_bubblewrap_plugin(
        "example.plugin",
        lambda fd, status_fd: (sys.executable, "-c", source, str(fd), str(status_fd)),
    )
    try:
        assert launched.pid > 0
        assert launched.credential_channel.pid == launched.plugin_pid
        assert launched.credential_channel.plugin_id == "example.plugin"
    finally:
        launched.close_channel()
        launched.process.wait(timeout=2)


def test_spawn_transaction_authenticates_kernel_sender_when_status_pid_is_supervisor():
    source = (
        "import json, os, socket, sys; "
        "endpoint = socket.socket(fileno=int(sys.argv[1])); "
        "os.write(int(sys.argv[2]), b'{\\\"child-pid\\\":1}\\n'); "
        "endpoint.sendmsg([b'BVRCH1\\x00example.plugin']); "
    )

    launched = spawn_bubblewrap_plugin(
        "example.plugin",
        lambda fd, status_fd: (sys.executable, "-c", source, str(fd), str(status_fd)),
    )
    try:
        assert launched.plugin_pid == launched.credential_channel.pid
        assert launched.plugin_pid != 1
    finally:
        launched.close_channel()
        launched.process.wait(timeout=2)


def test_spawn_transaction_rejects_missing_bubblewrap_child_status():
    with pytest.raises(LinuxPluginLaunchError, match="child PID"):
        spawn_bubblewrap_plugin(
            "example.plugin",
            lambda fd, status_fd: ("/usr/bin/true",),
        )


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix credential transport required")
def test_spawn_places_trusted_helper_in_cgroup_before_exec_and_preserves_pid(tmp_path, monkeypatch):
    leaf = tmp_path / "leaf"
    leaf.mkdir()
    procs_path = leaf / "cgroup.procs"
    procs_path.write_text("", encoding="ascii")
    (leaf / "cgroup.kill").write_text("", encoding="ascii")
    scope = CgroupV2ResourceScope(
        path=leaf,
        _procs_fd=os.open(procs_path, os.O_WRONLY),
    )
    source = (
        "import json, os, socket, sys; "
        "endpoint=socket.socket(fileno=int(sys.argv[1])); "
        "os.write(int(sys.argv[2]), b'{\"stage\":\"setup\"}\\n' + json.dumps({'child-pid': os.getpid()}).encode() + b'\\n'); "
        "endpoint.sendmsg([b'BVRCH1\\x00example.plugin']); endpoint.close()"
    )

    launched = spawn_bubblewrap_plugin(
        "example.plugin",
        lambda fd, status_fd: (sys.executable, "-c", source, str(fd), str(status_fd)),
        resource_scope=scope,
        cgroup_helper_executable=sys.executable,
    )
    try:
        assert launched.pid > 0
        assert launched.credential_channel.pid == launched.plugin_pid
        assert procs_path.read_text(encoding="ascii").strip() == str(launched.pid)
        assert launched.process.wait(timeout=2) == 0
        # A regular file stands in for the kernel-managed cgroup.procs file.
        # Emulate cgroupfs, where virtual control files do not prevent rmdir.
        procs_path.write_text("", encoding="ascii")
        original_rmdir = Path.rmdir

        def rmdir_as_cgroupfs(directory):
            if directory == leaf:
                for name in ("cgroup.procs", "cgroup.kill"):
                    control = directory / name
                    if control.exists():
                        control.unlink()
            return original_rmdir(directory)

        monkeypatch.setattr(Path, "rmdir", rmdir_as_cgroupfs)
        launched.cleanup_resources()
    finally:
        launched.close_channel()
