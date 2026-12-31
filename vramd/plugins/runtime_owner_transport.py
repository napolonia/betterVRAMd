"""Private local IPC endpoint transport for the runtime owner.

The POSIX implementation uses a filesystem Unix-domain socket inside the
per-installation private runtime directory. Windows named-pipe support is
provided through the same public endpoint interface in a later platform
adapter; unsupported transports fail closed rather than falling back to TCP.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path
import socket
import stat
from typing import BinaryIO

from .runtime_owner_identity import (
    RuntimeOwnerIdentityError,
    RuntimeOwnerPaths,
    ensure_private_runtime_directory,
    read_owner_capability,
)
from .runtime_owner_protocol import read_message, write_message


class RuntimeOwnerTransportError(RuntimeError):
    """The private runtime-owner IPC endpoint is unavailable or unsafe."""


class RuntimeOwnerAcceptTimeout(RuntimeOwnerTransportError):
    """No client connected before the listener's polling timeout."""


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


def remove_stale_unix_endpoint(paths: RuntimeOwnerPaths) -> bool:
    """Remove a prior owner's socket after the caller has acquired the singleton lock.

    The operation is deliberately strict: it removes only a same-user socket
    with private permissions. Symlinks and ordinary files are never replaced.
    """
    endpoint = unix_endpoint_path(paths)
    try:
        info = endpoint.lstat()
    except FileNotFoundError:
        return False
    except OSError as exc:
        raise RuntimeOwnerTransportError("Could not inspect stale runtime-owner endpoint.") from exc
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISSOCK(info.st_mode):
        raise RuntimeOwnerTransportError(
            "Existing runtime-owner endpoint is not a removable Unix-domain socket."
        )
    if os.name == "posix" and info.st_uid != os.geteuid():
        raise RuntimeOwnerTransportError(
            "Stale runtime-owner socket is not owned by the current OS user."
        )
    if os.name == "posix" and stat.S_IMODE(info.st_mode) & 0o077:
        raise RuntimeOwnerTransportError(
            "Stale runtime-owner socket permissions are not private."
        )
    try:
        current = endpoint.lstat()
        if (current.st_dev, current.st_ino) != (info.st_dev, info.st_ino):
            raise RuntimeOwnerTransportError(
                "Runtime-owner endpoint changed during stale-socket inspection."
            )
        endpoint.unlink()
    except OSError as exc:
        raise RuntimeOwnerTransportError("Could not remove stale runtime-owner socket.") from exc
    return True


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
        except socket.timeout as exc:
            raise RuntimeOwnerAcceptTimeout("No Runtime Owner IPC client is waiting.") from exc
        except OSError as exc:
            raise RuntimeOwnerTransportError("Could not accept runtime-owner IPC connection.") from exc

    def accept_authenticated(
        self, paths: RuntimeOwnerPaths, *, timeout: float = 2.0
    ) -> "RuntimeOwnerUnixConnection":
        """Accept only a client proving possession of this owner's capability."""
        capability = _load_capability(paths)
        connection = self.accept()
        try:
            connection.socket.settimeout(_validate_timeout(timeout))
            nonce = secrets.token_bytes(32)
            connection.send({"type": "challenge", "nonce": nonce.hex()})
            proof_message = connection.receive()
            expected = _capability_proof(capability, nonce)
            if (
                not isinstance(proof_message, dict)
                or set(proof_message) != {"type", "proof"}
                or proof_message.get("type") != "proof"
                or not isinstance(proof_message.get("proof"), str)
                or not hmac.compare_digest(proof_message["proof"], expected)
            ):
                connection.send({"type": "rejected", "reason": "authentication_failed"})
                raise RuntimeOwnerTransportError("Runtime-owner capability authentication failed.")
            connection.send({"type": "authenticated"})
            return connection
        except Exception:
            connection.close()
            raise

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
        timeout = _validate_timeout(timeout)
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

    @classmethod
    def connect_authenticated(
        cls, paths: RuntimeOwnerPaths, *, timeout: float = 2.0, capability: bytes | None = None
    ) -> "RuntimeOwnerUnixConnection":
        """Authenticate promptly, then retain the requested RPC response timeout."""
        timeout = _validate_timeout(timeout, maximum=1800.0)
        handshake_timeout = min(timeout, 30.0)
        secret = _load_capability(paths) if capability is None else capability
        if not isinstance(secret, bytes) or len(secret) != 32:
            raise RuntimeOwnerTransportError("Runtime-owner capability is invalid.")
        # Connection establishment and capability negotiation stay bounded even
        # when the subsequent RPC is a long-running package transaction.
        connection = cls.connect(paths, timeout=handshake_timeout)
        try:
            connection.socket.settimeout(handshake_timeout)
            challenge = connection.receive()
            if (
                not isinstance(challenge, dict)
                or set(challenge) != {"type", "nonce"}
                or challenge.get("type") != "challenge"
                or not isinstance(challenge.get("nonce"), str)
            ):
                raise RuntimeOwnerTransportError("Runtime-owner authentication challenge is malformed.")
            try:
                nonce = bytes.fromhex(challenge["nonce"])
            except ValueError as exc:
                raise RuntimeOwnerTransportError("Runtime-owner authentication challenge is malformed.") from exc
            if len(nonce) != 32:
                raise RuntimeOwnerTransportError("Runtime-owner authentication challenge is malformed.")
            connection.send({"type": "proof", "proof": _capability_proof(secret, nonce)})
            result = connection.receive()
            if result != {"type": "authenticated"}:
                raise RuntimeOwnerTransportError("Runtime-owner capability authentication failed.")
            connection.socket.settimeout(timeout)
            return connection
        except Exception:
            connection.close()
            raise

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


def _validate_timeout(timeout: float, *, maximum: float = 30.0) -> float:
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not 0 < timeout <= maximum
    ):
        raise RuntimeOwnerTransportError("Runtime-owner connection timeout is invalid.")
    return float(timeout)


def _load_capability(paths: RuntimeOwnerPaths) -> bytes:
    try:
        capability = read_owner_capability(paths)
    except RuntimeOwnerIdentityError as exc:
        raise RuntimeOwnerTransportError("Runtime-owner capability is unavailable or invalid.") from exc
    if len(capability) != 32:
        raise RuntimeOwnerTransportError("Runtime-owner capability is invalid.")
    return capability


def _capability_proof(capability: bytes, nonce: bytes) -> str:
    return hmac.new(capability, b"betterVRAMd-runtime-owner-v1:" + nonce, hashlib.sha256).hexdigest()


__all__ = [
    "RuntimeOwnerTransportError",
    "RuntimeOwnerAcceptTimeout",
    "unix_endpoint_path",
    "remove_stale_unix_endpoint",
    "RuntimeOwnerUnixListener",
    "RuntimeOwnerUnixConnection",
]
