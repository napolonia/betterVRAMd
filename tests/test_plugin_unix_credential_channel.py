from __future__ import annotations

import subprocess
import sys
import textwrap

import pytest

from vramd.plugins.unix_credential_channel import (
    UnixCredentialChannelError,
    announce_unix_credential_channel,
    create_unix_credential_channel,
    receive_unix_credential_frame,
)


pytestmark = pytest.mark.skipif(
    not sys.platform.startswith("linux"),
    reason="Linux SCM_CREDENTIALS transport",
)


def test_socketpair_peer_authentication_and_bounded_frame_delivery():
    channel, child_endpoint = create_unix_credential_channel("provider.plugin")
    code = textwrap.dedent(
        """
        import socket, sys
        from vramd.plugins.unix_credential_channel import (
            announce_unix_credential_channel, receive_unix_credential_frame
        )
        endpoint = socket.socket(fileno=int(sys.argv[1]))
        announce_unix_credential_channel(endpoint, "provider.plugin")
        frame = receive_unix_credential_frame(endpoint)
        if frame != b"credential-frame":
            raise SystemExit(7)
        """
    )
    child_fd = child_endpoint.fileno()
    process = subprocess.Popen(
        [sys.executable, "-c", code, str(child_fd)],
        pass_fds=(child_fd,),
        close_fds=True,
    )
    child_endpoint.close()
    try:
        assert channel.authenticate_peer(timeout=3, expected_pid=process.pid) == process.pid
        assert channel.pid == process.pid
        assert channel.plugin_id == "provider.plugin"
        channel.send_frame(bytearray(b"credential-frame"), timeout=3)
        assert process.wait(timeout=3) == 0
    finally:
        channel.close()
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)


def test_socketpair_rejects_wrong_expected_pid():
    channel, child_endpoint = create_unix_credential_channel("provider.plugin")
    code = (
        "import socket,sys; "
        "from vramd.plugins.unix_credential_channel import announce_unix_credential_channel; "
        "s=socket.socket(fileno=int(sys.argv[1])); "
        "announce_unix_credential_channel(s,'provider.plugin')"
    )
    fd = child_endpoint.fileno()
    process = subprocess.Popen([sys.executable, "-c", code, str(fd)], pass_fds=(fd,))
    child_endpoint.close()
    try:
        with pytest.raises(UnixCredentialChannelError) as error:
            channel.authenticate_peer(timeout=3, expected_pid=process.pid + 1)
        assert error.value.code == "credential_peer_authentication_failed"
        assert channel._closed is True
        assert process.wait(timeout=3) == 0
    finally:
        channel.close()
        if process.poll() is None:
            process.kill()
            process.wait(timeout=3)


def test_socketpair_rejects_wrong_plugin_identity():
    channel, child_endpoint = create_unix_credential_channel("provider.plugin")
    try:
        announce_unix_credential_channel(child_endpoint, "different.plugin")
        with pytest.raises(UnixCredentialChannelError) as error:
            channel.authenticate_peer(timeout=1)
        assert error.value.code == "credential_peer_authentication_failed"
    finally:
        channel.close()
        child_endpoint.close()


def test_unverified_channel_cannot_send():
    channel, child_endpoint = create_unix_credential_channel("provider.plugin")
    try:
        with pytest.raises(UnixCredentialChannelError) as error:
            channel.send_frame(bytearray(b"secret"), timeout=1)
        assert error.value.code == "credential_peer_unverified"
    finally:
        channel.close()
        child_endpoint.close()


def test_channel_close_is_idempotent():
    channel, child_endpoint = create_unix_credential_channel("provider.plugin")
    channel.close()
    channel.close()
    child_endpoint.close()
    assert channel._closed is True
