from __future__ import annotations

import os
from pathlib import Path
import sys

import pytest

from vramd.plugins.cgroup_v2 import CgroupV2ResourceScope
from vramd.plugins.linux_launcher import (
    LinuxPluginLaunchError,
    spawn_bubblewrap_plugin,
)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix credential transport required")
def test_spawn_transaction_inherits_only_child_endpoint_and_authenticates_pid():
    source = (
        "import socket, sys, time; "
        "endpoint = socket.socket(fileno=int(sys.argv[2])); "
        "endpoint.sendmsg([b'BVRCH1\\x00example.plugin']); "
        "time.sleep(0.25)"
    )

    launched = spawn_bubblewrap_plugin(
        "example.plugin",
        lambda fd: (sys.executable, "-c", source, "--preserve-fd", str(fd)),
    )
    try:
        assert launched.pid > 0
        assert launched.credential_channel.pid == launched.pid
        assert launched.credential_channel.plugin_id == "example.plugin"
    finally:
        launched.close_channel()
        launched.process.wait(timeout=2)


def test_spawn_transaction_rejects_mismatched_preserved_descriptor():
    with pytest.raises(LinuxPluginLaunchError, match="does not match"):
        spawn_bubblewrap_plugin(
            "example.plugin",
            lambda fd: ("/usr/bin/true", "--preserve-fd", str(fd + 1)),
        )


def test_spawn_transaction_rejects_command_without_preserved_descriptor():
    with pytest.raises(LinuxPluginLaunchError, match="does not preserve"):
        spawn_bubblewrap_plugin(
            "example.plugin",
            lambda fd: ("/usr/bin/true",),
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
        "import socket, sys; "
        "endpoint=socket.socket(fileno=int(sys.argv[2])); "
        "endpoint.sendmsg([b'BVRCH1\\x00example.plugin']); endpoint.close()"
    )

    launched = spawn_bubblewrap_plugin(
        "example.plugin",
        lambda fd: (sys.executable, "-c", source, "--preserve-fd", str(fd)),
        resource_scope=scope,
        cgroup_helper_executable=sys.executable,
    )
    try:
        assert launched.pid > 0
        assert launched.credential_channel.pid == launched.pid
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
