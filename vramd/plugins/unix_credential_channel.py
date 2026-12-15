"""Linux Unix-socket-pair transport for private plugin credential delivery.

The trusted launcher creates a socketpair before starting the sandbox, passes
only the child endpoint through Bubblewrap, and authenticates the plugin side
using kernel-supplied SCM_CREDENTIALS before exposing the host channel.
"""
from __future__ import annotations

import os
import socket
import struct
import threading
import time
from typing import Final

from .credential_channel import (
    MAX_CREDENTIAL_FRAME_BYTES,
    PrivatePluginCredentialChannel,
    CredentialChannelError,
)

_HANDSHAKE_MAGIC: Final = b"BVRCH1\\x00"
_LENGTH: Final = struct.Struct("!I")
_CREDENTIALS: Final = struct.Struct("3i")
_PLUGIN_ID_CHARS: Final = frozenset("abcdefghijklmnopqrstuvwxyz0123456789._-")


class UnixCredentialChannelError(CredentialChannelError):
    """Sanitized Unix credential transport error."""


def _plugin_token(plugin_id: str) -> bytes:
    if (
        not isinstance(plugin_id, str)
        or not 2 <= len(plugin_id) <= 64
        or plugin_id[0] not in "abcdefghijklmnopqrstuvwxyz"
        or any(char not in _PLUGIN_ID_CHARS for char in plugin_id)
    ):
        raise UnixCredentialChannelError(
            "invalid_credential_context", "Invalid plugin identity for Unix credential transport."
        )
    return _HANDSHAKE_MAGIC + plugin_id.encode("ascii")


def _require_unix_socket(endpoint: socket.socket) -> None:
    if not isinstance(endpoint, socket.socket) or endpoint.family != socket.AF_UNIX:
        raise UnixCredentialChannelError(
            "invalid_credential_endpoint", "Credential endpoint must be a Unix-domain socket."
        )


class UnixPluginCredentialChannel(PrivatePluginCredentialChannel):
    """Host-side socketpair endpoint authenticated to one plugin PID and UID."""

    def __init__(
        self,
        endpoint: socket.socket,
        plugin_id: str,
        *,
        expected_uid: int | None = None,
    ) -> None:
        _require_unix_socket(endpoint)
        if not hasattr(socket, "SO_PASSCRED") or not hasattr(socket, "SCM_CREDENTIALS"):
            raise UnixCredentialChannelError(
                "credential_transport_unavailable", "Kernel Unix peer credentials are unavailable."
            )
        if expected_uid is None:
            expected_uid = os.getuid()
        if isinstance(expected_uid, bool) or not isinstance(expected_uid, int) or expected_uid < 0:
            raise ValueError("expected_uid must be a non-negative integer.")
        self._endpoint = endpoint
        self._plugin_id = plugin_id
        self._token = _plugin_token(plugin_id)
        self._expected_uid = expected_uid
        self._pid: int | None = None
        self._gid: int | None = None
        self._closed = False
        self._send_lock = threading.Lock()
        try:
            self._endpoint.setsockopt(socket.SOL_SOCKET, socket.SO_PASSCRED, 1)
        except OSError:
            self._endpoint.close()
            raise UnixCredentialChannelError(
                "credential_transport_unavailable", "Kernel credential verification could not be enabled."
            ) from None

    @property
    def plugin_id(self) -> str:
        return self._plugin_id

    @property
    def pid(self) -> int:
        if self._pid is None:
            raise UnixCredentialChannelError(
                "credential_peer_unverified", "Plugin credential endpoint has not authenticated its peer."
            )
        return self._pid

    @property
    def uid(self) -> int | None:
        return self._expected_uid if self._pid is not None else None

    @property
    def gid(self) -> int | None:
        return self._gid

    def authenticate_peer(self, *, timeout: float = 5.0, expected_pid: int | None = None) -> int:
        """Receive the plugin hello and bind the channel to kernel-reported PID/UID."""
        if self._closed or self._pid is not None:
            raise UnixCredentialChannelError(
                "credential_peer_state", "Credential endpoint is closed or already authenticated."
            )
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0 or timeout > 30:
            raise ValueError("timeout must be between 0 and 30 seconds.")
        if expected_pid is not None and (
            isinstance(expected_pid, bool) or not isinstance(expected_pid, int) or expected_pid <= 0
        ):
            raise ValueError("expected_pid must be a positive integer.")
        received = bytearray()
        ancillary: list[tuple[int, int, bytes]] = []
        flags = 0
        deadline = time.monotonic() + float(timeout)
        try:
            while len(received) < len(self._token):
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise TimeoutError
                self._endpoint.settimeout(remaining)
                chunk, control, recv_flags, _ = self._endpoint.recvmsg(
                    len(self._token) - len(received),
                    socket.CMSG_SPACE(_CREDENTIALS.size),
                )
                if not chunk:
                    raise OSError("credential peer closed during handshake")
                received.extend(chunk)
                ancillary.extend(control)
                flags |= recv_flags
        except (OSError, TimeoutError):
            self.close()
            raise UnixCredentialChannelError(
                "credential_peer_authentication_failed", "Plugin credential peer did not authenticate."
            ) from None
        data = bytes(received)
        if flags & (getattr(socket, "MSG_TRUNC", 0) | getattr(socket, "MSG_CTRUNC", 0)):
            self.close()
            raise UnixCredentialChannelError(
                "credential_peer_authentication_failed", "Plugin credential peer authentication was truncated."
            )
        credentials: list[tuple[int, int, int]] = []
        for level, kind, value in ancillary:
            if level == socket.SOL_SOCKET and kind == socket.SCM_CREDENTIALS and len(value) >= _CREDENTIALS.size:
                credentials.append(_CREDENTIALS.unpack(value[:_CREDENTIALS.size]))
        if data != self._token or len(credentials) != 1:
            self.close()
            raise UnixCredentialChannelError(
                "credential_peer_authentication_failed", "Plugin credential peer identity is invalid."
            )
        pid, uid, gid = credentials[0]
        if pid <= 0 or uid != self._expected_uid or (expected_pid is not None and pid != expected_pid):
            self.close()
            raise UnixCredentialChannelError(
                "credential_peer_authentication_failed", "Plugin credential peer identity does not match the launched process."
            )
        self._pid = pid
        self._gid = gid
        return pid

    def send_frame(self, frame: bytearray, *, timeout: float) -> None:
        if self._closed or self._pid is None:
            raise UnixCredentialChannelError(
                "credential_peer_unverified", "Credential delivery requires an authenticated plugin process."
            )
        if not isinstance(frame, bytearray) or not 1 <= len(frame) <= MAX_CREDENTIAL_FRAME_BYTES:
            raise UnixCredentialChannelError(
                "invalid_credential_frame", "Credential delivery frame size is invalid."
            )
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0 or timeout > 30:
            raise ValueError("timeout must be between 0 and 30 seconds.")
        packet = bytearray(_LENGTH.pack(len(frame)))
        packet.extend(frame)
        try:
            with self._send_lock:
                self._endpoint.settimeout(float(timeout))
                self._endpoint.sendall(packet)
        except (OSError, TimeoutError):
            self.close()
            raise UnixCredentialChannelError(
                "credential_delivery_failed", "Private Unix credential delivery failed."
            ) from None
        finally:
            packet[:] = bytes(len(packet))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._endpoint.close()
        except OSError:
            pass


def create_unix_credential_channel(
    plugin_id: str, *, expected_uid: int | None = None
) -> tuple[UnixPluginCredentialChannel, socket.socket]:
    """Create host and child socketpair endpoints; caller owns child until spawn."""
    _plugin_token(plugin_id)
    if os.name != "posix" or not hasattr(socket, "AF_UNIX"):
        raise UnixCredentialChannelError(
            "credential_transport_unavailable", "Unix credential transport is available only on POSIX."
        )
    try:
        host_endpoint, child_endpoint = socket.socketpair(
            socket.AF_UNIX, socket.SOCK_STREAM
        )
        host_endpoint.set_inheritable(False)
        child_endpoint.set_inheritable(False)
        channel = UnixPluginCredentialChannel(
            host_endpoint, plugin_id, expected_uid=expected_uid
        )
        return channel, child_endpoint
    except Exception:
        try:
            host_endpoint.close()
        except (UnboundLocalError, OSError):
            pass
        try:
            child_endpoint.close()
        except (UnboundLocalError, OSError):
            pass
        raise


def announce_unix_credential_channel(endpoint: socket.socket, plugin_id: str) -> None:
    """Plugin-side first message; SCM_CREDENTIALS lets the host verify its PID."""
    _require_unix_socket(endpoint)
    token = _plugin_token(plugin_id)
    try:
        sent = endpoint.sendmsg([token])
        if sent != len(token):
            raise OSError("short credential handshake")
    except OSError:
        raise UnixCredentialChannelError(
            "credential_peer_authentication_failed", "Plugin credential handshake failed."
        ) from None


def receive_unix_credential_frame(
    endpoint: socket.socket, *, timeout: float = 30.0
) -> bytearray:
    """Plugin-side bounded receiver for one length-prefixed binary credential frame."""
    _require_unix_socket(endpoint)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or timeout <= 0 or timeout > 30:
        raise ValueError("timeout must be between 0 and 30 seconds.")

    def receive_exact(size: int) -> bytearray:
        result = bytearray()
        while len(result) < size:
            chunk = endpoint.recv(size - len(result))
            if not chunk:
                raise UnixCredentialChannelError(
                    "credential_delivery_failed", "Credential channel closed during delivery."
                )
            result.extend(chunk)
        return result

    try:
        endpoint.settimeout(float(timeout))
        prefix = receive_exact(_LENGTH.size)
        length = _LENGTH.unpack(prefix)[0]
        prefix[:] = bytes(len(prefix))
        if not 1 <= length <= MAX_CREDENTIAL_FRAME_BYTES:
            raise UnixCredentialChannelError(
                "invalid_credential_frame", "Credential delivery frame size is invalid."
            )
        return receive_exact(length)
    except (OSError, TimeoutError):
        raise UnixCredentialChannelError(
            "credential_delivery_failed", "Private Unix credential delivery failed."
        ) from None


__all__ = [
    "UnixCredentialChannelError",
    "UnixPluginCredentialChannel",
    "announce_unix_credential_channel",
    "create_unix_credential_channel",
    "receive_unix_credential_frame",
]
