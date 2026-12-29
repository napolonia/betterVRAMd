from __future__ import annotations

import pytest

from vramd.plugins.credential_channel import (
    CredentialChannelError,
    MAX_CREDENTIAL_FRAME_BYTES,
    PrivatePluginCredentialChannel,
    decode_credential_frame,
    deliver_integration_credentials,
    encode_credential_frame,
)
from vramd.plugins.components import ComponentRef
from vramd.plugins.integration_config import ResolvedIntegrationCredentials
from vramd.plugins.integrations import IntegrationInstanceRef


class FakePrivateChannel(PrivatePluginCredentialChannel):
    def __init__(self, plugin_id="provider.plugin", pid=4242, *, error=None):
        self._plugin_id = plugin_id
        self._pid = pid
        self.error = error
        self.frames = []
        self.frame_buffers = []
        self.close_calls = 0

    @property
    def plugin_id(self):
        return self._plugin_id

    @property
    def pid(self):
        return self._pid

    def send_frame(self, frame, *, timeout):
        if self.error:
            raise self.error
        self.frames.append((bytes(frame), timeout))
        self.frame_buffers.append(frame)

    def close(self):
        self.close_calls += 1


def bundle(values=None):
    ref = IntegrationInstanceRef(ComponentRef("provider.plugin", "search"), "primary")
    return ResolvedIntegrationCredentials(
        {name: bytearray(value) for name, value in (values or {"api_token": b"private-token"}).items()},
        instance_ref=ref,
    )


def test_binary_frame_round_trips_context_and_secret_bytes_without_json():
    credentials = bundle({"api_token": b"private-token", "client.pem": bytes([0, 1]) + b"binary"})
    frame = encode_credential_frame(
        plugin_id="provider.plugin",
        component_id="search",
        instance_id="primary",
        credentials=credentials,
    )

    plugin_id, component_id, instance_id, values = decode_credential_frame(frame)
    assert (plugin_id, component_id, instance_id) == ("provider.plugin", "search", "primary")
    assert values == {"api_token": b"private-token", "client.pem": bytes([0, 1]) + b"binary"}
    assert b"private-token" in frame
    assert b'"api_token"' not in frame
    with pytest.raises(CredentialChannelError) as wrong_recipient:
        decode_credential_frame(frame, expected_plugin_id="another.plugin")
    assert wrong_recipient.value.code == "credential_recipient_mismatch"
    with pytest.raises(CredentialChannelError) as wrong_component:
        decode_credential_frame(frame, expected_component_id="other")
    assert wrong_component.value.code == "credential_recipient_mismatch"
    with pytest.raises(CredentialChannelError) as wrong_instance:
        decode_credential_frame(frame, expected_instance_id="secondary")
    assert wrong_instance.value.code == "credential_recipient_mismatch"


def test_frame_decoder_rejects_bad_magic_truncation_and_trailing_data():
    credentials = bundle()
    frame = encode_credential_frame(
        plugin_id="provider.plugin", component_id="search", instance_id="primary",
        credentials=credentials,
    )
    with pytest.raises(CredentialChannelError):
        decode_credential_frame(b"BADMAGIC" + bytes(frame[8:]))
    with pytest.raises(CredentialChannelError):
        decode_credential_frame(frame[:-1])
    with pytest.raises(CredentialChannelError):
        decode_credential_frame(bytes(frame) + b"x")


def test_delivery_sends_once_then_closes_bundle_and_keeps_process_channel_open():
    credentials = bundle()
    channel = FakePrivateChannel()

    deliver_integration_credentials(credentials, channel, expected_pid=4242, timeout=2.5)

    assert len(channel.frames) == 1
    frame, timeout = channel.frames[0]
    assert timeout == 2.5
    assert decode_credential_frame(frame)[3] == {"api_token": b"private-token"}
    assert channel.close_calls == 0
    assert credentials.names == ()
    assert credentials._closed is True
    assert channel.frame_buffers[0] == bytes(len(channel.frame_buffers[0]))


def test_process_scoped_channel_accepts_multiple_deliveries_until_host_closes_it():
    channel = FakePrivateChannel()

    first = bundle({"api_token": b"first"})
    deliver_integration_credentials(first, channel, expected_pid=4242)
    second = bundle({"api_token": b"second"})
    deliver_integration_credentials(second, channel, expected_pid=4242)

    assert len(channel.frames) == 2
    assert decode_credential_frame(channel.frames[0][0])[3] == {"api_token": b"first"}
    assert decode_credential_frame(channel.frames[1][0])[3] == {"api_token": b"second"}
    assert channel.close_calls == 0


@pytest.mark.parametrize(
    "channel,expected_pid",
    [
        (FakePrivateChannel(plugin_id="other.plugin"), 4242),
        (FakePrivateChannel(pid=9999), 4242),
    ],
)
def test_delivery_rejects_wrong_plugin_or_process_and_destroys_material(channel, expected_pid):
    credentials = bundle()

    with pytest.raises(CredentialChannelError) as error:
        deliver_integration_credentials(credentials, channel, expected_pid=expected_pid)

    assert error.value.code == "credential_channel_mismatch"
    assert channel.frames == []
    assert channel.close_calls == 1
    assert credentials._closed is True
    assert credentials.names == ()


@pytest.mark.parametrize("timeout", [0, -1, True, 31, "5"])
def test_delivery_rejects_unbounded_or_invalid_timeouts(timeout):
    credentials = bundle()
    channel = FakePrivateChannel()

    with pytest.raises(CredentialChannelError) as error:
        deliver_integration_credentials(credentials, channel, expected_pid=4242, timeout=timeout)

    assert error.value.code == "invalid_delivery_timeout"
    assert channel.close_calls == 1
    assert credentials._closed is True


def test_delivery_failure_closes_channel_and_zeroes_bundle():
    credentials = bundle()
    channel = FakePrivateChannel(error=OSError("private detail must not escape"))

    with pytest.raises(CredentialChannelError) as error:
        deliver_integration_credentials(credentials, channel, expected_pid=4242)

    assert error.value.code == "credential_delivery_failed"
    assert "private detail" not in str(error.value)
    assert channel.close_calls == 1
    assert credentials._closed is True


def test_frame_size_is_bounded():
    credentials = bundle({"api_token": b"x" * 2500})
    frame = encode_credential_frame(
        plugin_id="provider.plugin", component_id="search", instance_id="primary",
        credentials=credentials,
    )
    assert len(frame) <= MAX_CREDENTIAL_FRAME_BYTES
    with pytest.raises(CredentialChannelError):
        encode_credential_frame(
            plugin_id="../plugin", component_id="search", instance_id="primary",
            credentials=credentials,
        )
