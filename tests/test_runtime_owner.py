from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import socket
import threading

import pytest

from vramd.plugins.runtime_owner_identity import (
    RuntimeOwnerPaths,
    read_owner_capability,
    read_owner_identity,
)
from vramd.plugins.runtime_owner_lock import (
    RuntimeOwnerAlreadyRunning,
    acquire_runtime_owner_lock,
)
from vramd.plugins.runtime_owner import (
    RuntimeOwner,
    RuntimeOwnerClient,
    RuntimeOwnerRemoteError,
)
from vramd.plugins.runtime_owner_transport import RuntimeOwnerTransportError


pytestmark = pytest.mark.skipif(os.name != "posix", reason="Unix-domain Runtime Owner tests")


def _state_path(tmp_path: Path) -> Path:
    return tmp_path / "installation_manager.json"


def _noop_shutdown(_application):
    return None


def test_runtime_owner_holds_singleton_lock_and_serves_authenticated_requests(tmp_path):
    state_path = _state_path(tmp_path)
    application = object()
    dispatched = []
    shutdowns = []

    def dispatch(app, operation, payload):
        assert app is application
        dispatched.append((operation, payload))
        return {"echo": payload}

    owner = RuntimeOwner(
        state_path,
        application_factory=lambda: application,
        dispatcher=dispatch,
        shutdown_callback=lambda app: shutdowns.append(app),
    ).start()
    identity = read_owner_identity(owner.paths)
    capability = read_owner_capability(owner.paths)

    with pytest.raises(RuntimeOwnerAlreadyRunning):
        RuntimeOwner(state_path, application_factory=object, shutdown_callback=_noop_shutdown).start()

    server = threading.Thread(target=owner.serve_forever)
    server.start()
    client = RuntimeOwnerClient(state_path)

    status = client.call("owner.ping")
    assert status == {
        "owner_id": identity["owner_id"],
        "pid": identity["pid"],
        "process_identity": identity["process_identity"],
        "protocol_version": 1,
        "application_ready": True,
    }
    assert client.call("test.echo", {"value": "hello"}) == {"echo": {"value": "hello"}}
    assert dispatched == [("test.echo", {"value": "hello"})]

    assert client.call("owner.shutdown") == {"stopping": True}
    server.join(timeout=3)
    assert not server.is_alive()
    assert owner.started is False
    assert shutdowns == [application]
    assert read_owner_capability(owner.paths) == capability

    # Shutdown releases the kernel lock even though the identity record remains.
    replacement = acquire_runtime_owner_lock(owner.paths)
    replacement.release()



def test_runtime_owner_serves_cancellation_and_status_while_tool_operation_is_running(tmp_path):
    state_path = _state_path(tmp_path)
    operation_started = threading.Event()
    cancellation_received = threading.Event()
    operation_finished = threading.Event()

    def dispatch(_application, operation, _payload):
        if operation == "tool.invoke":
            operation_started.set()
            assert cancellation_received.wait(timeout=3)
            operation_finished.set()
            return {"completed": True}
        if operation == "tool.cancel":
            cancellation_received.set()
            return {"cancelled": True}
        raise AssertionError(f"Unexpected operation: {operation}")

    owner = RuntimeOwner(
        state_path,
        application_factory=object,
        dispatcher=dispatch,
        shutdown_callback=_noop_shutdown,
    ).start()
    server = threading.Thread(target=owner.serve_forever)
    server.start()
    client = RuntimeOwnerClient(state_path)
    invocation_result = {}

    def invoke():
        invocation_result.update(client.call("tool.invoke"))

    invocation = threading.Thread(target=invoke)
    invocation.start()
    try:
        assert operation_started.wait(timeout=3)
        # A long-running dispatch must not monopolize the accept loop.
        status = client.call("owner.ping")
        assert status["application_ready"] is True
        assert client.call("tool.cancel") == {"cancelled": True}
        invocation.join(timeout=3)
        assert not invocation.is_alive()
        assert operation_finished.is_set()
        assert invocation_result == {"completed": True}
    finally:
        if invocation.is_alive():
            cancellation_received.set()
            invocation.join(timeout=3)
        client.call("owner.shutdown")
        server.join(timeout=3)
        assert not server.is_alive()



def test_runtime_owner_reuses_capability_and_replaces_stale_identity(tmp_path):
    state_path = _state_path(tmp_path)
    first = RuntimeOwner(state_path, application_factory=object, shutdown_callback=_noop_shutdown).start()
    first_id = first.identity["owner_id"]
    capability = read_owner_capability(first.paths)
    first.close()

    second = RuntimeOwner(state_path, application_factory=object, shutdown_callback=_noop_shutdown).start()
    try:
        assert second.identity["owner_id"] != first_id
        assert read_owner_capability(second.paths) == capability
        assert read_owner_identity(second.paths) == second.identity
    finally:
        second.close()


def test_runtime_owner_removes_only_a_stale_private_socket_after_lock(tmp_path):
    state_path = _state_path(tmp_path)
    paths = RuntimeOwnerPaths.for_state_path(state_path)
    paths.directory.mkdir(mode=0o700)
    stale = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    stale.bind(str(paths.directory / "owner.sock"))
    os.chmod(paths.directory / "owner.sock", 0o600)
    stale.close()

    owner = RuntimeOwner(state_path, application_factory=object, shutdown_callback=_noop_shutdown).start()
    try:
        assert owner.paths.identity_file.exists()
        assert (owner.paths.directory / "owner.sock").exists()
    finally:
        owner.close()


def test_runtime_owner_refuses_non_socket_stale_endpoint_and_releases_lock(tmp_path):
    state_path = _state_path(tmp_path)
    paths = RuntimeOwnerPaths.for_state_path(state_path)
    paths.directory.mkdir(mode=0o700)
    endpoint = paths.directory / "owner.sock"
    endpoint.write_text("sentinel", encoding="utf-8")

    owner = RuntimeOwner(state_path, application_factory=object, shutdown_callback=_noop_shutdown)
    with pytest.raises(RuntimeOwnerTransportError, match="not a removable"):
        owner.start()
    assert endpoint.read_text(encoding="utf-8") == "sentinel"

    lock = acquire_runtime_owner_lock(paths)
    lock.release()


def test_runtime_owner_application_factory_failure_releases_singleton_lock(tmp_path):
    state_path = _state_path(tmp_path)

    def fail():
        raise ValueError("fixture failure")

    owner = RuntimeOwner(state_path, application_factory=fail, shutdown_callback=_noop_shutdown)
    with pytest.raises(RuntimeError, match="startup failed"):
        owner.start()

    paths = RuntimeOwnerPaths.for_state_path(state_path)
    lock = acquire_runtime_owner_lock(paths)
    lock.release()


def test_runtime_owner_returns_structured_dispatch_errors(tmp_path):
    state_path = _state_path(tmp_path)

    def dispatch(_app, _operation, _payload):
        raise RuntimeOwnerRemoteError("fixture_rejected", "Fixture rejected request.")

    owner = RuntimeOwner(
        state_path, application_factory=object, dispatcher=dispatch,
        shutdown_callback=_noop_shutdown
    ).start()
    server = threading.Thread(target=owner.serve_forever)
    server.start()
    try:
        with pytest.raises(RuntimeOwnerRemoteError, match="Fixture rejected"):
            RuntimeOwnerClient(state_path).call("test.fail")
    finally:
        RuntimeOwnerClient(state_path).call("owner.shutdown")
        server.join(timeout=3)
        assert not server.is_alive()



def test_runtime_owner_keeps_lock_and_endpoint_when_shutdown_is_uncertain(tmp_path):
    state_path = _state_path(tmp_path)
    state = {"fail": True}

    def shutdown(_application):
        if state["fail"]:
            raise RuntimeError("child process cleanup is uncertain")

    owner = RuntimeOwner(
        state_path, application_factory=object, shutdown_callback=shutdown
    ).start()
    server = threading.Thread(target=owner.serve_forever)
    server.start()
    client = RuntimeOwnerClient(state_path)

    with pytest.raises(RuntimeOwnerRemoteError) as error:
        client.call("owner.shutdown")
    assert error.value.code == "shutdown_failed"
    assert owner.started is True
    assert client.call("owner.ping")["application_ready"] is True
    with pytest.raises(RuntimeOwnerRemoteError) as blocked:
        client.call("test.operation")
    assert blocked.value.code == "owner_stopping"

    state["fail"] = False
    assert client.call("owner.shutdown") == {"stopping": True}
    server.join(timeout=3)
    assert not server.is_alive()
    assert owner.started is False

    lock = acquire_runtime_owner_lock(owner.paths)
    lock.release()
