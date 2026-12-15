from __future__ import annotations

import sys

import pytest

from vramd.plugins.linux_launcher import (
    LinuxPluginLaunchError,
    spawn_bubblewrap_plugin,
)


@pytest.mark.skipif(sys.platform != "linux", reason="Linux Unix credential transport required")
def test_spawn_transaction_inherits_only_child_endpoint_and_authenticates_pid():
    source = (
        "import socket, sys, time; "
        "from vramd.plugins.unix_credential_channel import announce_unix_credential_channel; "
        "endpoint = socket.socket(fileno=int(sys.argv[1])); "
        "announce_unix_credential_channel(endpoint, 'example.plugin'); "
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
