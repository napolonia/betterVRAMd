from __future__ import annotations

import os
from pathlib import Path
import socket
import threading

import pytest

from vramd.plugins.runtime_owner_identity import (
    RuntimeOwnerPaths,
    create_owner_capability,
    ensure_private_runtime_directory,
)
from vramd.plugins.runtime_owner_transport import (
    RuntimeOwnerTransportError,
    RuntimeOwnerUnixConnection,
    RuntimeOwnerUnixListener,
    unix_endpoint_path,
)


pytestmark = pytest.mark.skipif(os.name != "posix", reason="Unix-domain transport tests")


def _paths(tmp_path: Path) -> RuntimeOwnerPaths:
    return RuntimeOwnerPaths.for_state_path(tmp_path / "installation_manager.json")


def test_unix_endpoint_is_inside_private_runtime_directory(tmp_path):
    paths = _paths(tmp_path)
    endpoint = unix_endpoint_path(paths)
    assert endpoint == paths.directory / "owner.sock"
    assert paths.directory.stat().st_mode & 0o777 == 0o700


def test_unix_listener_rejects_existing_endpoint_without_replacing_it(tmp_path):
    paths = _paths(tmp_path)
    ensure_private_runtime_directory(paths)
    endpoint = paths.directory / "owner.sock"
    endpoint.write_text("not a socket", encoding="utf-8")

    with pytest.raises(RuntimeOwnerTransportError, match="already exists"):
        RuntimeOwnerUnixListener.bind(paths)
    assert endpoint.read_text(encoding="utf-8") == "not a socket"


def test_unix_listener_rejects_symlink_endpoint(tmp_path):
    paths = _paths(tmp_path)
    ensure_private_runtime_directory(paths)
    target = tmp_path / "target"
    target.write_text("sentinel", encoding="utf-8")
    (paths.directory / "owner.sock").symlink_to(target)

    with pytest.raises(RuntimeOwnerTransportError, match="already exists"):
        RuntimeOwnerUnixListener.bind(paths)
    assert target.read_text(encoding="utf-8") == "sentinel"


def test_unix_transport_round_trips_bounded_protocol_message(tmp_path):
    paths = _paths(tmp_path)
    received: list[dict] = []
    ready = threading.Event()

    with RuntimeOwnerUnixListener.bind(paths) as listener:
        def serve_one():
            ready.set()
            with listener.accept() as connection:
                received.append(connection.receive())
                connection.send({"reply": "ok"})

        worker = threading.Thread(target=serve_one)
        worker.start()
        assert ready.wait(2)
        with RuntimeOwnerUnixConnection.connect(paths) as client:
            client.send({
                "version": 1,
                "request_id": "test-1",
                "operation": "status",
                "payload": {},
            })
            assert client.receive() == {"reply": "ok"}
        worker.join(timeout=2)
        assert not worker.is_alive()

    assert received == [{
        "version": 1,
        "request_id": "test-1",
        "operation": "status",
        "payload": {},
    }]
    assert not (paths.directory / "owner.sock").exists()


def test_unix_transport_rejects_non_socket_endpoint_on_connect(tmp_path):
    paths = _paths(tmp_path)
    ensure_private_runtime_directory(paths)
    endpoint = paths.directory / "owner.sock"
    endpoint.write_text("not a socket", encoding="utf-8")

    with pytest.raises(RuntimeOwnerTransportError, match="Unix-domain socket"):
        RuntimeOwnerUnixConnection.connect(paths)


def test_unix_listener_rejects_invalid_backlog(tmp_path):
    with pytest.raises(RuntimeOwnerTransportError, match="backlog"):
        RuntimeOwnerUnixListener.bind(_paths(tmp_path), backlog=0)


def test_authenticated_unix_transport_accepts_valid_capability(tmp_path):
    paths = _paths(tmp_path)
    capability = create_owner_capability(paths)
    received: list[dict] = []

    with RuntimeOwnerUnixListener.bind(paths) as listener:
        def serve_one():
            with listener.accept_authenticated(paths) as connection:
                received.append(connection.receive())
                connection.send({"status": "ready"})

        worker = threading.Thread(target=serve_one)
        worker.start()
        with RuntimeOwnerUnixConnection.connect_authenticated(paths) as client:
            client.send({"operation": "status"})
            assert client.receive() == {"status": "ready"}
        worker.join(timeout=2)
        assert not worker.is_alive()

    assert len(capability) == 32
    assert received == [{"operation": "status"}]


def test_authenticated_unix_transport_rejects_wrong_capability(tmp_path):
    paths = _paths(tmp_path)
    create_owner_capability(paths)
    server_errors: list[Exception] = []

    with RuntimeOwnerUnixListener.bind(paths) as listener:
        def serve_one():
            try:
                listener.accept_authenticated(paths)
            except Exception as exc:
                server_errors.append(exc)

        worker = threading.Thread(target=serve_one)
        worker.start()
        with pytest.raises(RuntimeOwnerTransportError, match="authentication failed"):
            RuntimeOwnerUnixConnection.connect_authenticated(paths, capability=b"x" * 32)
        worker.join(timeout=2)
        assert not worker.is_alive()

    assert len(server_errors) == 1
    assert isinstance(server_errors[0], RuntimeOwnerTransportError)


def test_authenticated_unix_transport_requires_existing_capability(tmp_path):
    paths = _paths(tmp_path)
    with RuntimeOwnerUnixListener.bind(paths) as listener:
        with pytest.raises(RuntimeOwnerTransportError, match="capability"):
            listener.accept_authenticated(paths)


def test_authenticated_transport_bounds_handshake_but_allows_long_rpc_timeout(
    tmp_path, monkeypatch
):
    paths = _paths(tmp_path)
    create_owner_capability(paths)
    connection_timeouts = []
    socket_timeouts = []

    class FakeSocket:
        def settimeout(self, value):
            socket_timeouts.append(value)

    class FakeConnection:
        def __init__(self):
            self.socket = FakeSocket()
            self.messages = [
                {"type": "challenge", "nonce": "00" * 32},
                {"type": "authenticated"},
            ]

        def receive(self):
            return self.messages.pop(0)

        def send(self, _message):
            return None

        def close(self):
            raise AssertionError("successful authentication must not close the connection")

    connection = FakeConnection()

    def connect(_cls, received_paths, *, timeout):
        assert received_paths == paths
        connection_timeouts.append(timeout)
        return connection

    monkeypatch.setattr(
        RuntimeOwnerUnixConnection, "connect", classmethod(connect)
    )

    assert RuntimeOwnerUnixConnection.connect_authenticated(
        paths, timeout=1800.0
    ) is connection
    assert connection_timeouts == [30.0]
    assert socket_timeouts == [30.0, 1800.0]
