"""Private, bounded credential handoff framing for sandboxed plugin processes.

This module defines the wire contract and trusted application-side sender only.
A production OS channel must be created by the sandbox-enforcing launcher and
must bind its endpoint to the exact child process. No stdio/JSON-RPC fallback
or unsandboxed implementation is provided here.
"""
from __future__ import annotations

from abc import ABC, abstractmethod
import re
import struct
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .integration_config import ResolvedIntegrationCredentials

_MAGIC = b"BVRCRD1\x00"
_VERSION = 1
_HEADER = struct.Struct("!8sHHHHHI")
_PLUGIN_ID = re.compile(r"^[a-z][a-z0-9._-]{1,63}$")
_COMPONENT_ID = re.compile(r"^[a-z][a-z0-9._-]{0,63}$")
_INSTANCE_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
_CREDENTIAL_NAME = re.compile(r"^[a-z][a-z0-9._-]{0,63}$")

MAX_CREDENTIAL_COUNT = 64
MAX_CREDENTIAL_VALUE_BYTES = 2500
MAX_CREDENTIAL_FRAME_BYTES = 256 * 1024
DEFAULT_CREDENTIAL_DELIVERY_TIMEOUT = 5.0
MAX_CREDENTIAL_DELIVERY_TIMEOUT = 30.0


class CredentialChannelError(RuntimeError):
    """Sanitized private credential-channel failure."""

    __slots__ = ("code",)

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)


class PrivatePluginCredentialChannel(ABC):
    """Process-scoped private channel created and bound by the trusted sandbox launcher.

    Implementations must not use plugin stdio, JSON-RPC, command-line arguments,
    environment variables, files, or logs. send_frame must write the complete
    bounded frame synchronously before returning, must not retain the supplied
    mutable buffer, and must serialize concurrent frames without interleaving.
    The endpoint remains open for the process lifetime and must
    be inaccessible to other users and unrelated processes. close must be
    idempotent. This abstract contract has no OS implementation.
    """

    @property
    @abstractmethod
    def plugin_id(self) -> str:
        raise NotImplementedError

    @property
    @abstractmethod
    def pid(self) -> int:
        raise NotImplementedError

    @abstractmethod
    def send_frame(self, frame: bytearray, *, timeout: float) -> None:
        raise NotImplementedError

    @abstractmethod
    def close(self) -> None:
        raise NotImplementedError


def _identity_bytes(value: str, pattern: re.Pattern[str], field: str) -> bytes:
    if not isinstance(value, str) or not pattern.fullmatch(value):
        raise CredentialChannelError("invalid_credential_context", f"Invalid {field} in credential delivery context.")
    return value.encode("ascii")


def encode_credential_frame(
    *,
    plugin_id: str,
    component_id: str,
    instance_id: str,
    credentials: ResolvedIntegrationCredentials,
) -> bytearray:
    """Encode one bounded binary frame into a wipeable buffer, never JSON."""
    plugin = _identity_bytes(plugin_id, _PLUGIN_ID, "plugin id")
    component = _identity_bytes(component_id, _COMPONENT_ID, "component id")
    instance = _identity_bytes(instance_id, _INSTANCE_ID, "instance id")
    names = credentials.names
    if len(names) > MAX_CREDENTIAL_COUNT:
        raise CredentialChannelError("too_many_credentials", "Credential count exceeds the delivery limit.")

    payload = bytearray(plugin + component + instance)
    try:
        for name in names:
            encoded_name = _identity_bytes(name, _CREDENTIAL_NAME, "credential name")
            value = credentials.get(name)
            if not value or len(value) > MAX_CREDENTIAL_VALUE_BYTES:
                raise CredentialChannelError("invalid_credential_value", "Credential value is empty or exceeds the delivery limit.")
            payload.extend(struct.pack("!HI", len(encoded_name), len(value)))
            payload.extend(encoded_name)
            payload.extend(value)

        if len(payload) + _HEADER.size > MAX_CREDENTIAL_FRAME_BYTES:
            raise CredentialChannelError("credential_frame_too_large", "Credential delivery frame exceeds the size limit.")
        header = _HEADER.pack(
            _MAGIC, _VERSION, len(names), len(plugin), len(component), len(instance), len(payload)
        )
        frame = bytearray(header)
        frame.extend(payload)
        return frame
    finally:
        payload[:] = bytes(len(payload))


def decode_credential_frame(
    frame: bytes | bytearray | memoryview, *,
    expected_plugin_id: str | None = None,
    expected_component_id: str | None = None,
    expected_instance_id: str | None = None,
) -> tuple[str, str, str, dict[str, bytes]]:
    """Strict reference decoder used by transport adapters and protocol tests."""
    if not isinstance(frame, (bytes, bytearray, memoryview)) or len(frame) < _HEADER.size or len(frame) > MAX_CREDENTIAL_FRAME_BYTES:
        raise CredentialChannelError("invalid_credential_frame", "Credential frame size is invalid.")
    frame = bytes(frame)
    magic, version, count, plugin_len, component_len, instance_len, payload_len = _HEADER.unpack_from(frame)
    if magic != _MAGIC or version != _VERSION or count > MAX_CREDENTIAL_COUNT:
        raise CredentialChannelError("invalid_credential_frame", "Credential frame header is invalid.")
    if payload_len != len(frame) - _HEADER.size:
        raise CredentialChannelError("invalid_credential_frame", "Credential frame length does not match its header.")
    offset = _HEADER.size
    end = offset + payload_len
    lengths = (plugin_len, component_len, instance_len)
    if any(length == 0 for length in lengths) or sum(lengths) > payload_len:
        raise CredentialChannelError("invalid_credential_frame", "Credential frame identity lengths are invalid.")
    identities: list[str] = []
    for length in lengths:
        try:
            identities.append(frame[offset:offset + length].decode("ascii"))
        except UnicodeDecodeError:
            raise CredentialChannelError("invalid_credential_frame", "Credential frame identity is invalid.") from None
        offset += length
    plugin, component, instance = identities
    _identity_bytes(plugin, _PLUGIN_ID, "plugin id")
    _identity_bytes(component, _COMPONENT_ID, "component id")
    if expected_plugin_id is not None and plugin != expected_plugin_id:
        raise CredentialChannelError("credential_recipient_mismatch", "Credential frame targets a different plugin.")
    _identity_bytes(instance, _INSTANCE_ID, "instance id")
    if expected_component_id is not None and component != expected_component_id:
        raise CredentialChannelError("credential_recipient_mismatch", "Credential frame targets a different Integration component.")
    if expected_instance_id is not None and instance != expected_instance_id:
        raise CredentialChannelError("credential_recipient_mismatch", "Credential frame targets a different Integration instance.")

    values: dict[str, bytes] = {}
    for _ in range(count):
        if end - offset < 6:
            raise CredentialChannelError("invalid_credential_frame", "Credential entry header is truncated.")
        name_len, value_len = struct.unpack_from("!HI", frame, offset)
        offset += 6
        if not 1 <= name_len <= 64 or not 1 <= value_len <= MAX_CREDENTIAL_VALUE_BYTES:
            raise CredentialChannelError("invalid_credential_frame", "Credential entry length is invalid.")
        if offset + name_len + value_len > end:
            raise CredentialChannelError("invalid_credential_frame", "Credential entry is truncated.")
        try:
            name = frame[offset:offset + name_len].decode("ascii")
        except UnicodeDecodeError:
            raise CredentialChannelError("invalid_credential_frame", "Credential name is invalid.") from None
        offset += name_len
        _identity_bytes(name, _CREDENTIAL_NAME, "credential name")
        if name in values:
            raise CredentialChannelError("invalid_credential_frame", "Credential names must be unique.")
        values[name] = frame[offset:offset + value_len]
        offset += value_len
    if offset != end:
        raise CredentialChannelError("invalid_credential_frame", "Credential frame contains trailing data.")
    return plugin, component, instance, values


def deliver_integration_credentials(
    credentials: ResolvedIntegrationCredentials,
    channel: PrivatePluginCredentialChannel,
    *,
    expected_pid: int,
    timeout: float = DEFAULT_CREDENTIAL_DELIVERY_TIMEOUT,
) -> None:
    """Deliver one bundle to its exact owning plugin process, then destroy it.

    The process-scoped channel remains open after successful delivery for
    subsequent Integration operations. A failed/mismatched delivery closes
    the channel. The credential bundle is consumed on every path.
    """
    frame: bytearray | None = None
    delivered = False
    try:
        if isinstance(expected_pid, bool) or not isinstance(expected_pid, int) or expected_pid <= 0:
            raise CredentialChannelError("invalid_process_binding", "Expected plugin process identity is invalid.")
        if (isinstance(timeout, bool) or not isinstance(timeout, (int, float))
                or timeout <= 0 or timeout > MAX_CREDENTIAL_DELIVERY_TIMEOUT):
            raise CredentialChannelError("invalid_delivery_timeout", "Credential delivery timeout is outside the permitted range.")
        ref = credentials.instance_ref
        if ref is None:
            raise CredentialChannelError("missing_credential_context", "Credential bundle has no Integration instance context.")
        channel_pid = channel.pid
        if (isinstance(channel_pid, bool) or not isinstance(channel_pid, int) or channel_pid <= 0
                or channel.plugin_id != ref.component.plugin_id or channel_pid != expected_pid):
            raise CredentialChannelError("credential_channel_mismatch", "Private channel is not bound to the owning plugin process.")
        frame = encode_credential_frame(
            plugin_id=ref.component.plugin_id,
            component_id=ref.component.component_id,
            instance_id=ref.instance_id,
            credentials=credentials,
        )
        try:
            channel.send_frame(frame, timeout=float(timeout))
        except Exception:
            raise CredentialChannelError("credential_delivery_failed", "Private credential delivery failed.") from None
        delivered = True
    except CredentialChannelError:
        raise
    except Exception:
        raise CredentialChannelError("credential_delivery_failed", "Private credential delivery failed.") from None
    finally:
        if frame is not None:
            frame[:] = bytes(len(frame))
        if not delivered:
            try:
                channel.close()
            except Exception:
                pass
        credentials.close()


__all__ = [
    "DEFAULT_CREDENTIAL_DELIVERY_TIMEOUT",
    "MAX_CREDENTIAL_COUNT",
    "MAX_CREDENTIAL_DELIVERY_TIMEOUT",
    "MAX_CREDENTIAL_FRAME_BYTES",
    "MAX_CREDENTIAL_VALUE_BYTES",
    "CredentialChannelError",
    "PrivatePluginCredentialChannel",
    "decode_credential_frame",
    "deliver_integration_credentials",
    "encode_credential_frame",
]
