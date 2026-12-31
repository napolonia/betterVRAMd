"""Private local IPC endpoint transport for the runtime owner.

The POSIX implementation uses a filesystem Unix-domain socket inside the
per-installation private runtime directory. Windows named-pipe support is
provided through the same public endpoint interface in a later platform
adapter; unsupported transports fail closed rather than falling back to TCP.
"""
from __future__ import annotations

import os
from pathlib import Path
import socket
import stat
from typing import BinaryIO

from .runtime_owner_identity import RuntimeOwnerIdentityError, RuntimeOwnerPaths, ensure_private_runtime_directory
from .runtime_owner_protocol import read_message, write_message


class RuntimeOwnerTransportError(RuntimeError):
    """The private runtime-owner IPC endpoint is unavailable or unsafe."""


def unix_endpoint_path(paths: RuntimeOwnerPaths) -> Path:
    """Return the deterministic Unix socket path, enforcing sockaddr limits."""
    if os.name != "posix":
        raise RuntimeOwnerTransportError("Unix-domain runtime-owner transport is unavailable on this platform.")
    try:
        ensure_private_runtime_directory(paths)
    except RuntimeOwnerIdentityError as exc:
        raise RuntimeOwnerTransportError(str(exc)) from exc
    endpoint = paths.directory / "owner.sock"
    # Linux sockaddr_un.sun_path is 108 bytes including the trailing NUL.
    if len(os.fsencode(endpoint)) >= 108:
        raise RuntimeOwnerTransportError("Runtime-owner socket path is too long for a Unix-domain endpoint.")
    return endpoint


def _validate_socket_file(path: Path) -> os.stat_result:
    try:
        info = path.lstat()
    except OSError as exc:
        raise RuntimeOwnerTransportError("Runtime-owner socket endpoint is unavailable.") from exc
    if not stat.S_ISSOCK(info.st_mode):
        raise RuntimeOwnerTransportError("Runtime-owner endpoint must be a Unix-domain socket.")
    if os.name == "posix" and info.st_uid != os.geteuid():
        raise RuntimeOwnerTransportError("Runtime-owner socket is not owned by the current OS user.")
    if os.name == "posix" and stat.S_IMODE(info.st_mode) & 0o077:
        raise RuntimeOwnerTransportError("Runtime-owner socket permissions are not private.")
    return info


def _verify_peer_user(connection: socket.socket) -> None:
    """Require the connected peer to have the current effective UID where available."""
    if hasattr(socket, "SO_PEERCRED"):
        import struct

        credentials = connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
        _pid, uid, _gid = struct.unpack("3i", credentials)
        if uid != os.geteuid():
            raise RuntimeOwnerTransportError("Runtime-owner IPC peer belongs to a different OS user.")
        return
    getpeereid = getattr(connection, "getpeereid", None)
    if callable(getpeereid):
        uid, _gid = getpeereid()
        if uid != os.geteuid():
            raise RuntimeOwnerTransportError("Runtime-owner IPC peer belongs to a different OS user.")


class RuntimeOwnerUnixListener:
    """Bound private Unix socket listener. Caller owns accept-loop lifecycle."""

    def __init__(self, listener: socket.socket, path: Path) -> None:
        self.socket = listener
        self.path = path
        self._closed = False

    @classmethod
    def bind(cls, paths: RuntimeOwnerPaths, *, backlog: int = 16) -> "RuntimeOwnerUnixListener":
        if type(backlog) is not int or not 1 <= backlog <= 128:
            raise RuntimeOwnerTransportError("Runtime-owner listener backlog is invalid.")
        endpoint = unix_endpoint_path(paths)
        if endpoint.exists() or endpoint.is_symlink():
            raise RuntimeOwnerTransportError("Runtime-owner socket path already exists; refusing to replace it.")
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        bound = False
        try:
            listener.bind(str(endpoint))
            bound = True
            os.chmod(endpoint, 0o600)
            info = _validate_socket_file(endpoint)
            listener.listen(backlog)
            instance = cls(listener, endpoint)
            instance._socket_identity = (info.st_dev, info.st_ino)
            return instance
        except Exception:
            listener.close()
            if bound:
                try:
                    info = endpoint.lstat()
                    if stat.S_ISSOCK(info.st_mode):
                        endpoint.unlink()
                except OSError:
                    pass
            raise

    def accept(self) -> "RuntimeOwnerUnixConnection":
        if self._closed:
            raise RuntimeOwnerTransportError("Runtime-owner listener is closed.")
        try:
            connection, _address = self.socket.accept()
            try:
                _verify_peer_user(connection)
                return RuntimeOwnerUnixConnection(connection)
            except Exception:
                connection.close()
                raise
        except OSError as exc:
            raise RuntimeOwnerTransportError("Could not accept runtime-owner IPC connection.") from exc

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.socket.close()
        try:
            info = self.path.lstat()
            if (
                stat.S_ISSOCK(info.st_mode)
                and info.st_uid == os.geteuid()
                and (info.st_dev, info.st_ino) == self._socket_identity
            ):
                self.path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:
            raise RuntimeOwnerTransportError("Could not remove runtime-owner socket endpoint.") from exc

    def __enter__(self) -> "RuntimeOwnerUnixListener":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


class RuntimeOwnerUnixConnection:
    """One authenticated-OS-user stream carrying bounded protocol frames."""

    def __init__(self, connection: socket.socket) -> None:
        self.socket = connection
        self._stream: BinaryIO = connection.makefile("rwb", buffering=0)
        self._closed = False

    @classmethod
    def connect(cls, paths: RuntimeOwnerPaths, *, timeout: float = 2.0) -> "RuntimeOwnerUnixConnection":
        if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 0 < timeout <= 30:
            raise RuntimeOwnerTransportError("Runtime-owner connection timeout is invalid.")
        endpoint = unix_endpoint_path(paths)
        _validate_socket_file(endpoint)
        connection = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            connection.settimeout(float(timeout))
            connection.connect(str(endpoint))
            _verify_peer_user(connection)
            return cls(connection)
        except (OSError, RuntimeOwnerTransportError) as exc:
            connection.close()
            if isinstance(exc, RuntimeOwnerTransportError):
                raise
            raise RuntimeOwnerTransportError("Could not connect to runtime-owner IPC endpoint.") from exc

    def send(self, message: dict) -> None:
        if self._closed:
            raise RuntimeOwnerTransportError("Runtime-owner IPC connection is closed.")
        try:
            write_message(self._stream, message)
        except (OSError, ValueError) as exc:
            raise RuntimeOwnerTransportError("Could not send runtime-owner IPC message.") from exc

    def receive(self) -> dict:
        if self._closed:
            raise RuntimeOwnerTransportError("Runtime-owner IPC connection is closed.")
        try:
            return read_message(self._stream)
        except (OSError, ValueError) as exc:
            raise RuntimeOwnerTransportError("Could not receive runtime-owner IPC message.") from exc

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self._stream.close()
        finally:
            self.socket.close()

    def __enter__(self) -> "RuntimeOwnerUnixConnection":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()


__all__ = [
    "RuntimeOwnerTransportError",
    "unix_endpoint_path",
    "RuntimeOwnerUnixListener",
    "RuntimeOwnerUnixConnection",
]
